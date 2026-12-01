"""补测单与分批回传：受理已签点读数、幂等重试、同点异深拦截、并入重算与签发时效。"""

import csv
import hashlib
import io
import json
import math
from copy import deepcopy
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.config.settings import Session
from src.models.dataset import Dataset
from src.models.run import Run
from src.models.supplement import ReturnBatch, ReturnReading, SupplementOrder
from src.schemas.resources import batch_view, dataset_view, order_view, run_view, utc as utc_view
from src.services import datasets, runs
from src.services.audit import record
from src.models.base import new_id

DEPTH_MIN_CM = 0.0
DEPTH_MAX_CM = 600.0


# ---------------------------------------------------------------- 补测单

def get_order(db, order_id):
    order = db.get(SupplementOrder, order_id)
    if order is None:
        raise HTTPException(404, "补测单不存在。")
    return order


def require_order_for_run(db, run_id):
    run = runs.require(db, run_id)
    order = db.scalar(select(SupplementOrder).where(SupplementOrder.run_id == run.id))
    if order is None:
        raise HTTPException(409, "这张计算单尚未签发，没有对应的补测单。")
    return order


def create_order(db, *, run, review, samples, reviewer, note):
    """复核签发（approve）同一事务内开具补测单。"""
    order = SupplementOrder(
        id=new_id(),
        code=f"BC-{new_id()[:8].upper()}",
        run_id=run.id,
        dataset_id=run.dataset_id,
        review_id=review.id,
        lineage_root=run.lineage_root or run.dataset_id,
        parameter=run.parameter,
        samples=list(samples),
        reviewer=reviewer,
        note=note or "",
    )
    db.add(order)
    db.flush()
    record(db, reviewer, "supplement_order_issued", order.id)
    return order


def list_orders():
    with Session() as db:
        orders = db.scalars(
            select(SupplementOrder).order_by(SupplementOrder.created_at.desc(), SupplementOrder.id.desc())
        ).all()
        return [order_view(order) for order in orders]


def order_for_run_view(run_id):
    with Session() as db:
        order = db.scalar(select(SupplementOrder).where(SupplementOrder.run_id == run_id))
        if order is None:
            raise HTTPException(404, "该计算单没有已签发的补测单。")
        return order_detail_payload(db, order)


def order_detail(order_id):
    with Session() as db:
        order = get_order(db, order_id)
        return order_detail_payload(db, order)


def list_batches(order_id):
    with Session() as db:
        get_order(db, order_id)
        batches = db.scalars(
            select(ReturnBatch)
            .where(ReturnBatch.order_id == order_id)
            .order_by(ReturnBatch.seq.asc())
        ).all()
        return [batch_view(batch) for batch in batches]


def order_detail_payload(db, order):
    readings = {
        reading.sample_id: reading
        for reading in db.scalars(select(ReturnReading).where(ReturnReading.order_id == order.id))
    }
    source_run = db.get(Run, order.run_id)
    original_rows = {}
    if source_run is not None and source_run.result:
        original_rows = {row["sample_id"]: row for row in source_run.result.get("rows", [])}
    points = []
    for sample_id in order.samples or []:
        original = original_rows.get(sample_id, {})
        reading = readings.get(sample_id)
        points.append({
            "sample_id": sample_id,
            "transect": original.get("transect"),
            "along_fence_m": original.get("along_fence_m"),
            "downwind_m": original.get("downwind_m"),
            "original_decision": original.get("decision"),
            "depth_estimate_cm": original.get("depth_estimate_cm"),
            "p95_low_cm": original.get("p95_low_cm"),
            "p95_high_cm": original.get("p95_high_cm"),
            "depth_cm": reading.depth_cm if reading is not None else None,
            "returned": reading is not None,
            "batch_id": reading.batch_id if reading is not None else None,
            "returned_at": utc_view(reading.created_at) if reading is not None else None,
        })
    batches = db.scalars(
        select(ReturnBatch)
        .where(ReturnBatch.order_id == order.id)
        .order_by(ReturnBatch.seq.asc())
    ).all()
    order_data = order_view(order)
    return {
        **order_data,
        "order": order_data,
        "points": points,
        "batches": [batch_view(batch) for batch in batches],
    }


# ---------------------------------------------------------------- 签发时效

def latest_lineage_revision(db, lineage_root):
    return db.scalar(
        select(func.max(ReturnBatch.seq))
        .join(SupplementOrder, ReturnBatch.order_id == SupplementOrder.id)
        .where(SupplementOrder.lineage_root == lineage_root)
    )


def assert_run_fresh(db, run):
    """签发时若谱系内已有更新的回传批次，旧计算结果不得签发。"""
    root = run.lineage_root or run.dataset_id
    latest = latest_lineage_revision(db, root)
    current = run.input_revision or 0
    if latest is not None and current < latest:
        raise HTTPException(
            409,
            "已有更新的补测回传，这份计算结果未包含最新读数，不能签发；请基于最新回传重新计算后再签发。",
        )


def inherited_route_points(db, run):
    """同谱系中、由更早计算单签发且至今未回传的点：留在原走线，保留原分流任务。"""
    root = run.lineage_root or run.dataset_id
    orders = db.scalars(
        select(SupplementOrder)
        .where(SupplementOrder.lineage_root == root)
        .order_by(SupplementOrder.created_at.asc(), SupplementOrder.id.asc())
    ).all()
    result = []
    for order in orders:
        if order.run_id == run.id:
            continue
        source_run = db.get(Run, order.run_id)
        source_revision = (source_run.input_revision or 0) if source_run is not None else 0
        if source_revision > (run.input_revision or 0):
            # 晚于当前计算单产生的签发，不属于这张单的原走线。
            continue
        returned = set(db.scalars(
            select(ReturnReading.sample_id).where(ReturnReading.order_id == order.id)
        ))
        original_rows = {}
        if source_run is not None and source_run.result:
            original_rows = {row["sample_id"]: row for row in source_run.result.get("rows", [])}
        for sample_id in order.samples or []:
            if sample_id in returned:
                continue
            row = original_rows.get(sample_id)
            if row is None:
                continue
            result.append({
                "sample_id": sample_id,
                "transect": row["transect"],
                "along_fence_m": row["along_fence_m"],
                "downwind_m": row["downwind_m"],
                "task": row["decision"],
                "order_id": order.id,
                "order_code": order.code,
                "signed_by": order.reviewer,
                "inherited": True,
            })
    return result


# ---------------------------------------------------------------- 回传受理

def fingerprint_of(readings):
    payload = json.dumps(readings, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _item_pair(item):
    """从 pydantic 模型、SimpleNamespace 或 dict 中取出 (sample_id, depth_cm)。"""
    normalized = getattr(item, "normalized", None)
    if callable(normalized):
        sample_id, depth = normalized()
        return str(sample_id or "").strip(), depth
    if isinstance(item, dict):
        sample_id = item.get("sample_id") or item.get("sample") or ""
        depth = item.get("depth_cm", item.get("depth", item.get("snow_depth_cm")))
    else:
        sample_id = getattr(item, "sample_id", None) or getattr(item, "sample", None) or ""
        depth = getattr(item, "depth_cm", None)
        if depth is None:
            depth = getattr(item, "depth", None)
        if depth is None:
            depth = getattr(item, "snow_depth_cm", None)
    return str(sample_id).strip(), (float(depth) if depth is not None else None)


def _validate_readings(raw_items):
    """归一化并做批次内校验：同点异深直接拦下，同点同深折叠为一条。"""
    normalized = {}
    for item in raw_items or []:
        sample_id, depth = _item_pair(item)
        if depth is None:
            raise HTTPException(422, f"测点 {sample_id or '?'} 缺少雪深读数。")
        if not sample_id:
            raise HTTPException(422, "回传测点编号不能为空。")
        if not math.isfinite(depth) or depth < DEPTH_MIN_CM or depth > DEPTH_MAX_CM:
            raise HTTPException(422, f"测点 {sample_id} 的雪深须在 0–600 cm 之间。")
        if sample_id in normalized and normalized[sample_id] != depth:
            raise HTTPException(
                422,
                f"测点 {sample_id} 在同一批回传中报了两个深度"
                f"（{normalized[sample_id]:g} cm 与 {depth:g} cm），请核对后重新提交。",
            )
        normalized[sample_id] = depth
    if not normalized:
        raise HTTPException(422, "回传批次至少需要一条读数。")
    return normalized


def _replay_payload(db, order, batch):
    run = db.get(Run, batch.recompute_run_id) if batch.recompute_run_id else None
    dataset = db.get(Dataset, batch.merged_dataset_id) if batch.merged_dataset_id else None
    return {
        "id": batch.id,
        "replayed": True,
        "new_readings": 0,
        "order_id": order.id,
        "batch_id": batch.id,
        "dataset_id": batch.merged_dataset_id,
        "run_id": batch.recompute_run_id,
        "seq": batch.seq,
        "batch_no": batch.batch_no,
        "readings": batch.readings,
        "created_at": utc_view(batch.created_at),
        "order": order_view(order),
        "batch": batch_view(batch),
        "dataset": dataset_view(dataset) if dataset is not None else None,
        "run": run_view(run) if run is not None else None,
    }


def submit_batch(order_id, body, actor):
    if hasattr(body, "resolved_readings"):
        raw_items = body.resolved_readings()
    else:
        raw_items = getattr(body, "readings", None)
    if raw_items is None:
        raise HTTPException(422, "回传内容需要 readings 列表。")
    if hasattr(body, "resolved_idempotency_key"):
        idempotency_key = body.resolved_idempotency_key()
    else:
        idempotency_key = getattr(body, "idempotency_key", None)
    if idempotency_key:
        idempotency_key = str(idempotency_key).strip() or None
    normalized = _validate_readings(raw_items)
    fingerprint = fingerprint_of(normalized)

    with Session.begin() as db:
        order = db.scalar(
            select(SupplementOrder).where(SupplementOrder.id == order_id).with_for_update()
        )
        if order is None:
            raise HTTPException(404, "补测单不存在。")

        # 1) 幂等键重试：原样返回首次受理结果，不新增任何读数。
        if idempotency_key:
            keyed = db.scalar(
                select(ReturnBatch).where(
                    ReturnBatch.order_id == order.id,
                    ReturnBatch.idempotency_key == idempotency_key,
                )
            )
            if keyed is not None:
                return _replay_payload(db, order, keyed)

        # 2) 同载荷指纹重试（不带键的重复提交）：同样按重试处理。
        fingerprinted = db.scalar(
            select(ReturnBatch).where(
                ReturnBatch.order_id == order.id,
                ReturnBatch.fingerprint == fingerprint,
            )
        )
        if fingerprinted is not None:
            return _replay_payload(db, order, fingerprinted)

        # 3) 名单校验：只能交回本单已签点。
        signed = set(order.samples or [])
        unknown = [sample_id for sample_id in normalized if sample_id not in signed]
        if unknown:
            raise HTTPException(
                422,
                f"回传测点 {', '.join(sorted(unknown))} 不在补测单 {order.code} 的已签名单内。",
            )

        # 4) 跨批次同点校验：已有不同深度一律拦下；相同深度视为重试，不新增读数。
        existing = {
            reading.sample_id: reading.depth_cm
            for reading in db.scalars(
                select(ReturnReading).where(ReturnReading.order_id == order.id)
            )
        }
        for sample_id, depth in normalized.items():
            if sample_id in existing and existing[sample_id] != depth:
                raise HTTPException(
                    409,
                    f"测点 {sample_id} 已回传深度 {existing[sample_id]:g} cm，"
                    f"不能再上报 {depth:g} cm；相同深度的重复提交按回填重试处理。",
                )
        new_items = {sid: depth for sid, depth in normalized.items() if sid not in existing}
        if not new_items:
            # 整批都是已登记的相同读数：找到首次登记批次并回放，不产生新批次/读数。
            first_batch_id = None
            for sample_id in normalized:
                reading = db.scalar(
                    select(ReturnReading).where(
                        ReturnReading.order_id == order.id,
                        ReturnReading.sample_id == sample_id,
                    )
                )
                if reading is not None:
                    first_batch_id = reading.batch_id
                    break
            prior_batch = db.get(ReturnBatch, first_batch_id) if first_batch_id else None
            if prior_batch is not None:
                return _replay_payload(db, order, prior_batch)

        # 5) 分配全局修订号与单内批次号。
        seq = (db.scalar(select(func.coalesce(func.max(ReturnBatch.seq), 0))) or 0) + 1
        batch_no = (
            db.scalar(
                select(func.coalesce(func.max(ReturnBatch.batch_no), 0)).where(
                    ReturnBatch.order_id == order.id
                )
            )
            or 0
        ) + 1

        batch = ReturnBatch(
            id=new_id(),
            order_id=order.id,
            seq=seq,
            batch_no=batch_no,
            actor=actor,
            readings=[{"sample_id": sid, "depth_cm": depth} for sid, depth in normalized.items()],
            item_count=len(normalized),
            new_count=len(new_items),
            fingerprint=fingerprint,
            idempotency_key=idempotency_key,
        )
        db.add(batch)
        db.flush()
        for sample_id, depth in new_items.items():
            db.add(ReturnReading(
                id=new_id(), order_id=order.id, batch_id=batch.id,
                sample_id=sample_id, depth_cm=depth,
            ))
        try:
            db.flush()
        except IntegrityError as exc:
            # 并发下唯一约束冲突：整笔回滚，交由调用方重试或看到冲突。
            raise HTTPException(409, "该补测单的回传正在被处理，请稍后重试。") from exc

        # 6) 全部读数并入源数据行，生成新的数据版本（内容哈希去重）。
        source_dataset = db.get(Dataset, order.dataset_id)
        all_readings = {
            reading.sample_id: reading.depth_cm
            for reading in db.scalars(
                select(ReturnReading).where(ReturnReading.order_id == order.id)
            )
        }
        merged_rows = merge_readings_into_rows(source_dataset.rows, all_readings)
        dataset_name = f"{source_dataset.name[:70]} · 补测第{batch_no}批"
        merged_dataset, _created = datasets.save_in(db, dataset_name, merged_rows, actor, audit=False)
        merged_dataset.lineage_root = order.lineage_root
        merged_dataset.revision = seq
        merged_dataset.carry_metrics_run_id = order.run_id

        batch.merged_dataset_id = merged_dataset.id

        # 7) 自动入队一次重算；盲测成绩沿用上一张首算单。
        source_run = db.get(Run, order.run_id)
        recompute = runs.create_run(
            db,
            merged_dataset,
            f"{source_run.label[:56]}·补测重算{batch_no}",
            order.parameter,
            actor,
            lineage_root=order.lineage_root,
            input_revision=seq,
            carries_metrics_from=order.run_id,
        )
        batch.recompute_run_id = recompute.id

        # 8) 回写补测单进度与审计。
        order.returned_count = len(all_readings)
        order.status = "completed" if len(all_readings) >= len(order.samples) else "partial"
        record(db, actor, "supplement_return_received", order.id)

        payload = {
            "id": batch.id,
            "replayed": False,
            "new_readings": len(new_items),
            "order_id": order.id,
            "batch_id": batch.id,
            "dataset_id": merged_dataset.id,
            "run_id": recompute.id,
            "seq": batch.seq,
            "batch_no": batch.batch_no,
            "readings": batch.readings,
            "created_at": utc_view(batch.created_at),
            "order": order_view(order),
            "batch": batch_view(batch),
            "dataset": dataset_view(merged_dataset),
            "run": run_view(recompute),
        }

    runs.wake(payload["run_id"])
    return payload


def merge_readings_into_rows(source_rows, readings):
    """把回传深度并入对应待补测行：阶段改为实测拟合，坐标与轮次保持不变。"""
    rows = deepcopy(list(source_rows))
    by_sample = {row["sample_id"]: row for row in rows}
    for sample_id, depth in readings.items():
        row = by_sample.get(sample_id)
        if row is None:
            raise HTTPException(500, f"回传测点 {sample_id} 在原始数据版本中不存在，无法并入。")
        if row.get("split") != "待补测":
            raise HTTPException(
                409,
                f"测点 {sample_id} 不是待补测候选，回传读数不能重复并入。",
            )
        row["depth_cm"] = depth
        row["split"] = "实测拟合"
    return rows


def parse_return_csv(contents):
    """解析 sample_id,depth_cm 两列回传 CSV；错误统一转 422。"""
    try:
        reader = csv.DictReader(
            io.StringIO(contents.lstrip("﻿"), newline=""), strict=True
        )
        if reader.fieldnames != ["sample_id", "depth_cm"]:
            raise ValueError("回传 CSV 表头应按此顺序填写：sample_id,depth_cm")
        items = []
        for line, record in enumerate(reader, start=2):
            if None in record or None in record.values():
                raise ValueError(f"第 {line} 行列数与表头不符。")
            sample_id = (record.get("sample_id") or "").strip()
            raw_depth = (record.get("depth_cm") or "").strip()
            if not sample_id:
                raise ValueError(f"第 {line} 行测点编号为空。")
            try:
                depth = float(raw_depth)
            except ValueError as exc:
                raise ValueError(f"第 {line} 行「雪深」应为数字。") from exc
            items.append(SimpleNamespace(sample_id=sample_id, depth_cm=depth))
        if not items:
            raise ValueError("回传 CSV 至少需要一条记录。")
        return items
    except csv.Error as exc:
        raise HTTPException(422, f"回传 CSV 格式错误：{exc}") from exc


def submit_csv_batch(order_id, contents, actor, idempotency_key=None):
    try:
        items = parse_return_csv(contents)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    body = SimpleNamespace(readings=items, idempotency_key=idempotency_key)
    return submit_batch(order_id, body, actor)

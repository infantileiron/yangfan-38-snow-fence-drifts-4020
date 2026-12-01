from datetime import datetime, timezone


def utc(value: datetime | None):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def dataset_view(dataset, include_rows=False):
    item = {
        "id": dataset.id, "name": dataset.name, "count": len(dataset.rows),
        "checksum": dataset.checksum, "author": dataset.author, "created_at": utc(dataset.created_at),
    }
    if include_rows:
        item["rows"] = dataset.rows
    return item


def run_view(run, include_result=False):
    item = {
        "id": run.id, "dataset_id": run.dataset_id, "label": run.label, "parameter": run.parameter,
        "status": run.status, "error": run.error, "actor": run.actor,
        "lineage_root": getattr(run, "lineage_root", None),
        "input_revision": getattr(run, "input_revision", 0) or 0,
        "carries_metrics_from": getattr(run, "carries_metrics_from", None),
        "created_at": utc(run.created_at), "started_at": utc(run.started_at),
        "finished_at": utc(run.finished_at),
    }
    if include_result:
        item["result"] = run.result
    return item


def review_view(review):
    return {
        "id": review.id, "run_id": review.run_id, "decision": review.decision,
        "samples": review.samples, "note": review.note, "reviewer": review.reviewer,
        "created_at": utc(review.created_at),
    }


def order_view(order):
    return {
        "id": order.id, "code": order.code, "run_id": order.run_id,
        "dataset_id": order.dataset_id, "review_id": order.review_id,
        "lineage_root": order.lineage_root, "parameter": order.parameter,
        "samples": order.samples, "status": order.status,
        "sample_count": len(order.samples or []),
        "returned_count": order.returned_count or 0,
        "reviewer": order.reviewer, "note": order.note,
        "created_at": utc(order.created_at),
    }


def batch_view(batch):
    return {
        "id": batch.id, "order_id": batch.order_id, "seq": batch.seq,
        "batch_no": batch.batch_no, "actor": batch.actor, "readings": batch.readings,
        "item_count": batch.item_count, "new_count": batch.new_count,
        "idempotency_key": batch.idempotency_key,
        "dataset_id": batch.merged_dataset_id, "run_id": batch.recompute_run_id,
        "created_at": utc(batch.created_at),
    }


def audit_view(event):
    return {"actor": event.actor, "action": event.action, "subject": event.subject, "created_at": utc(event.created_at)}

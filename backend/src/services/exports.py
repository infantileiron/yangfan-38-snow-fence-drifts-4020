from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import ARTIFACTS, Session
from src.constants.workflow import Decision
from src.models.supplement import ReturnReading
from src.services import reviews, runs, supplements
from src.utils.csv_data import render_csv


def result_keys():
    return [column["key"] for column in PROFILE["result_columns"]]


def download(run_id):
    with Session() as db:
        run = runs.require(db, run_id)
        if not run.artifact:
            raise HTTPException(409, "计算完成后才能导出。")
        path = ARTIFACTS / run.artifact
        if not path.is_file():
            raise HTTPException(409, "找不到导出产物，请创建新的计算单。")
        return FileResponse(path, media_type="text/csv; charset=utf-8", filename=f"{run_id}-analysis.csv")


def signed_download(run_id):
    with Session() as db:
        run = runs.require(db, run_id)
        review = reviews.lookup(db, run_id)
        if review is None or review.decision != Decision.APPROVE.value:
            raise HTTPException(409, "复核员签发后才能下载交接单。")
        selected = set(review.samples)
        rows = [
            {**row, "reviewer": review.reviewer, "review_note": review.note}
            for row in run.result["rows"] if row["sample_id"] in selected
        ]
        contents = render_csv(rows, result_keys() + ["reviewer", "review_note"], protect=True)
        return Response(
            "\ufeff" + contents,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-handoff.csv"'},
        )


def order_handoff_download(order_id):
    """\u5df2\u53d1\u8865\u6d4b\u5355\u7684\u4ea4\u63a5\u660e\u7ec6\uff1a\u4fdd\u7559\u9996\u7b97\u9884\u6d4b\u5206\u6d41\uff0c\u5e76\u9644\u4e0a\u5df2\u56de\u4f20\u6df1\u5ea6\uff08\u82e5\u6709\uff09\u3002"""
    with Session() as db:
        order = supplements.get_order(db, order_id)
        run = runs.require(db, order.run_id)
        selected = set(order.samples or [])
        returned = {
            reading.sample_id: reading.depth_cm
            for reading in db.scalars(
                select(ReturnReading).where(ReturnReading.order_id == order.id)
            )
        }
        rows = [
            {
                **row,
                "reviewer": order.reviewer,
                "review_note": order.note,
                "returned_depth_cm": returned.get(row["sample_id"], ""),
            }
            for row in (run.result or {}).get("rows", [])
            if row["sample_id"] in selected
        ]
        keys = result_keys() + ["reviewer", "review_note", "returned_depth_cm"]
        contents = render_csv(rows, keys, protect=True)
        return Response(
            "\ufeff" + contents,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{order.code}-handoff.csv"'},
        )

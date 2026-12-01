from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.models.review import Review
from src.schemas.resources import order_view, review_view
from src.services import supplements, runs
from src.services.audit import record


def lookup(db, run_id):
    return db.scalar(select(Review).where(Review.run_id == run_id))


def list_reviews():
    with Session() as db:
        return [review_view(review) for review in db.scalars(select(Review).order_by(Review.created_at.desc()))]


def sign(run_id, body, reviewer):
    with Session.begin() as db:
        run = runs.require(db, run_id)
        if run.status != Stage.SUCCEEDED.value:
            raise HTTPException(409, "计算成功后才能签审。")
        if lookup(db, run_id) is not None:
            raise HTTPException(409, "此计算单已有交接决定。")
        # 签发时点校验：谱系内若已有更新的回传，旧结果一律不能签发。
        supplements.assert_run_fresh(db, run)
        valid = {row["sample_id"] for row in run.result["rows"]}
        samples = list(dict.fromkeys(body.samples))
        if set(samples) - valid:
            raise HTTPException(422, "签审样本不属于这次计算。")
        if body.decision == Decision.APPROVE and not samples:
            raise HTTPException(422, "签发至少需要勾选一条结果。")
        review = Review(run_id=run_id, decision=body.decision.value, samples=samples, note=body.note, reviewer=reviewer)
        db.add(review)
        record(db, reviewer, f"review_{body.decision.value}", run_id)
        order = None
        try:
            db.flush()
            if body.decision == Decision.APPROVE.value:
                order = supplements.create_order(
                    db, run=run, review=review, samples=samples,
                    reviewer=reviewer, note=body.note,
                )
                db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "此计算单已有交接决定。") from exc
        view = review_view(review)
        if order is not None:
            view["order_id"] = order.id
            view["supplement_order_id"] = order.id
            view["supplement_order"] = order_view(order)
        return view

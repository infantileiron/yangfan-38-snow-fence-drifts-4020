import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def create_run(db, dataset, label, parameter, actor, *, lineage_root=None, input_revision=None,
               carries_metrics_from=None):
    """在调用方事务内登记计算单并写审计；提交后由 wake 通知 worker。"""
    run = Run(
        dataset_id=dataset.id,
        label=label,
        parameter=parameter,
        actor=actor,
        lineage_root=lineage_root or getattr(dataset, "lineage_root", None) or dataset.id,
        input_revision=(input_revision if input_revision is not None else getattr(dataset, "revision", 0) or 0),
        carries_metrics_from=carries_metrics_from or getattr(dataset, "carry_metrics_run_id", None),
    )
    db.add(run)
    db.flush()
    record(db, actor, "run_queued", run.id)
    return run


def wake(run_id):
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run_id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run_id)


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    with Session.begin() as db:
        dataset = datasets.require(db, body.dataset_id)
        run = create_run(db, dataset, body.label, body.parameter, actor)
        response = run_view(run)
    wake(run.id)
    return response

from datetime import datetime

from sqlalchemy import Integer, JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.constants.workflow import Stage
from src.models.base import Base, new_id, utcnow


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    label: Mapped[str] = mapped_column(String(100))
    parameter: Mapped[float]
    actor: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default=Stage.QUEUED.value, index=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    artifact: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(Text)
    lease: Mapped[str | None] = mapped_column(String(36))
    attempts: Mapped[int] = mapped_column(default=0)
    # 同一场风雪数据谱系的根数据集；补测重算沿同一谱系推进。
    lineage_root: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # 本计算单已并入的回传修订号（全局批次序号），0 表示原始导入数据。
    input_revision: Mapped[int] = mapped_column(Integer, default=0)
    # 补测重算时沿用哪张首算单的盲测成绩。
    carries_metrics_from: Mapped[str | None] = mapped_column(String(36), nullable=True)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

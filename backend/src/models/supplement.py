from datetime import datetime

from sqlalchemy import Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.constants.workflow import OrderStatus
from src.models.base import Base, new_id, utcnow


class SupplementOrder(Base):
    """复核签发后开具的补测单：一张单对应一次签发勾选的已签点名单。"""

    __tablename__ = "supplement_orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"))
    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.id"))
    lineage_root: Mapped[str] = mapped_column(String(36), index=True)
    parameter: Mapped[float]
    samples: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default=OrderStatus.ISSUED.value, index=True)
    returned_count: Mapped[int] = mapped_column(Integer, default=0)
    reviewer: Mapped[str] = mapped_column(String(160))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class ReturnBatch(Base):
    """补测队分批交回的一个批次；同一幂等键或同一载荷指纹的重试不新增读数。"""

    __tablename__ = "return_batches"
    __table_args__ = (
        UniqueConstraint("order_id", "batch_no", name="one_batch_no_per_order"),
        UniqueConstraint("order_id", "idempotency_key", name="one_idem_key_per_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("supplement_orders.id"), index=True)
    # 全局单调修订号，同时作为数据谱系的版本水位，用于签发时效校验。
    seq: Mapped[int] = mapped_column(Integer, unique=True)
    # 单张补测单内的批次序号（第 N 批）。
    batch_no: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(160))
    readings: Mapped[list] = mapped_column(JSON)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    new_count: Mapped[int] = mapped_column(Integer, default=0)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    merged_dataset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recompute_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ReturnReading(Base):
    """逐点回传读数；(补测单, 测点) 唯一，从存储层拦住同一点两个深度。"""

    __tablename__ = "return_readings"
    __table_args__ = (
        UniqueConstraint("order_id", "sample_id", name="one_depth_per_signed_point"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("supplement_orders.id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("return_batches.id"), index=True)
    sample_id: Mapped[str] = mapped_column(String(120), index=True)
    depth_cm: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

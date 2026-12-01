import json
from datetime import datetime

from sqlalchemy import Integer, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.types import TypeDecorator
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class DatasetRows(TypeDecorator):
    """Preserve Python's round-trip float representation across database engines."""

    impl = Text().with_variant(LONGTEXT(), "mysql")
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    def process_result_value(self, value, dialect):
        return json.loads(value)


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    checksum: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    rows: Mapped[list] = mapped_column(DatasetRows())
    author: Mapped[str] = mapped_column(String(160))
    # 同一轮风雪数据的谱系根数据集；补测并入产生的新版本沿用该根。
    lineage_root: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # 该版本并入到的回传修订号（0 为登记的原始 CSV）。
    revision: Mapped[int] = mapped_column(Integer, default=0)
    # 补测并入版本所继承盲测成绩的首算单。
    carry_metrics_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

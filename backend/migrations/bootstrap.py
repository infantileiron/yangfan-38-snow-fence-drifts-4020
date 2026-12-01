"""Initial schema for a fresh Compose volume, plus idempotent column patches."""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.base import Base
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.models.supplement import ReturnBatch, ReturnReading, SupplementOrder

SCHEMA = (Account, Dataset, Run, Review, SupplementOrder, ReturnBatch, ReturnReading, Event)

# 早期快照创建的表缺少补测链路新增列；create_all 不会改已有表，这里按列补齐。
_COLUMN_PATCHES = {
    "runs": [
        ("lineage_root", "VARCHAR(36) NULL"),
        ("input_revision", "INTEGER NOT NULL DEFAULT 0"),
        ("carries_metrics_from", "VARCHAR(36) NULL"),
    ],
    "datasets": [
        ("lineage_root", "VARCHAR(64) NULL"),
        ("revision", "INTEGER NOT NULL DEFAULT 0"),
        ("carry_metrics_run_id", "VARCHAR(36) NULL"),
    ],
}

_INDEX_PATCHES = [
    ("ix_runs_lineage_root", "runs", "lineage_root"),
    ("ix_datasets_lineage_root", "datasets", "lineage_root"),
    ("ix_supplement_orders_lineage_root", "supplement_orders", "lineage_root"),
]


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Base.metadata.create_all(engine, tables=tables)
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in _COLUMN_PATCHES.items():
            if table not in existing_tables:
                continue
            present = {column["name"] for column in inspector.get_columns(table)}
            for name, ddl in columns:
                if name not in present:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        for index_name, table, column in _INDEX_PATCHES:
            if table not in existing_tables:
                continue
            indexes = {index["name"] for index in inspector.get_indexes(table)}
            if index_name not in indexes:
                conn.execute(text(f"CREATE INDEX {index_name} ON {table} ({column})"))

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints
from typing import Annotated

from src.constants.workflow import Decision

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
SampleId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
IdempotencyKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Request):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Import(Request):
    name: Name
    csv: Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]


class RunRequest(Request):
    dataset_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    label: Name
    parameter: FiniteFloat


class ReviewRequest(Request):
    decision: Decision
    samples: Annotated[list[SampleId], Field(max_length=500)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]


class ReturnReadingInput(BaseModel):
    """回传读数；兼容 depth/depth_cm/snow_depth_cm 与 sample/sample_id 等常见命名。"""

    model_config = ConfigDict(extra="allow")

    sample_id: str | None = None
    sample: str | None = None
    depth_cm: Annotated[FiniteFloat, Field(ge=0, le=600)] | None = None
    depth: Annotated[FiniteFloat, Field(ge=0, le=600)] | None = None
    snow_depth_cm: Annotated[FiniteFloat, Field(ge=0, le=600)] | None = None

    def normalized(self) -> tuple[str, float]:
        sample_id = (self.sample_id or self.sample or "").strip()
        depth = self.depth_cm if self.depth_cm is not None else (
            self.depth if self.depth is not None else self.snow_depth_cm
        )
        if depth is None:
            for key, value in self.model_extra.items():
                if key in ("depth", "depth_cm", "snow_depth_cm") and value is not None:
                    depth = float(value)
                    break
        return sample_id, float(depth) if depth is not None else None  # type: ignore[arg-type]


class ReturnBatchRequest(Request):
    readings: list[ReturnReadingInput] | None = None
    items: list[ReturnReadingInput] | None = None
    points: list[ReturnReadingInput] | None = None
    idempotency_key: IdempotencyKey | None = None
    idem_key: IdempotencyKey | None = None
    request_id: IdempotencyKey | None = None

    def resolved_readings(self) -> list[ReturnReadingInput]:
        for collection in (self.readings, self.items, self.points):
            if collection:
                return collection
        return []

    def resolved_idempotency_key(self) -> str | None:
        return self.idempotency_key or self.idem_key or self.request_id


class SupplementReturnRequest(ReturnBatchRequest):
    order_id: Annotated[str, StringConstraints(min_length=36, max_length=36)] | None = None
    order: Annotated[str, StringConstraints(min_length=36, max_length=36)] | None = None

    def resolved_order_id(self) -> str:
        return self.order_id or self.order or ""


class CsvReturnRequest(Request):
    csv: Annotated[str, StringConstraints(min_length=1, max_length=200_000)]
    idempotency_key: IdempotencyKey | None = None
    idem_key: IdempotencyKey | None = None

    def resolved_idempotency_key(self) -> str | None:
        return self.idempotency_key or self.idem_key

"""Public playground request types. No caller-supplied tool or model names."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Investigation(StrictInput):
    case: Literal["split", "deduction", "duplicate", "receipt", "bundle", "unclear"]
    payments: list[int | float | str] | None = Field(default=None, max_length=8)
    outage: bool = False
    model: bool = False
    adaptive: bool = False


class Decision(StrictInput):
    ticket: str = Field(min_length=1, max_length=64)
    choice: Literal["approve", "return"]

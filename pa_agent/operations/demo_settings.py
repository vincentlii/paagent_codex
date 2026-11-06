"""Host-owned execution settings, independent of model identity and cutover."""

from decimal import Decimal
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, field_serializer, model_serializer
from pa_agent.ai.stop_entry_policy import StopLimitEntryPolicy


class DemoExecutionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    schema_version: Literal[1] = 1
    notional_usdt: Annotated[Decimal, Field(gt=0, le=1_000_000_000, decimal_places=8)] = Decimal(
        "500"
    )
    limit_validity_hours: Annotated[int, Field(strict=True, ge=1, le=24)] = 3
    generation: Annotated[int, Field(strict=True, ge=0)] = 0
    stop_exit_mode: Literal["limit", "market"] | None = None
    min_net_rr: Annotated[Decimal, Field(gt=0, le=100, allow_inf_nan=False)] | None = None
    stop_entry_policy: StopLimitEntryPolicy | None = None

    @field_validator("notional_usdt", "min_net_rr", mode="before")
    @classmethod
    def reject_boolean(cls, value):
        if isinstance(value, bool):
            raise ValueError("notional_must_be_decimal")
        return value

    @field_validator("notional_usdt", "min_net_rr")
    @classmethod
    def canonical_decimal(cls, value):
        return value.normalize() if value is not None else None

    @field_serializer("notional_usdt")
    def serialize_decimal(self, value):
        return format(value.normalize(), "f")

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        value = handler(self)
        for key in ("stop_exit_mode", "min_net_rr", "stop_entry_policy"):
            if getattr(self, key) is None:
                value.pop(key, None)
        return value

    @property
    def fingerprint(self):
        raw = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()


def validate_demo_settings(value):
    required = {"notional_usdt", "limit_validity_hours"}
    optional = {"stop_exit_mode", "min_net_rr", "stop_entry_policy"}
    if (not isinstance(value, dict) or not required.issubset(value)
            or set(value) - required - optional):
        raise ValueError("invalid_demo_execution_settings")
    return DemoExecutionPolicy.model_validate(value)


def is_serialized_demo_policy(value):
    """Required legacy members remain mandatory; new policy fields are optional."""
    required = {"schema_version", "notional_usdt", "limit_validity_hours", "generation"}
    return (isinstance(value, dict) and required.issubset(value)
            and set(value).issubset(DemoExecutionPolicy.model_fields))

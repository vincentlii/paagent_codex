"""Frozen execution tolerance; never changes the trader's structural candidate."""
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING, localcontext
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StopLimitEntryPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    protocol: Literal["stop_limit_entry_v1"] = "stop_limit_entry_v1"
    max_bps: Annotated[Decimal, Field(gt=0, le=100)] = Decimal("5")
    max_risk_fraction: Annotated[Decimal, Field(gt=0, le=1)] = Decimal("0.1")

    @field_validator("max_bps", "max_risk_fraction", mode="before")
    @classmethod
    def reject_boolean(cls, value):
        if isinstance(value, bool):
            raise ValueError("stop_entry_tolerance_boolean")
        return value

    def limit_price(self, trigger: Decimal, stop: Decimal, side: str, tick: Decimal):
        with localcontext() as arithmetic:
            arithmetic.prec=64
            if (any(not v.is_finite() or v <= 0 for v in (trigger, stop, tick))
                    or side not in {"buy", "sell"} or trigger % tick
                    or not (stop < trigger if side == "buy" else trigger < stop)):
                raise ValueError("stop_entry_geometry")
            tolerance = min(trigger * self.max_bps / 10000,
                            abs(trigger - stop) * self.max_risk_fraction)
            raw = trigger + tolerance if side == "buy" else trigger - tolerance
            rounding = ROUND_FLOOR if side == "buy" else ROUND_CEILING
            return (raw / tick).to_integral_value(rounding=rounding) * tick

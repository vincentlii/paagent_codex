"""P0 CME micro-futures port definition only; no broker, signer or live route."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Protocol

from pydantic import Field, model_validator

from .playbook_paper import Contract

SHA = r"^[0-9a-f]{64}$"


class MicroContract(Contract):
    broker: str = Field(min_length=1)
    broker_contract_id: str = Field(min_length=1)
    exchange: Literal["CME"]
    root: Literal["MNQ", "MES"]
    expiry: date
    currency: Literal["USD"]
    tick: Decimal = Field(gt=0, allow_inf_nan=False)
    point_value_usd: Decimal = Field(gt=0, allow_inf_nan=False)
    qualified_at: int = Field(gt=0, strict=True)
    specification_sha256: str = Field(pattern=SHA)

    @model_validator(mode="after")
    def outright_specification(self):
        if self.tick != Decimal("0.25") or self.point_value_usd != {"MNQ": 2, "MES": 5}[self.root]:
            raise ValueError("CME micro outright tick or point value differs from this interface")
        return self


class FuturesOrder(Contract):
    client_id: str = Field(min_length=1, max_length=128)
    plan_id: str = Field(min_length=1)
    version: str = Field(pattern=SHA)
    snapshot: str = Field(pattern=SHA)
    account: str = Field(min_length=1)
    environment: Literal["paper", "live"]
    contract: MicroContract
    price_market: Literal["CME:MNQ", "CME:MES"]
    price_basis: Literal["cme_native_unadjusted"]
    role: Literal["entry", "stop", "target", "reduce"]
    side: Literal["buy", "sell"]
    quantity: int = Field(gt=0, strict=True)
    order_type: Literal["limit", "stop_market", "market"]
    price: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    stop: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    submitted_before: int = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def native_order_shape(self):
        if self.price_market != "CME:" + self.contract.root:
            raise ValueError("execution prices must belong to the qualified micro contract")
        expected = {"entry": "limit", "stop": "stop_market", "target": "limit", "reduce": "market"}[
            self.role
        ]
        if self.order_type != expected:
            raise ValueError("order role and execution type differ")
        if (
            (self.price is not None) != (self.order_type == "limit")
            or (self.stop is not None) != (self.order_type == "stop_market")
            or any(
                value % self.contract.tick for value in (self.price, self.stop) if value is not None
            )
        ):
            raise ValueError("order prices are missing, extraneous or off tick")
        if self.contract.qualified_at >= self.submitted_before:
            raise ValueError("contract qualification must precede the submission deadline")
        return self


class FuturesOrderView(Contract):
    client_id: str = Field(min_length=1)
    broker_order_id: str | None = None
    state: Literal[
        "unknown", "acknowledged", "working", "partial", "filled", "cancelled", "rejected"
    ]
    quantity: int = Field(gt=0, strict=True)
    filled: int | None = Field(default=None, ge=0, strict=True)
    observed_at: int = Field(gt=0, strict=True)
    evidence_sha256: str = Field(pattern=SHA)

    @model_validator(mode="after")
    def actual_fill(self):
        if self.filled is not None and self.filled > self.quantity:
            raise ValueError("actual fill exceeds original order quantity")
        if self.state == "filled" and self.filled != self.quantity:
            raise ValueError("filled state requires complete actual fill evidence")
        if self.state == "partial" and not (
            self.filled is not None and 0 < self.filled < self.quantity
        ):
            raise ValueError("partial state requires a measured partial fill")
        return self


class FuturesAccountView(Contract):
    broker: str = Field(min_length=1)
    account: str = Field(min_length=1)
    environment: Literal["paper", "live"]
    currency: Literal["USD"]
    observed_at: int = Field(gt=0, strict=True)
    complete: bool = Field(strict=True)
    # Keys are exact qualified broker contract IDs, never continuous roots.
    net_positions: dict[str, Annotated[int, Field(strict=True)]]
    open_order_ids: tuple[str, ...]
    available_margin_usd: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    evidence_sha256: str = Field(pattern=SHA)


class CmeExecutionPort(Protocol):
    """Future broker boundary; implementing the protocol does not approve execution.

    The future owner must independently provide fresh complete account/position,
    fees, margin, session and fill-ledger evidence, serialize one account owner,
    and protect measured partial fills before cancelling any remaining entry.
    CME brokers need not provide exchange-native reduce-only: adapters must
    enforce plan-owned remaining quantities without reversing the position.
    """

    broker: str
    account: str
    environment: Literal["paper", "live"]

    def qualify(self, root: Literal["MNQ", "MES"], expiry: date) -> MicroContract: ...

    def reconcile(self) -> FuturesAccountView: ...

    def submit(self, order: FuturesOrder) -> FuturesOrderView: ...

    def lookup(self, client_id: str) -> FuturesOrderView: ...

    def cancel(self, client_id: str) -> FuturesOrderView: ...

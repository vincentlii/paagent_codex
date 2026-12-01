"""Public market cost observations against an explicit Paper fee policy."""

from decimal import Decimal, InvalidOperation

from pydantic import Field, model_serializer

from .playbook_market import XYZ
from .playbook_paper import EXPECTED_COST_MODEL, Contract, Quote, validate_cost_model
from .runner import clock, digest, public_info

COST_ENTRY_BLOCKERS = ("fee_terms_changed", "cost_inputs_unavailable")


class CostGateError(ValueError):
    """A bounded public refusal code, suitable for Host status and audit."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


class CostPolicy(Contract):
    valid_until: int = Field(gt=0, strict=True)
    growth_mode: str
    deployer_fee_scale: Decimal = Field(ge=0)
    maker: Decimal = Field(ge=0, lt=1)
    taker: Decimal = Field(ge=0, lt=1)
    min_notional: Decimal = Field(gt=0)
    multiplier: Decimal = Field(gt=0)
    max_spread: Decimal = Field(gt=0)
    slippage_points: Decimal = Field(gt=0)
    funding_rate_stress: Decimal = Field(gt=0)
    funding_periods: int = Field(ge=1, le=24, strict=True)
    price_tick: Decimal = Field(gt=0)
    max_age_ms: int = Field(gt=0, le=30_000, strict=True)
    max_mark_oracle_bps: Decimal | None = Field(default=None, gt=0, le=10_000)

    @model_serializer(mode="wrap")
    def compatible_dump(self, handler):
        value = handler(self)
        if self.max_mark_oracle_bps is None:
            value.pop("max_mark_oracle_bps", None)
        return value

    def require_entry_policy(self):
        if self.max_mark_oracle_bps is None:
            raise ValueError("explicit mark/oracle deviation policy is required for new entry")


class ManagementQuote(Contract):
    market: str
    known: int
    expires: int
    bid: Decimal = Field(gt=0)
    ask: Decimal = Field(gt=0)
    slippage: Decimal = Field(gt=0)
    depth_quantity: Decimal = Field(gt=0)
    tick: Decimal = Field(gt=0)
    lot: Decimal = Field(gt=0)
    multiplier: Decimal = Field(gt=0)
    min_notional: Decimal = Field(gt=0)
    public_evidence: dict


def reference_price(context, key):
    try:
        raw = context[key]
        if not isinstance(raw, str):
            raise TypeError("expected original decimal string")
        price = Decimal(raw)
        if not price.is_finite() or price <= 0:
            raise ValueError("invalid reference price")
    except (InvalidOperation, KeyError, TypeError, ValueError) as exc:
        raise CostGateError(
            "mark_oracle_unavailable", f"mark/oracle price evidence is unavailable: {key}"
        ) from exc
    return price


def market_observation(policy, book, metadata, now, *, management=False, requested_at=None):
    if requested_at is not None and not 0 <= requested_at <= now < requested_at + policy.max_age_ms:
        raise CostGateError(
            "market_collection_stale", "market metadata collection is stale or clock-invalid"
        )
    market = XYZ[0]
    if (
        not isinstance(book, dict)
        or book.get("coin") != market
        or type(book.get("time")) is not int
    ):
        raise ValueError("book market or clock mismatch")
    if not 0 <= now - book["time"] < policy.max_age_ms:
        raise ValueError("stale book")
    meta, contexts = metadata
    assets = meta["universe"]
    indices = [i for i, asset in enumerate(assets) if asset["name"] == market]
    if len(indices) != 1 or len(contexts) != len(assets):
        raise ValueError("ambiguous market metadata")
    index = indices[0]
    asset, context = assets[index], contexts[index]
    if (
        asset.get("isDelisted")
        or type(asset["szDecimals"]) is not int
        or not 0 <= asset["szDecimals"] <= 6
    ):
        raise ValueError("fee or instrument terms changed")
    bids, asks = [
        [(Decimal(row["px"]), Decimal(row["sz"])) for row in side] for side in book["levels"]
    ]
    if (
        not bids
        or not asks
        or any(not p.is_finite() or not q.is_finite() or p <= 0 or q <= 0 for p, q in bids + asks)
    ):
        raise ValueError("invalid L2 depth")
    if any(len({price for price, _ in side}) != len(side) for side in (bids, asks)):
        raise ValueError("duplicate L2 price on one side of the book")
    bid, ask = max(p for p, _ in bids), min(p for p, _ in asks)
    if bid >= ask or (not management and ask - bid > policy.max_spread):
        raise ValueError("spread is outside the approved stress policy")
    slippage = policy.slippage_points if management else max(policy.slippage_points, ask - bid)
    depth = min(
        sum(q for p, q in bids if p >= bid - slippage),
        sum(q for p, q in asks if p <= ask + slippage),
    )
    reference_price(context, "markPx")
    oldest = min(book["time"], requested_at) if requested_at is not None else book["time"]
    quote = ManagementQuote(
        market=market,
        known=now,
        expires=oldest + policy.max_age_ms,
        bid=bid,
        ask=ask,
        slippage=slippage,
        depth_quantity=depth,
        tick=policy.price_tick,
        lot=Decimal(1).scaleb(-asset["szDecimals"]),
        multiplier=policy.multiplier,
        min_notional=policy.min_notional,
        public_evidence={
            "book_time": book["time"],
            "book_sha256": digest(book),
            "instrument_sha256": digest(asset),
            "mark_price": context["markPx"],
            **({"collection_started_at": requested_at} if requested_at is not None else {}),
        },
    )
    return quote, asset, context


def from_public(policy, book, metadata, now, *, requested_at=None, cost_model=None):
    validate_cost_model(cost_model)
    policy.require_entry_policy()
    quote, asset, context = market_observation(
        policy, book, metadata, now, requested_at=requested_at
    )
    if now >= policy.valid_until:
        raise CostGateError("cost_policy_expired", "stale fee policy")
    if (
        asset.get("growthMode") != policy.growth_mode
        or Decimal(asset["deployerFeeScale"]) != policy.deployer_fee_scale
    ):
        raise CostGateError("fee_terms_changed", "fee terms changed from the frozen policy")
    mark, oracle = (
        Decimal(quote.public_evidence["mark_price"]),
        reference_price(context, "oraclePx"),
    )
    deviation = abs(mark - oracle) / oracle * Decimal(10_000)
    if abs(mark - oracle) * Decimal(10_000) > policy.max_mark_oracle_bps * oracle:
        raise CostGateError(
            "mark_oracle_deviation", "mark/oracle deviation exceeds the frozen entry policy"
        )
    try:
        funding_rate = Decimal(context["funding"])
    except (InvalidOperation, KeyError, TypeError, ValueError) as exc:
        raise ValueError("funding evidence is unavailable") from exc
    if not funding_rate.is_finite():
        raise ValueError("funding evidence is invalid")
    rate = max(policy.funding_rate_stress, abs(funding_rate))
    # The venue settles funding against the oracle price. Retain the higher
    # observable prices in the entry estimate to keep the bound conservative.
    funding_notional = max(quote.ask, mark, oracle)
    funding = funding_notional * rate * policy.funding_periods
    return Quote.model_validate(
        quote.model_dump()
        | {
            "expires": min(policy.valid_until, quote.expires),
            "basis": "paper_observed_inputs",
            "maker": policy.maker,
            "taker": policy.taker,
            "funding_per_unit": funding,
            **(
                {
                    "expected_funding_per_unit": funding_notional
                    * abs(funding_rate)
                    * policy.funding_periods
                }
                if cost_model == EXPECTED_COST_MODEL
                else {}
            ),
            "public_evidence": quote.public_evidence
            | {
                "fee_policy_sha256": digest(policy.model_dump()),
                "funding_rate": context["funding"],
                "price_integrity_protocol": "mark_oracle_gate_v1",
                "oracle_price": context["oraclePx"],
                "mark_oracle_bps": str(deviation),
                "max_mark_oracle_bps": str(policy.max_mark_oracle_bps),
                "metadata_sha256": digest(metadata),
            },
        }
    )


def public_quote_inputs():
    started = clock()
    metadata = public_info({"type": "metaAndAssetCtxs", "dex": "xyz"})
    book = public_info({"type": "l2Book", "coin": XYZ[0]})
    return started, clock(), book, metadata


def collect_quote(policy, *, cost_model=None):
    started, received, book, metadata = public_quote_inputs()
    return from_public(
        policy, book, metadata, received, requested_at=started, cost_model=cost_model
    )

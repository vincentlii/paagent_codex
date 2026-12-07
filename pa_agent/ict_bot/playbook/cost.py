"""Public market cost observations against an explicit Paper fee policy."""

from decimal import Decimal, InvalidOperation

from pydantic import Field, model_serializer

from .playbook_market import XYZ, FeeSentinelResult, VenueSpec, check_fee_drift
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
    max_maker_fee: Decimal | None = Field(default=None, ge=0, lt=1)
    max_taker_fee: Decimal | None = Field(default=None, ge=0, lt=1)

    @model_serializer(mode="wrap")
    def compatible_dump(self, handler):
        value = handler(self)
        for optional in ("max_mark_oracle_bps", "max_maker_fee", "max_taker_fee"):
            if getattr(self, optional) is None:
                value.pop(optional, None)
        return value

    def to_venue_spec(self, base: VenueSpec | None = None) -> VenueSpec:
        from .playbook_market import HYPERLIQUID_XYZ100_SPEC

        template = HYPERLIQUID_XYZ100_SPEC if base is None else base
        return VenueSpec(
            venue_id=template.venue_id,
            primary_market=template.primary_market,
            paired_market=template.paired_market,
            price_tick=self.price_tick,
            lot_size=template.lot_size,
            multiplier=self.multiplier,
            min_notional=self.min_notional,
            expected_maker_fee=self.maker,
            expected_taker_fee=self.taker,
            max_maker_fee=self.max_maker_fee if self.max_maker_fee is not None else self.maker,
            max_taker_fee=self.max_taker_fee if self.max_taker_fee is not None else self.taker,
            expected_growth_mode=self.growth_mode,
            expected_deployer_fee_scale=self.deployer_fee_scale,
            has_hourly_funding=template.has_hourly_funding,
            primary_selection_mode=template.primary_selection_mode,
        )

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


def check_venue_fee_sentinel(
    policy: CostPolicy,
    *,
    spec: VenueSpec | None = None,
    observed_maker=None,
    observed_taker=None,
    asset: dict | None = None,
) -> FeeSentinelResult:
    """Enforce VenueSpec fee-drift sentinel; raise CostGateError on ceiling breach or mode flip."""
    effective_spec = policy.to_venue_spec(spec) if spec is None else spec
    result = check_fee_drift(
        effective_spec,
        observed_maker=policy.maker if observed_maker is None else observed_maker,
        observed_taker=policy.taker if observed_taker is None else observed_taker,
        observed_growth_mode=asset.get("growthMode") if asset is not None else policy.growth_mode,
        observed_deployer_fee_scale=(
            asset.get("deployerFeeScale") if asset is not None else policy.deployer_fee_scale
        ),
    )
    if result.blocked:
        raise CostGateError(
            "fee_terms_changed",
            f"venue fee sentinel blocked entry ({', '.join(result.reasons)})",
        )
    return result


def from_public(
    policy,
    book,
    metadata,
    now,
    *,
    requested_at=None,
    cost_model=None,
    observed_maker=None,
    observed_taker=None,
    venue_spec: VenueSpec | None = None,
):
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
    if (
        venue_spec is not None
        or observed_maker is not None
        or observed_taker is not None
        or policy.max_maker_fee is not None
        or policy.max_taker_fee is not None
    ):
        check_venue_fee_sentinel(
            policy,
            spec=venue_spec,
            observed_maker=observed_maker,
            observed_taker=observed_taker,
            asset=asset,
        )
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

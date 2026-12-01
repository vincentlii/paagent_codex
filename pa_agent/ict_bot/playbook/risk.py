"""Shared closed-trade risk mathematics; source ledgers remain separate."""

from datetime import datetime
from decimal import Decimal

from pydantic import Field

from .playbook_market import NY
from .playbook_paper import Contract


class RiskLimits(Contract):
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    daily_loss_r: Decimal = Field(default=Decimal(2), gt=0)
    weekly_loss_r: Decimal = Field(default=Decimal(5), gt=0)
    max_consecutive_losses: int = Field(default=3, ge=1, strict=True)
    max_drawdown_r: Decimal = Field(default=Decimal(15), gt=0)
    expectation_min_trades: int = Field(default=40, ge=40, strict=True)


def risk_gate(values, limits, risk_cash, now, *, reserve=Decimal(1)):
    if (
        type(now) is not int
        or now < 0
        or not risk_cash.is_finite()
        or risk_cash <= 0
        or not reserve.is_finite()
        or not 0 < reserve <= 1
    ):
        raise ValueError("invalid risk clock, cash or reserved risk")
    trades = sorted((row for row in values if row["traded"]), key=lambda row: row["closed_at"])
    today = datetime.fromtimestamp(now / 1000, NY).date()
    daily = weekly = cumulative = high = Decimal(0)
    streak = 0
    returns = []
    drawdown_breached = False
    for trade in trades:
        if type(trade["closed_at"]) is not int or not 0 <= trade["closed_at"] <= now:
            raise ValueError("risk clock precedes recorded execution")
        value = Decimal(trade["net_cash"]) / risk_cash
        if not value.is_finite():
            raise ValueError("unknown closed-trade cash cannot enter risk mathematics")
        day = datetime.fromtimestamp(trade["closed_at"] / 1000, NY).date()
        returns.append(value)
        cumulative += value
        high = max(high, cumulative)
        drawdown_breached |= high - cumulative >= limits.max_drawdown_r
        if day == today:
            daily += value
            streak = streak + 1 if value < 0 else 0
        if day.isocalendar()[:2] == today.isocalendar()[:2]:
            weekly += value
    if drawdown_breached:
        return "version_drawdown_stop"
    if len(returns) >= limits.expectation_min_trades:
        count = Decimal(len(returns))
        average = sum(returns) / count
        variance = sum((value - average) ** 2 for value in returns) / (count - 1)
        if average + Decimal("1.685") * (variance / count).sqrt() < 0:
            return "version_expectation_stop"
    if daily - reserve < -limits.daily_loss_r:
        return "daily_loss_budget"
    if weekly - reserve < -limits.weekly_loss_r:
        return "weekly_loss_budget"
    if streak >= limits.max_consecutive_losses:
        return "consecutive_loss_stop"
    return None

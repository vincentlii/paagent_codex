"""Published 2026-2027 NYSE regular-session research calendar, not OKX venue hours."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from pa_agent.ict_bot.wake import Session

SOURCE = "https://www.nyse.com/markets/hours-calendars"
VERIFIED_ON = "2026-12-07"
VERIFIED_YEARS = (2026, 2027)
HOLIDAYS_2026 = frozenset(
    {
        "2026-01-01",
        "2026-01-19",
        "2026-02-16",
        "2026-04-03",
        "2026-05-25",
        "2026-06-19",
        "2026-07-03",
        "2026-09-07",
        "2026-11-26",
        "2026-12-25",
    }
)
EARLY_CLOSE_2026 = frozenset({"2026-11-27", "2026-12-24"})

# Verified official NYSE 2027 holiday and 13:00 ET early-close schedule.
# Juneteenth (Sat 06-19) observed Fri 06-18; Independence Day (Sun 07-04) observed Mon 07-05;
# Christmas Day (Sat 12-25) observed Fri 12-24 (full closure, not early close).
HOLIDAYS_2027 = frozenset(
    {
        "2027-01-01",
        "2027-01-18",
        "2027-02-15",
        "2027-03-26",
        "2027-05-31",
        "2027-06-18",
        "2027-07-05",
        "2027-09-06",
        "2027-11-25",
        "2027-12-24",
    }
)
EARLY_CLOSE_2027 = frozenset({"2027-11-26"})

HOLIDAYS_BY_YEAR = {2026: HOLIDAYS_2026, 2027: HOLIDAYS_2027}
EARLY_CLOSE_BY_YEAR = {2026: EARLY_CLOSE_2026, 2027: EARLY_CLOSE_2027}


def calendar_coverage_end() -> date:
    return date(max(VERIFIED_YEARS), 12, 31)


def days_until_expiry(asof_day: date) -> int:
    return (calendar_coverage_end() - asof_day).days


def session_for(day: str) -> Session | None:
    value = date.fromisoformat(day)
    if value.year not in VERIFIED_YEARS:
        raise ValueError("research calendar needs an explicitly verified year update")
    holidays = HOLIDAYS_BY_YEAR[value.year]
    early_closes = EARLY_CLOSE_BY_YEAR[value.year]
    if value.weekday() >= 5 or day in holidays:
        return None
    tz = ZoneInfo("America/New_York")
    start = datetime.combine(value, time(9, 30), tz)
    end = datetime.combine(value, time(13 if day in early_closes else 16), tz)
    return Session(day, int(start.timestamp() * 1000), int(end.timestamp() * 1000))

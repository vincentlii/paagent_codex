"""Published 2026 NYSE regular-session research calendar, not OKX venue hours."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from pa_agent.ict_bot.wake import Session

SOURCE = "https://www.nyse.com/markets/hours-calendars"
VERIFIED_ON = "2026-10-29"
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


def session_for(day: str) -> Session | None:
    value = date.fromisoformat(day)
    if value.year != 2026:
        raise ValueError("research calendar needs an explicitly verified year update")
    if value.weekday() >= 5 or day in HOLIDAYS_2026:
        return None
    tz = ZoneInfo("America/New_York")
    start = datetime.combine(value, time(9, 30), tz)
    end = datetime.combine(value, time(13 if day in EARLY_CLOSE_2026 else 16), tz)
    return Session(day, int(start.timestamp() * 1000), int(end.timestamp() * 1000))

"""Regular US equity sessions, including holidays, early closes, and DST."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import exchange_calendars as xcals


@lru_cache(maxsize=1)
def calendar():
    return xcals.get_calendar("XNYS", start="1990-01-01", end="2050-12-31")


@lru_cache(maxsize=8192)
def add_sessions(day: str, n: int) -> str:
    cal = calendar()
    session = cal.date_to_session(day, direction="previous")
    return cal.session_offset(session, n).strftime("%Y-%m-%d")


def completed_bars(bars: list[dict], now: datetime | None = None) -> tuple[list[dict], dict]:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must include a timezone")
    cal = calendar()
    # Give public feeds fifteen minutes after the official close to settle.
    cutoff = now - timedelta(minutes=15)
    day = now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    expected = cal.date_to_session(day, direction="previous")
    if cal.session_close(expected).to_pydatetime() > cutoff:
        expected = cal.previous_session(expected)
    expected_day = expected.strftime("%Y-%m-%d")
    out = [b for b in bars if b["date"] <= expected_day and cal.is_session(b["date"])]
    recent_missing = []
    if out:
        observed = {b['date'] for b in out}
        recent_missing = [d.strftime('%Y-%m-%d') for d in cal.sessions_in_range(out[max(0,len(out)-63)]['date'],expected_day)
                          if d.strftime('%Y-%m-%d') not in observed]
    return out, {
        "recent_missing": recent_missing,
        "as_of": out[-1]["date"] if out else None,
        "expected_session": expected_day,
        "stale": not out or out[-1]["date"] < expected_day,
        "excluded_unfinished": sum(b["date"] > expected_day for b in bars),
    }

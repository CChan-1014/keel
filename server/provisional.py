"""A provisional daily bar from 5-minute data, for when the daily-history provider lags.

Nasdaq's daily history often posts the newest session hours after the close. The 5-minute feed
already has the finished session. Measured against official bars on both desks: high, low and close
agree within about 0.2%; the first 5-minute open can differ from the official opening print by up to
~1%; and the feed's volume is 22-38% LOWER than consolidated volume. So volume is rescaled by the
median official/5-minute ratio over recent sessions where both exist, but ONLY if that ratio is stable
(coefficient of variation <= 15%). Where it is not (TSLA's ratio ranged 0.5-1.3 across sessions), volume
is assumed average for the day, which keeps volume-gated signals quiet instead of guessing. The bar is flagged
``provisional``: it is never journaled, and it is replaced the moment the official bar appears.
"""
from statistics import mean, median, pstdev

from .sessions import calendar

BAR_SECONDS = 300


def _regular_rows(intraday, day, cal):
    if not cal.is_session(day):
        return [], 0
    opens, closes = cal.session_open(day).timestamp(), cal.session_close(day).timestamp()
    rows = [b for b in intraday if isinstance(b['time'], int) and opens <= b['time'] < closes]
    return rows, int((closes - opens) / BAR_SECONDS)


def _complete(rows, expected, day, cal):
    if expected <= 0 or len(rows) < 0.95 * expected:
        return False
    opens, closes = cal.session_open(day).timestamp(), cal.session_close(day).timestamp()
    return rows[0]['time'] <= opens + 2 * BAR_SECONDS and rows[-1]['time'] >= closes - 3 * BAR_SECONDS


def volume_scale(intraday, daily_bars, cal=None, max_sessions=8):
    """(median official / 5-minute volume, coefficient of variation) over recent complete sessions; None if < 3."""
    cal = cal or calendar()
    official = {b['date']: b['volume'] for b in daily_bars[-30:]}
    ratios = []
    for day in sorted({b['date'] for b in intraday}, reverse=True):
        if day not in official or not official[day]:
            continue
        rows, expected = _regular_rows(intraday, day, cal)
        if _complete(rows, expected, day, cal):
            total = sum(r['volume'] for r in rows)
            if total > 0:
                ratios.append(official[day] / total)
        if len(ratios) >= max_sessions:
            break
    if len(ratios) < 3:
        return None
    return median(ratios), pstdev(ratios) / mean(ratios)


MAX_CV = 0.15


def build_bar(intraday, day, daily_bars, cal=None):
    """The provisional daily bar for ``day``, or None if the 5-minute data does not cover the session."""
    cal = cal or calendar()
    rows, expected = _regular_rows(intraday, day, cal)
    if not _complete(rows, expected, day, cal):
        return None
    raw = sum(r['volume'] for r in rows)
    calibration = volume_scale(intraday, daily_bars, cal)
    if calibration and calibration[1] <= MAX_CV and 0.5 <= calibration[0] <= 3.0:
        volume, scale, how = raw * calibration[0], calibration[0], 'scaled'
    else:
        recent = [b['volume'] for b in daily_bars[-20:] if b['volume']]
        if len(recent) < 10:
            return None
        volume, scale, how = mean(recent), None, 'assumed'     # relative volume reads exactly 1.0
    return {'date': day, 'open': rows[0]['open'], 'high': max(r['high'] for r in rows),
            'low': min(r['low'] for r in rows), 'close': rows[-1]['close'], 'volume': volume,
            'provisional': True, 'volume_scale': scale, 'volume_basis': how}

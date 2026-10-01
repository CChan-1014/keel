"""Opening gaps and whether they fill.

Definitions (fixed, causal, not tuned):
  gap       the open differs from the previous close by at least MIN_ATR of the previous bar's ATR(14).
  up / down the open is above / below the previous close.
  fill      price later trades back to the previous close: for an up gap a low at or below it, for a down gap a high
            at or above it. The gap day itself counts (an intraday fill).
  true gap  additionally, the day's whole range sits outside the previous bar's range (no overlap).
The usable question for a daily-bar tool is conditional: given the gap is STILL OPEN at the close of the gap day (so a
decision can be made after the close), how likely and how soon is a fill? Same-day fills are reported separately because
they cannot be traded from daily data.
"""
import math

MIN_ATR = 0.5
HORIZONS = (1, 5, 10, 20, 60)
BUCKETS = ((0.5, 1.0, "0.5–1 ATR"), (1.0, 2.0, "1–2 ATR"), (2.0, 99.0, "2+ ATR"))


def bucket(size_atr: float) -> str | None:
    for lo, hi, name in BUCKETS:
        if lo <= size_atr < hi:
            return name
    return None


def find_gaps(bars, atr, start=15, min_atr=MIN_ATR):
    """Every gap with its fill history. ``atr[i-1]`` is the ATR known before bar i opens."""
    out = []
    n = len(bars)
    for i in range(max(1, start), n):
        a = atr[i - 1]
        if not a:
            continue
        prev_close, o = bars[i - 1]["close"], bars[i]["open"]
        size = o - prev_close
        if abs(size) < min_atr * a:
            continue
        up = size > 0
        true_gap = bars[i]["low"] > bars[i - 1]["high"] if up else bars[i]["high"] < bars[i - 1]["low"]
        fill_day = None
        for j in range(i, n):
            if (bars[j]["low"] <= prev_close) if up else (bars[j]["high"] >= prev_close):
                fill_day = j
                break
        # Furthest retrace toward the fill level so far, as a share of the gap (1.0 = filled).
        stop = fill_day if fill_day is not None else n - 1
        if up:
            deepest = o - min(b["low"] for b in bars[i:stop + 1])
        else:
            deepest = max(b["high"] for b in bars[i:stop + 1]) - o
        out.append({"index": i, "date": bars[i]["date"], "direction": "up" if up else "down", "prev_close": prev_close, "open": o,
                    "size": abs(size), "size_pct": abs(size) / prev_close, "size_atr": abs(size) / a, "true_gap": bool(true_gap),
                    "fill_index": fill_day, "days_to_fill": None if fill_day is None else fill_day - i,
                    "filled_same_day": fill_day == i, "retrace": min(1.0, max(0.0, deepest / abs(size)))})
    return out


def fill_stats(gaps, n_bars):
    """Conditional fill statistics, split by direction and size: gaps still open at the gap day's close.

    Gaps too recent to have had ``h`` sessions to fill are excluded from the horizon-h rate (no peeking)."""
    out = {}
    for direction in ("up", "down", "all"):
        for _, _, name in BUCKETS + ((0.0, 0.0, "all"),):
            rows = [g for g in gaps if (direction == "all" or g["direction"] == direction) and (name == "all" or bucket(g["size_atr"]) == name)]
            open_at_close = [g for g in rows if not g["filled_same_day"]]
            if not rows:
                continue
            entry = {"n": len(rows), "same_day": sum(g["filled_same_day"] for g in rows) / len(rows), "open_n": len(open_at_close)}
            for h in HORIZONS:
                eligible = [g for g in open_at_close if g["index"] + h < n_bars]
                entry[f"p{h}"] = (sum(g["fill_index"] is not None and g["fill_index"] - g["index"] <= h for g in eligible) / len(eligible)) if len(eligible) >= 8 else None
                entry[f"n{h}"] = len(eligible)
            days = sorted(g["days_to_fill"] for g in open_at_close if g["fill_index"] is not None)
            entry["median_days"] = days[len(days) // 2] if days else None
            out[f"{direction}|{name}"] = entry
    return out


def open_gaps(bars, atr, lookback=250, min_atr=MIN_ATR):
    """Gaps in the last ``lookback`` sessions that price has not yet revisited, nearest to price first."""
    n = len(bars)
    price = bars[-1]["close"]
    rows = [g for g in find_gaps(bars, atr, start=max(1, n - lookback), min_atr=min_atr) if g["fill_index"] is None]
    for g in rows:
        g["distance"] = g["prev_close"] - price                # negative: the fill level is below price
        g["distance_pct"] = g["prev_close"] / price - 1
        g["distance_atr"] = g["distance"] / atr[-1] if atr[-1] else None
        g["age"] = n - 1 - g["index"]
    return sorted(rows, key=lambda g: abs(g["distance_pct"]))

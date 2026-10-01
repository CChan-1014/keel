"""The price map: where price might go back to, and how far a normal day reaches.

Three parts, all computed from daily bars:
  gaps            opening gaps price has not yet revisited, with the fill level, its distance and the measured odds
  mean reversion  how stretched price is from its 20-day mean, with the measured odds of a snap-back
  ATR levels      a ladder of 1, 2 and 3 ATR above and below, the ordinary one-day reach, stops and bands
Every odds figure is shown beside a CONTROL: the chance that price touches a random level at the same distance. That is
what the research found: a gap (or a stretch) is revisited about as often as any level that far away, and large gaps
less often. So these are useful levels and targets, not magnets.
"""
from . import gaps as G
from .indicators import atr_adx, ema

LADDER = (1, 2, 3)
CHART_GAP_MAX = 0.15   # draw gap levels on the chart only within 15% of price


def _bucket_evidence(structure, bucket, direction):
    """Pooled (event, control) fill odds for a gap bucket, from the research, for the exploratory and the unseen stocks."""
    out = {}
    for name in ("exploratory", "unseen"):
        row = (((structure or {}).get("gaps") or {}).get(name) or {}).get("h10", {}).get(bucket, {}).get(direction)
        if row:
            out[name] = {"event": row["event"], "control": row["control"], "n": row["n"]}
    return out or None


def _own_stretches(x, h=10):
    """This stock's own history of first closes at least 2 sigma from the 20-day mean, and how often the mean was touched."""
    rows = {"below": [], "above": []}
    n = x.n
    for i in range(253, n - h):
        lo, up, mid = x.bb_lo[i], x.bb_up[i], x.bb_mid[i]
        if mid is None or x.bb_lo[i - 1] is None:
            continue
        was = x.c[i - 1] <= x.bb_lo[i - 1] or x.c[i - 1] >= x.bb_up[i - 1]
        if was:
            continue
        below, above = x.c[i] <= lo, x.c[i] >= up
        if not (below or above):
            continue
        days = next((k for k in range(1, h + 1) if (x.h[i + k] >= mid if below else x.l[i + k] <= mid)), None)
        rows["below" if below else "above"].append(days)
    out = {}
    for k, v in rows.items():
        if len(v) >= 8:
            hit = [d for d in v if d is not None]
            out[k] = {"n": len(v), "touched": len(hit) / len(v), "median_days": sorted(hit)[len(hit) // 2] if hit else None}
    return out


def _atr_calibration(x, window=250):
    """Share of recent days whose close-to-close move stayed within 1 ATR (ATR is a range, not a standard deviation)."""
    lo = max(15, x.n - window)
    moves = [abs(x.c[i] - x.c[i - 1]) <= x.atr[i - 1] for i in range(lo, x.n) if x.atr[i - 1]]
    rng = [(x.h[i] - x.l[i]) <= x.atr[i - 1] for i in range(lo, x.n) if x.atr[i - 1]]
    return {"close_within_1atr": sum(moves) / len(moves) if moves else None, "range_within_1atr": sum(rng) / len(rng) if rng else None, "days": len(moves)}


def build(x, structure=None):
    n, c, a = x.n, x.c[-1], x.atr[-1]
    if not a or n < 260:
        return None
    bars, atr = x.bars, x.atr
    all_gaps = G.find_gaps(bars, atr, start=15)
    own = G.fill_stats(all_gaps, n)
    open_ = G.open_gaps(bars, atr, lookback=250)
    gaps = []
    for g in open_[:6]:
        b = G.bucket(g["size_atr"])
        gaps.append({"date": g["date"], "direction": g["direction"], "level": g["prev_close"], "open": g["open"], "size_pct": g["size_pct"],
                     "size_atr": g["size_atr"], "bucket": b, "true_gap": g["true_gap"], "age": g["age"], "distance_pct": g["distance_pct"],
                     "distance_atr": g["distance_atr"], "retrace": g["retrace"],
                     "evidence": _bucket_evidence(structure, b, g["direction"]),
                     "own": {k: own.get(f"{g['direction']}|{b}", {}).get(k) for k in ("n", "p10", "median_days")}})
    last = next((g for g in all_gaps if g["index"] == n - 1), None)
    new_gap = None if not last else {k: last[k] for k in ("date", "direction", "size_pct", "size_atr", "filled_same_day", "prev_close", "open")}
    recent = [{k: g[k] for k in ("date", "direction", "size_pct", "size_atr", "days_to_fill", "filled_same_day")} for g in all_gaps[-6:]][::-1]

    mid, up, lo = x.bb_mid[-1], x.bb_up[-1], x.bb_lo[-1]
    sd = (up - mid) / 2 if up is not None else None
    z = (c - mid) / sd if sd else None
    state = None if z is None else ("stretched high" if z >= 2 else "above average" if z >= 1 else "stretched low" if z <= -2 else "below average" if z <= -1 else "near its average")
    e21 = x.ema21[-1]
    mean = {"z": z, "state": state, "mean": mid, "upper": up, "lower": lo, "ema21": e21,
            "atr_from_ema21": None if e21 is None else (c - e21) / a, "own": _own_stretches(x),
            "evidence": {nm: ((((structure or {}).get("mean") or {}).get(nm) or {}).get("h10", {}).get("stretch") or {}) for nm in ("exploratory", "unseen")}}

    ladder = [{"atr": m * s, "price": c + m * s * a, "pct": m * s * a / c} for m in (1, 2, 3) for s in (-1, 1)]
    ladder.sort(key=lambda r: -r["atr"])
    hh, ll = max(x.h[-22:]), min(x.l[-22:])
    atr_block = {"atr": a, "atr_pct": a / c, "close": c, "ladder": ladder, "expected_low": c - a, "expected_high": c + a,
                 "calibration": _atr_calibration(x), "chandelier_long": hh - 3 * a, "chandelier_short": ll + 3 * a,
                 "band_upper": None if e21 is None else e21 + 2 * a, "band_lower": None if e21 is None else e21 - 2 * a, "ema21": e21,
                 "high22": hh, "low22": ll}
    # Only levels reasonably near price are drawn on the chart (a far one would stretch the scale); the card lists them all.
    chart_gaps = [{"date": g["date"], "direction": g["direction"], "level": g["level"], "size_atr": g["size_atr"]}
                  for g in gaps if abs(g["distance_pct"]) <= CHART_GAP_MAX][:3]
    return {"as_of": x.dates[-1], "gaps": {"open": gaps, "open_total": len(open_), "new": new_gap, "recent": recent,
                                           "own": {k: v for k, v in own.items() if k.endswith("|all")}},
            "mean": mean, "atr": atr_block, "chart_gaps": chart_gaps, "evidence": structure and {
                "signals_unseen": structure.get("new_signals_unseen"), "fill_rates": structure.get("gap_fill_rates")}}


def atr_band(bars, start_date, mult=2.0):
    """EMA21 plus/minus ``mult`` ATR as chart points (the ribbon around price)."""
    closes = [b["close"] for b in bars]
    mid, atr = ema(closes, 21), atr_adx(bars)[0]
    upper, lower = [], []
    for b, m, a in zip(bars, mid, atr):
        if m is not None and a is not None and b["date"] >= start_date:
            upper.append({"time": b["date"], "value": round(m + mult * a, 2)})
            lower.append({"time": b["date"], "value": round(m - mult * a, 2)})
    return {"upper": upper, "lower": lower, "mult": mult}

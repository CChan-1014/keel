"""Causal daily indicators. No backfills and no centered windows."""
import math


def validate_bars(bars):
    previous = ""
    for b in bars:
        if b["date"] <= previous:
            raise ValueError("daily bars must have unique, increasing dates")
        values = [b[k] for k in ("open", "high", "low", "close", "volume")]
        if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in values):
            raise ValueError(f"non-finite OHLCV on {b['date']}")
        o, h, l, c, v = values
        if min(o, h, l, c) <= 0 or v < 0 or l > min(o, c) or h < max(o, c) or h < l:
            raise ValueError(f"invalid OHLCV on {b['date']}")
        previous = b["date"]


def sanitize_bars(bars, max_repair=0.05):
    """Repair or drop provider-glitch bars instead of letting one bad print kill the model.

    A bar whose open/close lies outside its own high-low range (seen in Nasdaq's feed, e.g.
    2023-06-05 for several large caps) gets its range widened to include them, but only if that
    widens the range by at most ``max_repair`` of the close; anything worse, non-finite, or
    non-positive is dropped. Returns (clean_bars, report); every change is listed for audit.
    """
    clean, repaired, dropped = [], [], []
    previous = ""
    for b in bars:
        try:
            vals = [float(b[k]) for k in ("open", "high", "low", "close", "volume")]
        except (KeyError, TypeError, ValueError):
            dropped.append({"date": b.get("date"), "why": "unparseable"})
            continue
        o, h, l, c, v = vals
        if not all(math.isfinite(x) for x in vals) or min(o, h, l, c) <= 0 or v < 0:
            dropped.append({"date": b["date"], "why": "non-finite or non-positive"})
            continue
        if b["date"] <= previous:
            dropped.append({"date": b["date"], "why": "duplicate or out-of-order date"})
            continue
        hi, lo = max(o, h, l, c), min(o, h, l, c)
        if hi != h or lo != l:
            if (hi - lo - (h - l)) / c > max_repair:
                dropped.append({"date": b["date"], "why": "range inconsistent beyond repair limit"})
                continue
            repaired.append({"date": b["date"], "was": [o, h, l, c], "high": hi, "low": lo})
            b = {**b, "high": hi, "low": lo}
        clean.append(b)
        previous = b["date"]
    return clean, {"repaired": repaired, "dropped": dropped}


def ema(values, n):
    out = [None] * len(values)
    if len(values) < n:
        return out
    value = sum(values[:n]) / n
    out[n-1] = value
    alpha = 2 / (n + 1)
    for i in range(n, len(values)):
        value += alpha * (values[i] - value)
        out[i] = value
    return out


def atr_adx(bars, n=14):
    size = len(bars)
    atr, adx, plus, minus = ([None] * size for _ in range(4))
    if size <= n:
        return atr, adx, plus, minus
    tr, up, down = [], [], []
    for i in range(1, size):
        b, p = bars[i], bars[i-1]
        tr.append(max(b['high']-b['low'], abs(b['high']-p['close']), abs(b['low']-p['close'])))
        u, d = b['high']-p['high'], p['low']-b['low']
        up.append(u if u > d and u > 0 else 0.0)
        down.append(d if d > u and d > 0 else 0.0)
    a, u, d = (sum(v[:n])/n for v in (tr, up, down))
    dx = []
    for i in range(n, size):
        if i > n:
            a, u, d = ((old*(n-1)+v[i-1])/n for old,v in ((a,tr),(u,up),(d,down)))
        atr[i] = a
        plus[i], minus[i] = ((100*u/a, 100*d/a) if a else (0.0, 0.0))
        total = plus[i] + minus[i]
        dx.append(100*abs(plus[i]-minus[i])/total if total else 0.0)
        if len(dx) == n:
            adx[i] = sum(dx)/n
        elif len(dx) > n:
            adx[i] = (adx[i-1]*(n-1)+dx[-1])/n
    return atr, adx, plus, minus

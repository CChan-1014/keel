"""Price band for MSTR.

The one-month and one-quarter bases are a weighted blend of four readings
of the same daily tape:

- a log-price trend (60% from the last 63 sessions, 40% from the last 252)
- straight support and resistance through recent swing pivots
- bitcoin's own drift, passed through MSTR's beta, with alpha shrunk halfway
  toward zero
- the distribution of what MSTR actually did over the next stretch when the
  macro backdrop looked like today's

Street targets are not an input. Gross bitcoin parity is a reference level,
not a forecast: debt and preferred stock are not subtracted.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from .sessions import add_sessions
from .indicators import atr_adx, ema, validate_bars

REG_SHORT = 63
REG_LONG = 252
STRUCTURE_LOOKBACK = 189
CONE_SESSIONS = 756
PATH_SESSIONS = 756
PIVOT_WING = 5
EXTEND_DRAW = 21
MAX_LINE_DISTANCE = 0.30   # hide trendlines more than 30% from today's close

# A missing piece is dropped and these weights are renormalized.
WEIGHTS = {"Trend": 0.30, "Trendlines": 0.15, "Bitcoin": 0.25, "History": 0.30}


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def quantile(xs: list[float], p: float) -> float:
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    idx = p * (len(s) - 1)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    w = idx - lo
    return s[lo] * (1 - w) + s[hi] * w


def _linreg(values: list[float]) -> tuple[float, float, float, float] | None:
    n = len(values)
    if n < 8:
        return None
    xs = list(range(n))
    mx = (n - 1) / 2
    my = _mean(values)
    varx = sum((x - mx) ** 2 for x in xs)
    if varx <= 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, values))
    slope = cov / varx
    intercept = my - slope * mx
    resid = [y - (intercept + slope * x) for x, y in zip(xs, values)]
    ss_res = sum(r * r for r in resid)
    ss_tot = sum((y - my) ** 2 for y in values)
    r2 = 0.0 if ss_tot <= 0 else 1 - ss_res / ss_tot
    dof = n - 2
    sigma = math.sqrt(ss_res / dof) if dof > 0 else 0.0
    return slope, intercept, r2, sigma


def _ols(xs: list[float], ys: list[float]) -> dict | None:
    n = len(xs)
    if n < 20 or n != len(ys):
        return None
    mx, my = _mean(xs), _mean(ys)
    varx = sum((x - mx) ** 2 for x in xs)
    vary = sum((y - my) ** 2 for y in ys)
    if varx <= 0 or vary <= 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    beta = cov / varx
    return {
        "alpha": my - beta * mx,
        "beta": beta,
        "corr": cov / math.sqrt(varx * vary),
        "n": n,
    }


class _Series:
    def __init__(self, pairs: list[tuple[str, float]]):
        clean = [(d, v) for d, v in pairs if d and v is not None and math.isfinite(v) and v > 0]
        clean.sort()
        dedup = {d: v for d, v in clean}
        self.dates = list(dedup)
        self.values = [dedup[d] for d in self.dates]

    def at(self, day: str, lookback: int = 0) -> float | None:
        if not self.dates:
            return None
        # Latest print on or before `day`, within `lookback` calendar days.
        lo, hi = 0, len(self.dates)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.dates[mid] <= day:
                lo = mid + 1
            else:
                hi = mid
        i = lo - 1
        if i < 0:
            return None
        gap = (date.fromisoformat(day) - date.fromisoformat(self.dates[i])).days
        if gap > lookback:
            return None
        return self.values[i]


def _align(series: _Series, dates: list[str]) -> list[float | None]:
    return [series.at(d) for d in dates]


def _sma_last(closes: list[float], n: int) -> float | None:
    if len(closes) < n:
        return None
    return _mean(closes[-n:])


def _sma_points(bars: list[dict], n: int, start_date: str) -> list[dict]:
    if len(bars) < n:
        return []
    acc = 0.0
    out = []
    for i, bar in enumerate(bars):
        acc += bar["close"]
        if i >= n:
            acc -= bars[i - n]["close"]
        if i >= n - 1 and bar["date"] >= start_date:
            out.append({"time": bar["date"], "value": round(acc / n, 2)})
    return out


def _rsi(closes: list[float], n: int = 14) -> float | None:
    if len(closes) < n + 1:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gain = sum(max(d, 0.0) for d in deltas[:n]) / n
    loss = sum(max(-d, 0.0) for d in deltas[:n]) / n
    for d in deltas[n:]:
        gain = (gain * (n - 1) + max(d, 0.0)) / n
        loss = (loss * (n - 1) + max(-d, 0.0)) / n
    if loss == 0:
        return 50.0 if gain == 0 else 100.0
    rs = gain / loss
    return 100 - 100 / (1 + rs)


def _vol(closes: list[float], n: int) -> float | None:
    if len(closes) < n + 1:
        return None
    rets = []
    for i in range(len(closes) - n, len(closes)):
        prev = closes[i - 1]
        if prev <= 0:
            return None
        rets.append(closes[i] / prev - 1)
    m = _mean(rets)
    var = sum((r - m) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(252)


def _max_dd(closes: list[float]) -> float | None:
    if len(closes) < 2:
        return None
    peak = closes[0]
    worst = 0.0
    for c in closes:
        peak = max(peak, c)
        worst = min(worst, c / peak - 1)
    return worst


def _return(closes: list[float], n: int) -> float | None:
    if len(closes) <= n or closes[-n - 1] <= 0:
        return None
    return closes[-1] / closes[-n - 1] - 1


def _pivots(bars: list[dict], wing: int = PIVOT_WING) -> tuple[list[int], list[int]]:
    highs, lows = [], []
    n = len(bars)
    for i in range(wing, n - wing):
        hh = [bars[j]["high"] for j in range(i - wing, i + wing + 1)]
        ll = [bars[j]["low"] for j in range(i - wing, i + wing + 1)]
        if bars[i]["high"] == max(hh) and hh.count(bars[i]["high"]) == 1:
            highs.append(i)
        if bars[i]["low"] == min(ll) and ll.count(bars[i]["low"]) == 1:
            lows.append(i)
    return highs, lows


def _best_line(bars: list[dict], idxs: list[int], kind: str, start: int) -> dict | None:
    """Current descriptive line; confirmed pivots, ATR tolerance, later breaks veto.

    This line can redraw as new pivots confirm. Never project its current shape
    backward to generate historical trades; the swing engine is independent.
    """
    pts = [i for i in idxs if i >= start and i + PIVOT_WING < len(bars)][-12:]
    if len(pts) < 3:
        return None
    atr, *_ = atr_adx(bars)
    last, best = len(bars)-1, None
    field = 'low' if kind == 'support' else 'high'
    direction = 1 if kind == 'support' else -1
    for a,i1 in enumerate(pts):
        for i2 in pts[a+1:]:
            if i2-i1 < 10:
                continue
            slope = (bars[i2][field]-bars[i1][field])/(i2-i1)
            intercept = bars[i1][field]-slope*i1
            touches = [i for i in pts if i >= i1 and atr[i] and
                       abs(bars[i][field]-(intercept+slope*i)) <= 0.5*atr[i]]
            if len(touches) < 3:
                continue
            broken, run, violations = False, 0, 0
            for i in range(i1,last+1):
                value = intercept+slope*i
                if value <= 0 or not atr[i]:
                    broken = True
                    break
                distance = direction*(value-bars[i]['close'])/atr[i]
                violations += distance > 0.5
                if i > i2:
                    run = run+1 if distance > 0.5 else 0
                    if run >= 2 or distance > 1.5:
                        broken = True
                        break
            if broken or violations/(last-i1+1) > 0.15:
                continue
            end = intercept+slope*last
            if direction*(bars[last]['close']-end) <= 0:
                continue
            age = last-touches[-1]
            score = 3*len(touches)+(i2-i1)/60-age/30-violations
            candidate = {'kind':kind,'slope':slope,'intercept':intercept,'i1':i1,'i2':i2,
                         'touches':len(touches),'last_touch_ago':age,'score':score,
                         'confirmed_at':bars[i2+PIVOT_WING]['date']}
            if best is None or score > best['score']:
                best = candidate
    return best


def _log_channel(closes: list[float], horizon: int) -> dict | None:
    if len(closes) < 20 or any(c <= 0 for c in closes):
        return None
    fit = _linreg([math.log(c) for c in closes])
    if not fit:
        return None
    slope, intercept, r2, sigma = fit
    n = len(closes)
    def level(steps, band):
        return math.exp(intercept + slope * (n - 1 + steps) + band * sigma)
    return {
        "base": level(horizon, 0),
        "bull": level(horizon, 1),
        "bear": level(horizon, -1),
        "r2": r2,
        "slope": slope,
        "intercept": intercept,
        "sigma": sigma,
        "week_pct": math.exp(slope * 5) - 1,
    }


def _clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _trail_ratio(vals: list[float | None], i: int, n: int) -> float | None:
    if i - n < 0:
        return None
    a, b = vals[i - n], vals[i]
    if a is None or b is None or a == 0:
        return None
    return b / a - 1


def _trail_diff(vals: list[float | None], i: int, n: int) -> float | None:
    if i - n < 0:
        return None
    a, b = vals[i - n], vals[i]
    if a is None or b is None:
        return None
    return b - a


def _trail_median(vals: list[float | None], i: int, n: int) -> float | None:
    window = [v for v in vals[max(0, i - n + 1): i + 1] if v is not None]
    if len(window) < max(40, int(n * 0.7)):
        return None
    return quantile(window, 0.5)


def _scores(btc, qqq, vix, dxy, yld, start: int) -> list[dict | None]:
    out: list[dict | None] = [None] * len(btc)
    for i in range(max(0, start), len(btc)):
        parts = {}
        b = _trail_ratio(btc, i, 21)
        if b is not None:
            parts["btc"] = _clip(b / 0.12)
        q = _trail_ratio(qqq, i, 21)
        if q is not None:
            parts["qqq"] = _clip(q / 0.06)
        med = _trail_median(vix, i, 252)
        if med is not None and vix[i] is not None:
            parts["vix"] = _clip((med - vix[i]) / 8)
        d = _trail_ratio(dxy, i, 21)
        if d is not None:
            parts["dxy"] = _clip(-d / 0.02)
        y = _trail_diff(yld, i, 21)
        if y is not None:
            parts["us10y"] = _clip(-y / 0.25)
        if len(parts) < 2:
            out[i] = None
        else:
            out[i] = {"score": sum(parts.values()) / len(parts), "parts": parts}
    return out


def _signal_row(sig_id: str, label: str, raw: float | None, kind: str, score: float | None) -> dict:
    if raw is None:
        text = "—"
    elif kind == "bp":
        text = f"{raw * 100:+.1f} bp"
    else:
        text = f"{raw * 100:+.1f}%"
    return {"id": sig_id, "label": label, "raw": raw, "text": text, "score": score}


def _beta_fit(m_closes, b_vals, n: int) -> dict | None:
    xs, ys = [], []
    start = max(1, len(m_closes) - n)
    for i in range(start, len(m_closes)):
        if b_vals[i] is None or b_vals[i - 1] is None:
            continue
        if b_vals[i - 1] <= 0 or m_closes[i - 1] <= 0:
            continue
        xs.append(b_vals[i] / b_vals[i - 1] - 1)
        ys.append(m_closes[i] / m_closes[i - 1] - 1)
    return _ols(xs, ys)


def _history_indexes(closes, scores, horizon: int, current: float | None) -> tuple[list[int], bool]:
    """Starts of past stretches. Prefer ones whose macro score is close to today's."""
    start = max(0, len(closes) - CONE_SESSIONS - horizon)
    plain = []
    paired = []
    for i in range(start, len(closes) - horizon):
        if closes[i] <= 0:
            continue
        plain.append(i)
        sc = scores[i] if i < len(scores) else None
        if sc is not None:
            paired.append((sc["score"], i))
    current_keys = set((scores[-1] or {}).get('parts', {})) if scores else set()
    conditioned = [i for s, i in paired if current is not None and abs(s-current) <= 0.35
                   and set((scores[i] or {}).get('parts', {})) == current_keys]
    if len(conditioned) >= 30:
        return conditioned, True
    if len(plain) < 30:
        return [], False
    return plain, False


def _forward_cone(closes, scores, horizon: int, current: float | None) -> dict | None:
    indexes, conditioned = _history_indexes(closes, scores, horizon, current)
    if not indexes:
        return None
    use = [closes[i + horizon] / closes[i] - 1 for i in indexes]
    return {
        "p10": quantile(use, 0.10),
        "p50": quantile(use, 0.50),
        "p90": quantile(use, 0.90),
        "n": len(use),
        "conditioned": conditioned,
    }


def _likely_path(
    closes,
    scores,
    horizon: int,
    current: float | None,
    last: float,
    last_date: str,
    support: dict | None,
    resistance: dict | None,
) -> dict | None:
    """Median path of similar stretches, plus how often the finish landed near it."""
    indexes, conditioned = _history_indexes(closes, scores, horizon, current)
    if not indexes or last <= 0:
        return None
    medians = []
    for step in range(1, horizon + 1):
        rets = [closes[i + step] / closes[i] - 1 for i in indexes]
        if len(rets) < 30:
            return None
        medians.append(quantile(rets, 0.5))
    ends = [closes[i + horizon] / closes[i] - 1 for i in indexes]
    p50 = medians[-1]
    dest = 1 + p50
    if dest <= 0:
        return None
    near = sum(1 for ret in ends if abs((1 + ret) / dest - 1) <= 0.10) / len(ends)
    points = [{"time": last_date, "value": round(last, 2)}]
    for step, ret in enumerate(medians, start=1):
        points.append({"time": add_sessions(last_date, step), "value": round(last * (1 + ret), 2)})

    last_i = len(closes) - 1

    def project(geom):
        if not geom:
            return None
        value = geom["intercept"] + geom["slope"] * (last_i + horizon)
        return value if value > 0 else None

    res_v = project(resistance)
    sup_v = project(support)
    above = inside = below = None
    if res_v is not None and sup_v is not None and sup_v < res_v:
        res_ret = res_v / last - 1
        sup_ret = sup_v / last - 1
        n = len(ends)
        above_n = sum(1 for ret in ends if ret >= res_ret)
        below_n = sum(1 for ret in ends if ret <= sup_ret)
        above = above_n / n
        below = below_n / n
        inside = max(0.0, 1 - above - below)
    return {
        "price": round(last * dest, 2),
        "return": round(p50, 4),
        "near": round(near, 4),
        "n": len(ends),
        "conditioned": conditioned,
        "path": points,
        "resistance": None if res_v is None else round(res_v, 2),
        "support": None if sup_v is None else round(sup_v, 2),
        "above_resistance": None if above is None else round(above, 4),
        "inside": None if inside is None else round(inside, 4),
        "below_support": None if below is None else round(below, 4),
    }


def _paths(m_closes, b_vals, horizon: int) -> list[list[float]]:
    out = []
    start = max(horizon, len(m_closes) - PATH_SESSIONS)
    for i in range(start, len(m_closes)):
        if b_vals[i] is None or b_vals[i - horizon] is None:
            continue
        if b_vals[i - horizon] <= 0 or m_closes[i - horizon] <= 0:
            continue
        out.append([
            round(b_vals[i] / b_vals[i - horizon] - 1, 4),
            round(m_closes[i] / m_closes[i - horizon] - 1, 4),
        ])
    return out


def _cap_return(price: float, close: float, horizon: int) -> float:
    cap = 0.60 if horizon <= 21 else 1.00
    lo, hi = close * (1 - cap), close * (1 + cap)
    return min(hi, max(lo, price))


def _ordered(bear, base, bull):
    bear, base, bull = sorted((bear, base, bull))[0], base, sorted((bear, base, bull))[2]
    # Keep the base where the blend put it; only push the wings outside it.
    bear = min(bear, base)
    bull = max(bull, base)
    if bull - bear < abs(base) * 0.01:
        bull = base * 1.02
        bear = base * 0.98
    return bear, base, bull


def _blend(parts: list[dict]) -> tuple[float, float, float, list[dict]]:
    usable = [p for p in parts if p.get("base") is not None and p.get("weight", 0) > 0]
    total = sum(p["weight"] for p in usable)
    if total <= 0:
        raise ValueError("no inputs")
    for p in usable:
        p["weight"] = p["weight"] / total
        p["bear"], p["base"], p["bull"] = _ordered(p["bear"], p["base"], p["bull"])
    base = sum(p["base"] * p["weight"] for p in usable)
    bull = sum(p["bull"] * p["weight"] for p in usable)
    bear = sum(p["bear"] * p["weight"] for p in usable)
    bear, base, bull = _ordered(bear, base, bull)
    return bear, base, bull, usable


_PHRASE = {
    "btc": "bitcoin over 21 sessions is",
    "qqq": "QQQ over 21 sessions is",
    "vix": "VIX versus its one-year median is",
    "dxy": "the dollar over 21 sessions is",
    "us10y": "the 10-year yield over 21 sessions is",
}


def _regime_sentence(score: float | None, signals: list[dict], beta63: dict | None, beta_noun: str = "bitcoin") -> str:
    if score is None:
        lean = "The macro tape is too incomplete to lean on"
    elif score > 0.35:
        lean = "The macro tape leans risk-on"
    elif score < -0.35:
        lean = "The macro tape leans risk-off"
    else:
        lean = "The macro tape is mixed"
    bits = []
    for sig in signals:
        if sig["raw"] is None or sig["id"] not in _PHRASE:
            continue
        bits.append(f"{_PHRASE[sig['id']]} {sig['text']}")
    sentence = lean
    if bits:
        sentence += ": " + "; ".join(bits[:4])
    sentence += "."
    if beta63:
        sentence += (
            f" Over the last {beta63['n']} sessions the beta to {beta_noun} is "
            f"{beta63['beta']:.2f} and the correlation is {beta63['corr']:.2f}."
        )
    return sentence


def _line_points(bars, geom, start_index: int, extend: int) -> list[dict]:
    if not geom:
        return []
    last = len(bars) - 1
    i1 = max(geom["i1"], start_index)
    v1 = geom["intercept"] + geom["slope"] * i1
    vend = geom["intercept"] + geom["slope"] * (last + extend)
    if v1 <= 0 or vend <= 0:
        return []
    # A support or resistance line that is nowhere near price today says nothing useful; do not draw it.
    if abs(vend / bars[last]["close"] - 1) > MAX_LINE_DISTANCE:
        return []
    return [
        {"time": bars[i1]["date"], "value": round(v1, 2)},
        {"time": add_sessions(bars[last]["date"], extend), "value": round(vend, 2)},
    ]


def _reg_points(bars, geom_reg, start_index: int, extend: int) -> list[dict]:
    if not geom_reg:
        return []
    origin = geom_reg["start"]
    slope = geom_reg["slope"]
    intercept = geom_reg["intercept"]
    points = []
    begin = max(origin, start_index)
    for i in range(begin, len(bars)):
        value = math.exp(intercept + slope * (i - origin))
        points.append({"time": bars[i]["date"], "value": round(value, 2)})
    last_i = len(bars) - 1
    for step in sorted({x for x in (5, 10, 15, extend) if 0 < x <= extend}):   # extend=0: draw nothing past the last bar
        value = math.exp(intercept + slope * (last_i - origin + step))
        points.append({"time": add_sessions(bars[last_i]["date"], step), "value": round(value, 2)})
    # Unique times, last write wins.
    dedup = {p["time"]: p for p in points}
    return [dedup[k] for k in sorted(dedup)]


# A call needs two reads on the same side. A read votes only when its two
# extremes differ by this much, with at least this many finished sessions each.
STANCE_NEED = 2
STANCE_HORIZON = 21
STANCE_MIN_N = 80
STANCE_MIN_GAP = 0.02
_STANCE_EXTREMES = {
    "rsi": ("high", "low"),
    "macd": ("up", "down"),
    "sma": ("bull", "bear"),
    "macro": ("on", "off"),
    "trend": ("up", "down"),
}
_STANCE_NAMES = {
    "rsi": "RSI",
    "macd": "MACD",
    "sma": "Moving averages",
    "macro": "Macro",
    "trend": "63-session trend",
}


def _pct_points(value: float) -> str:
    return f"{value * 100:+.1f}%"


def _rsi_series(closes: list[float], n: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    if len(closes) < n + 1:
        return out
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gain = sum(max(d, 0.0) for d in deltas[:n]) / n
    loss = sum(max(-d, 0.0) for d in deltas[:n]) / n

    def reading(g: float, l: float) -> float:
        if l == 0:
            return 50.0 if g == 0 else 100.0
        rs = g / l
        return 100 - 100 / (1 + rs)

    out[n] = reading(gain, loss)
    for offset, delta in enumerate(deltas[n:], start=n + 1):
        gain = (gain * (n - 1) + max(delta, 0.0)) / n
        loss = (loss * (n - 1) + max(-delta, 0.0)) / n
        out[offset] = reading(gain, loss)
    return out


def _macd_hist_series(closes: list[float]) -> list[float | None]:
    hist: list[float | None] = [None] * len(closes)
    if len(closes) < 26:
        return hist
    k_fast = 2 / 13
    k_slow = 2 / 27
    fast = sum(closes[:12]) / 12
    slow = sum(closes[:26]) / 26
    for i in range(12, 26):
        fast = closes[i] * k_fast + fast * (1 - k_fast)
    macd_vals: list[tuple[int, float]] = [(25, fast - slow)]
    for i in range(26, len(closes)):
        fast = closes[i] * k_fast + fast * (1 - k_fast)
        slow = closes[i] * k_slow + slow * (1 - k_slow)
        macd_vals.append((i, fast - slow))
    if len(macd_vals) < 9:
        return hist
    k_sig = 2 / 10
    acc = sum(v for _, v in macd_vals[:9]) / 9
    hist[macd_vals[8][0]] = macd_vals[8][1] - acc
    for i, value in macd_vals[9:]:
        acc = value * k_sig + acc * (1 - k_sig)
        hist[i] = value - acc
    return hist


def _sma_series(closes: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    acc = 0.0
    for i, close in enumerate(closes):
        acc += close
        if i >= n:
            acc -= closes[i - n]
        if i >= n - 1:
            out[i] = acc / n
    return out


def _slope_series(closes: list[float], n: int = 63) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    for i in range(n - 1, len(closes)):
        window = closes[i - n + 1:i + 1]
        if any(close <= 0 for close in window):
            continue
        ys = [math.log(close) for close in window]
        xmean = (n - 1) / 2
        ymean = sum(ys) / n
        varx = sum((x - xmean) ** 2 for x in range(n))
        cov = sum((x - xmean) * (ys[x] - ymean) for x in range(n))
        out[i] = cov / varx
    return out


def _stance_states(closes, scores) -> list[dict]:
    rsi = _rsi_series(closes)
    hist = _macd_hist_series(closes)
    sma50 = _sma_series(closes, 50)
    sma200 = _sma_series(closes, 200)
    slope = _slope_series(closes, 63)
    rows = []
    for i, close in enumerate(closes):
        if rsi[i] is None:
            rsi_state = None
        elif rsi[i] > 70:
            rsi_state = "high"
        elif rsi[i] < 30:
            rsi_state = "low"
        else:
            rsi_state = "mid"
        if hist[i] is None:
            macd_state = None
        elif hist[i] > 0:
            macd_state = "up"
        elif hist[i] < 0:
            macd_state = "down"
        else:
            macd_state = "flat"
        if sma50[i] is None or sma200[i] is None:
            sma_state = None
        elif close > sma50[i] > sma200[i]:
            sma_state = "bull"
        elif close < sma50[i] < sma200[i]:
            sma_state = "bear"
        else:
            sma_state = "mix"
        sc = None if scores[i] is None else scores[i]["score"]
        if sc is None:
            macro_state = None
        elif sc > 0.35:
            macro_state = "on"
        elif sc < -0.35:
            macro_state = "off"
        else:
            macro_state = "mix"
        if slope[i] is None:
            trend_state = None
        elif slope[i] > 0:
            trend_state = "up"
        else:
            trend_state = "down"
        rows.append({
            "rsi": rsi_state,
            "macd": macd_state,
            "sma": sma_state,
            "macro": macro_state,
            "trend": trend_state,
            "rsi_value": rsi[i],
            "hist": hist[i],
            "sma50": sma50[i],
            "sma200": sma200[i],
            "slope": slope[i],
            "score": sc,
        })
    return rows


def _stance_tables(samples: list[tuple[dict, float]]) -> dict:
    tables = {}
    for rule, (left, right) in _STANCE_EXTREMES.items():
        left_rets = [fwd for states, fwd in samples if states[rule] == left]
        right_rets = [fwd for states, fwd in samples if states[rule] == right]
        tables[rule] = {
            "left": left,
            "right": right,
            "n_left": len(left_rets),
            "n_right": len(right_rets),
            "m_left": None if not left_rets else quantile(left_rets, 0.5),
            "m_right": None if not right_rets else quantile(right_rets, 0.5),
        }
    return tables


def _stance_votes(tables: dict) -> dict:
    """Map an extreme state to +1 (buy) or -1 (sell). Missing means the rule abstains."""
    votes = {}
    for rule, table in tables.items():
        if table["n_left"] < STANCE_MIN_N or table["n_right"] < STANCE_MIN_N:
            votes[rule] = None
            continue
        gap = table["m_left"] - table["m_right"]
        if abs(gap) < STANCE_MIN_GAP:
            votes[rule] = None
            continue
        if gap > 0:
            votes[rule] = {table["left"]: 1, table["right"]: -1}
        else:
            votes[rule] = {table["left"]: -1, table["right"]: 1}
    return votes


def _call_label(net: int) -> str:
    if net >= STANCE_NEED:
        return "Buy"
    if net <= -STANCE_NEED:
        return "Sell"
    return "Stand aside"


def _bucket_phrase(name: str, rets: list[float]) -> str:
    if not rets:
        return f"no {name.lower()} call on the checked sessions"
    up = sum(1 for value in rets if value > 0) / len(rets)
    return (
        f"{name} on {len(rets)} checked sessions, median next month {_pct_points(quantile(rets, 0.5))}, "
        f"{up * 100:.0f}% finished higher"
    )


def _now_clause(rule: str, state: dict) -> str:
    if rule == "rsi":
        if state["rsi_value"] is None:
            return "RSI is unavailable"
        if state["rsi"] == "high":
            return f"RSI is {state['rsi_value']:.0f}, above 70"
        if state["rsi"] == "low":
            return f"RSI is {state['rsi_value']:.0f}, below 30"
        return f"RSI is {state['rsi_value']:.0f}, between 30 and 70"
    if rule == "macd":
        if state["hist"] is None:
            return "MACD is unavailable"
        side = "above" if state["hist"] > 0 else "below" if state["hist"] < 0 else "on"
        return f"MACD is {side} its signal line"
    if rule == "sma":
        if state["sma50"] is None or state["sma200"] is None:
            return "The moving averages are unavailable"
        if state["sma"] == "bull":
            return "Price, the 50-day, and the 200-day are stacked upward"
        if state["sma"] == "bear":
            return "Price, the 50-day, and the 200-day are stacked downward"
        return "Price is not in a full stack with the 50-day and the 200-day"
    if rule == "macro":
        if state["score"] is None:
            return "The macro score is unavailable"
        if state["macro"] == "on":
            return f"The macro score is {state['score']:+.2f}, risk-on"
        if state["macro"] == "off":
            return f"The macro score is {state['score']:+.2f}, risk-off"
        return f"The macro score is {state['score']:+.2f}, mixed"
    if state["slope"] is None:
        return "The 63-session trend is unavailable"
    word = "rising" if state["slope"] > 0 else "falling"
    return f"The 63-session trend is {word}"


def _history_clause(rule: str, table: dict, qualified: bool) -> str:
    left, right = table["left"], table["right"]
    names = {
        ("rsi", "high"): "Days above 70",
        ("rsi", "low"): "Days below 30",
        ("macd", "up"): "Days with MACD above the signal",
        ("macd", "down"): "Days with MACD below the signal",
        ("sma", "bull"): "Full up stacks",
        ("sma", "bear"): "Full down stacks",
        ("macro", "on"): "Risk-on days",
        ("macro", "off"): "Risk-off days",
        ("trend", "up"): "Rising trends",
        ("trend", "down"): "Falling trends",
    }
    if table["m_left"] is None or table["m_right"] is None:
        return "There is not enough finished history on both sides yet."
    better = left if table["m_left"] >= table["m_right"] else right
    worse_median = table["m_right"] if better == left else table["m_left"]
    better_median = table["m_left"] if better == left else table["m_right"]
    better_n = table["n_left"] if better == left else table["n_right"]
    worse_n = table["n_right"] if better == left else table["n_left"]
    worse_state = right if better == left else left
    sentence = (
        f"{names[(rule, better)]} were followed by a median next month of "
        f"{_pct_points(better_median)} over {better_n} sessions. "
        f"{names[(rule, worse_state)]} were followed by "
        f"{_pct_points(worse_median)} over {worse_n}."
    )
    if not qualified:
        if min(table["n_left"], table["n_right"]) < STANCE_MIN_N:
            return sentence + " That sample is still short, so this one does not vote."
        return sentence + " The gap is under 2 points, so this one does not vote."
    return sentence


def build_stance(closes: list[float], scores: list) -> dict:
    """Buy, sell, or stand aside from five reads, judged on this stock's finished months."""
    states = _stance_states(closes, scores)
    samples = []
    for i in range(len(closes) - STANCE_HORIZON):
        if closes[i] <= 0 or states[i]["sma"] is None or states[i]["trend"] is None:
            continue
        samples.append((i, states[i], closes[i + STANCE_HORIZON] / closes[i] - 1))
    tables = _stance_tables([(state, fwd) for _, state, fwd in samples])
    vote_map = _stance_votes(tables)
    today = states[-1]
    rows = []
    net = 0
    for rule in ("rsi", "macd", "sma", "macro", "trend"):
        mapping = vote_map[rule]
        state_name = today[rule]
        vote = 0 if mapping is None or state_name is None else mapping.get(state_name, 0)
        net += vote
        vote_label = "Buy" if vote > 0 else "Sell" if vote < 0 else "No vote"
        rows.append({
            "id": rule,
            "name": _STANCE_NAMES[rule],
            "vote": vote,
            "vote_label": vote_label,
            "detail": _now_clause(rule, today) + ". " + _history_clause(rule, tables[rule], mapping is not None),
        })
    label = _call_label(net)
    buys = [row["name"] for row in rows if row["vote"] > 0]
    sells = [row["name"] for row in rows if row["vote"] < 0]

    def join(names: list[str]) -> str:
        if not names:
            return "none"
        if len(names) == 1:
            return names[0]
        return ", ".join(names[:-1]) + " and " + names[-1]

    record_rows = {"Buy": [], "Sell": [], "Stand aside": []}
    learned = None
    learned_at = -999
    for idx, (i, state, fwd) in enumerate(samples):
        if idx < 500:
            continue
        if learned is None or idx - learned_at >= STANCE_HORIZON:
            usable = [(past, past_fwd) for j, past, past_fwd in samples[:idx] if j + STANCE_HORIZON <= i]
            learned = _stance_votes(_stance_tables(usable))
            learned_at = idx
        net_i = 0
        for rule, mapping in learned.items():
            if mapping is not None and state[rule] is not None:
                net_i += mapping.get(state[rule], 0)
        record_rows[_call_label(net_i)].append(fwd)
    buy_rets = record_rows["Buy"]
    blocked_buy = label == "Buy" and bool(buy_rets) and quantile(buy_rets, 0.5) < 0
    if blocked_buy:
        label = "Stand aside"
        summary = (
            f"Buy votes: {join(buys)}. Sell votes: {join(sells)}. "
            f"That would be a buy, but when this rule said buy on the checked history the next month was down, "
            f"so the call is stand aside."
        )
    else:
        summary = (
            f"Buy votes: {join(buys)}. Sell votes: {join(sells)}. "
            f"A buy or a sell needs {STANCE_NEED} votes on the same side, so the call is {label.lower()}."
        )
    record = (
        "Exploratory conditional-return diagnostics; these are not executed-trade results. "
        "The sides were re-read only on months that had already finished. "
        + _bucket_phrase("Buy", record_rows["Buy"])
        + ". "
        + _bucket_phrase("Sell", record_rows["Sell"])
        + ". "
        + _bucket_phrase("Stand aside", record_rows["Stand aside"])
        + ". The sessions overlap, so one stretch is counted more than once."
    )
    return {
        "label": label,
        "net": net,
        "need": STANCE_NEED,
        "summary": summary,
        "rows": rows,
        "record": record,
    }


def make_drawing(bars: list[dict], geom: dict, start_index: int, extend: int = EXTEND_DRAW) -> dict:
    start_date = bars[start_index]["date"]
    ema21 = ema([b["close"] for b in bars], 21)
    return {
        "ema21": [{"time":b["date"], "value":round(v,2)} for b,v in zip(bars,ema21) if v is not None and b["date"] >= start_date],
        "sma50": _sma_points(bars, 50, start_date),
        "sma200": _sma_points(bars, 200, start_date),
        "regression": _reg_points(bars, geom.get("reg"), start_index, extend),
        "support": _line_points(bars, geom.get("support"), start_index, extend),
        "resistance": _line_points(bars, geom.get("resistance"), start_index, extend),
    }


def analyze(
    bars: list[dict],
    btc_pairs: list[tuple[str, float]],
    macro: dict[str, list[tuple[str, float]]] | None = None,
    mark: float | None = None,
    factor_name: str = "Bitcoin",
    score_factor: bool = True,
) -> dict:
    macro = macro or {}
    validate_bars(bars)
    if len(bars) < 80:
        raise ValueError("need at least 80 daily bars")
    dates = [b["date"] for b in bars]
    closes = [b["close"] for b in bars]
    last = closes[-1]
    mark = last if mark is None or mark <= 0 else mark

    btc_s = _Series(btc_pairs)
    btc = _align(btc_s, dates)
    qqq = _align(_Series(macro.get("qqq") or []), dates)
    vix = _align(_Series(macro.get("vix") or []), dates)
    dxy = _align(_Series(macro.get("dxy") or []), dates)
    yld = _align(_Series([(d, v) for d, v in (macro.get("us10y") or []) if v and v > 0]), dates)
    # Adapter contract: US10Y levels are percentage points (4.3, not .043).

    score_series = btc if score_factor else [None] * len(dates)
    scores = _scores(score_series, qqq, vix, dxy, yld, 0)
    current = scores[-1]
    score = None if current is None else current["score"]
    part_scores = {} if current is None else current["parts"]

    last_i = len(bars) - 1
    vix_gap = None
    if vix[-1] is not None:
        vix_med = _trail_median(vix, last_i, 252)
        if vix_med is not None:
            vix_gap = vix[-1] - vix_med
    signals = []
    if score_factor:
        signals.append(_signal_row("btc", f"{factor_name}, 21 sessions", _trail_ratio(btc, last_i, 21), "pct", part_scores.get("btc")))
    signals.extend([
        _signal_row("qqq", "QQQ, 21 sessions", _trail_ratio(qqq, last_i, 21), "pct", part_scores.get("qqq")),
        {
            "id": "vix",
            "label": "VIX versus its one-year median",
            "raw": vix_gap,
            "text": "—" if vix_gap is None else f"{vix_gap:+.1f} pts",
            "score": part_scores.get("vix"),
        },
        _signal_row("dxy", "Dollar index, 21 sessions", _trail_ratio(dxy, last_i, 21), "pct", part_scores.get("dxy")),
        _signal_row("us10y", "10-year yield, 21 sessions", _trail_diff(yld, last_i, 21), "bp", part_scores.get("us10y")),
    ])

    beta63 = _beta_fit(closes, btc, 63)
    beta252 = _beta_fit(closes, btc, 252)

    # Bitcoin drift per equity session, from the aligned series.
    btc_drift = None
    recent_idx = [i for i in range(max(0, len(btc) - 126), len(btc)) if btc[i]]
    if len(recent_idx) >= 40:
        fit = _ols([float(i) for i in recent_idx], [math.log(btc[i]) for i in recent_idx])
        if fit:
            # Residual scale from the same window, in log points per session.
            resid = [
                math.log(btc[i]) - (fit["alpha"] + fit["beta"] * i)
                for i in recent_idx
            ]
            changes = [math.log(btc[i]/btc[i-1]) for i in recent_idx if i > 0 and btc[i-1]]
            mu = _mean(changes) if changes else 0.0
            var = sum((r-mu)**2 for r in changes) / max(1,len(changes)-1)
            btc_drift = {"slope": fit["beta"], "sigma": math.sqrt(var), "r2": fit["corr"] ** 2}

    ph, pl = _pivots(bars)
    start = max(0, len(bars) - STRUCTURE_LOOKBACK)
    support = _best_line(bars, pl, "support", start)
    resistance = _best_line(bars, ph, "resistance", start)
    reg_draw = None
    if len(closes) >= REG_SHORT:
        long_fit = _linreg([math.log(c) for c in closes[-REG_SHORT:]])
        if long_fit:
            reg_draw = {
                "start": len(bars) - REG_SHORT,
                "slope": long_fit[0],
                "intercept": long_fit[1],
                "r2": long_fit[2],
            }

    highs_252 = bars[-252:] if len(bars) >= 252 else bars
    hi_bar = max(highs_252, key=lambda b: b["high"])
    lo_bar = min(highs_252, key=lambda b: b["low"])
    vol20 = _vol(closes, 20)
    daily_sigma = None if vol20 is None else vol20 / math.sqrt(252)

    def horizon_pack(horizon: int, label: str) -> dict:
        notes = ["Uncalibrated legacy scenarios; use the swing forecast table for measured error."]
        weights = dict(WEIGHTS)
        short = _log_channel(closes[-REG_SHORT:], horizon) if len(closes) >= REG_SHORT else None
        long = _log_channel(closes[-REG_LONG:], horizon) if len(closes) >= REG_LONG else None
        trend = None
        if short and long:
            def mix(a, b):
                return 0.6 * short[a] + 0.4 * long[b]
            trend = {"base": mix("base", "base"), "bull": mix("bull", "bull"), "bear": mix("bear", "bear")}
            trend_detail = (
                f"60% of the last {REG_SHORT} sessions, 40% of the last {REG_LONG}. "
                f"R² {short['r2']:.2f} and {long['r2']:.2f}. "
                f"The shorter fit is {short['week_pct']*100:+.1f}% a week."
            )
            if short["r2"] < 0.15 and long["r2"] < 0.15:
                weights["Trend"] = 0.18
                weights["History"] = 0.42
                notes.append("The fitted trend is loose, so the blend leans on similar history.")
        elif short or long:
            src = short or long
            trend = {"base": src["base"], "bull": src["bull"], "bear": src["bear"]}
            trend_detail = f"One window only, R² {src['r2']:.2f}."
        else:
            trend_detail = ""

        structure = None
        structure_detail = ""
        if support and resistance:
            last_i = len(bars) - 1
            def proj(geom, steps):
                return geom["intercept"] + geom["slope"] * (last_i + steps)
            sup_v = proj(support, horizon)
            res_v = proj(resistance, horizon)
            if sup_v > 0 and res_v > 0 and sup_v < res_v:
                structure = {"base": (sup_v + res_v) / 2, "bull": res_v, "bear": sup_v}
                structure_detail = (
                    f"{support['touches']} support touches, {resistance['touches']} resistance touches. "
                    f"Latest pivots are {support['last_touch_ago']} and {resistance['last_touch_ago']} sessions back."
                )
            else:
                notes.append("Support and resistance cross inside this horizon, so the blend skips them.")
        else:
            notes.append("No clean pivot trendline on this window, so that weight moves to the other inputs.")

        bitcoin = None
        bitcoin_detail = ""
        if beta63 and btc_drift and btc[-1]:
            alpha = 0.5 * beta63["alpha"]
            b = beta63["beta"]
            drift = btc_drift["slope"]
            sigma = btc_drift["sigma"]
            def mstr_at(log_drift):
                btc_ret = math.exp(max(-1.5, min(1.5, log_drift))) - 1
                ret = alpha * horizon + b * btc_ret
                return last * (1 + ret)
            bitcoin = {
                "base": mstr_at(drift * horizon),
                "bull": mstr_at(drift * horizon + sigma * math.sqrt(horizon)),
                "bear": mstr_at(drift * horizon - sigma * math.sqrt(horizon)),
            }
            bitcoin_detail = (
                f"Beta {b:.2f} over {beta63['n']} sessions. "
                f"Daily alpha is shrunk halfway toward zero, to {alpha*100:.2f}% a session. "
                f"{factor_name}'s own {126}-session drift is {math.exp(drift*5)-1:+.1%} a week."
            )
        else:
            notes.append(f"{factor_name} beta is missing, so the blend does not use it.")

        cone = _forward_cone(closes, scores, horizon, score)
        history = None
        history_detail = ""
        if cone:
            history = {
                "base": last * (1 + cone["p50"]),
                "bull": last * (1 + cone["p90"]),
                "bear": last * (1 + cone["p10"]),
            }
            if cone["conditioned"]:
                history_detail = f"{cone['n']} stretches in the last three years with a similar macro score."
            elif score is None:
                history_detail = (
                    f"{cone['n']} stretches in the last three years, with no macro filter "
                    "because that history was incomplete."
                )
            else:
                history_detail = (
                    f"{cone['n']} stretches in the last three years. "
                    "Too few shared the macro score, so this is the unconditional path."
                )

        raw_parts = []
        if trend:
            raw_parts.append({"name": "Trend", "weight": weights["Trend"], **trend, "detail": trend_detail})
        if structure:
            raw_parts.append({"name": "Trendlines", "weight": weights["Trendlines"], **structure, "detail": structure_detail})
        elif trend or history or bitcoin:
            # Weight is dropped inside _blend by omission; leftover weights renormalize.
            pass
        if bitcoin:
            capped = {k: _cap_return(v, last, horizon) for k, v in bitcoin.items()}
            if any(abs(capped[k] - bitcoin[k]) > 0.5 for k in capped):
                limit = "60%" if horizon <= 21 else "100%"
                noun = "bitcoin" if factor_name == "Bitcoin" else factor_name
                notes.append(
                    f"The outer {noun} scenarios are limited to {limit} from the last close, "
                    "so a wide residual does not set the wing by itself."
                )
            raw_parts.append({"name": factor_name, "weight": weights["Bitcoin"], **capped, "detail": bitcoin_detail})
        if history:
            raw_parts.append({"name": "History", "weight": weights["History"], **history, "detail": history_detail})
        if not raw_parts:
            raise ValueError("no horizon inputs")

        bear, base, bull, usable = _blend(raw_parts)
        nudge = 0.0
        if score is not None and bull > bear:
            nudge = _clip(score) * 0.10 * ((bull - bear) / 2)
            base = min(bull, max(bear, base + nudge))
            if abs(nudge) >= 0.25:
                way = "up" if nudge > 0 else "down"
                notes.append(f"The macro score nudges the base {way} by ${abs(nudge):.2f}.")

        bear, base, bull = _ordered(bear, base, bull)
        likely = _likely_path(
            closes, scores, horizon, score, last, bars[-1]["date"], support, resistance,
        )

        sig = None if daily_sigma is None else daily_sigma * math.sqrt(horizon)
        if sig:
            half = (bull - bear) / 2 / last
            if half < 0.4 * sig:
                notes.append("This band is tighter than recent volatility. Read it as a center of gravity, not a corridor.")
            elif half > 2.5 * sig:
                notes.append("This band is wider than a typical one-sigma move because the inputs disagree.")

        return {
            "sessions": horizon,
            "label": label,
            "base": round(base, 2),
            "bull": round(bull, 2),
            "bear": round(bear, 2),
            "nudge": round(nudge, 2),
            "parts": [
                {
                    "name": p["name"],
                    "weight": round(p["weight"], 4),
                    "base": round(p["base"], 2),
                    "bull": round(p["bull"], 2),
                    "bear": round(p["bear"], 2),
                    "detail": p["detail"],
                }
                for p in usable
            ],
            "notes": notes,
            "likely": likely,
        }

    m1 = horizon_pack(21, "One month")
    q1 = horizon_pack(63, "One quarter")

    if score is None:
        regime_label = "Incomplete"
    elif score > 0.35:
        regime_label = "Risk-on"
    elif score < -0.35:
        regime_label = "Risk-off"
    else:
        regime_label = "Mixed"

    vol_ratio = None
    if len(bars) >= 60:
        a20 = _mean([b["volume"] for b in bars[-20:]])
        a60 = _mean([b["volume"] for b in bars[-60:]])
        if a60:
            vol_ratio = a20 / a60

    return {
        "mark_used_for_story": mark,
        "last_close": last,
        "targets": {"m1": m1, "q1": q1},
        "regime": {
            "score": None if score is None else round(score, 3),
            "label": regime_label,
            "sentence": _regime_sentence(
                score, signals, beta63, "bitcoin" if factor_name == "Bitcoin" else "the Nasdaq 100",
            ),
            "signals": signals,
        },
        "beta": {
            "s63": None if not beta63 else {k: round(beta63[k], 4) if isinstance(beta63[k], float) else beta63[k] for k in ("alpha", "beta", "corr", "n")},
            "s252": None if not beta252 else {k: round(beta252[k], 4) if isinstance(beta252[k], float) else beta252[k] for k in ("alpha", "beta", "corr", "n")},
        },
        "levels": {
            "sma50": None if (v := _sma_last(closes, 50)) is None else round(v, 2),
            "sma200": None if (v := _sma_last(closes, 200)) is None else round(v, 2),
            "high252": round(hi_bar["high"], 2),
            "high252_date": hi_bar["date"],
            "low252": round(lo_bar["low"], 2),
            "low252_date": lo_bar["date"],
            "swing_high": None if not ph else round(bars[ph[-1]]["high"], 2),
            "swing_low": None if not pl else round(bars[pl[-1]]["low"], 2),
            "rsi14": None if (r := _rsi(closes)) is None else round(r, 1),
            "vol20": vol20,
            "vol60": _vol(closes, 60),
            "one_sigma_21": None if daily_sigma is None else daily_sigma * math.sqrt(21),
            "one_sigma_63": None if daily_sigma is None else daily_sigma * math.sqrt(63),
            "dd252": _max_dd(closes[-252:]),
            "dd756": _max_dd(closes[-756:]) if len(closes) >= 40 else None,
            "volume_ratio": vol_ratio,
            "prior_high": bars[-1]["high"],
            "prior_low": bars[-1]["low"],
        },
        "returns": {str(n): _return(closes, n) for n in (5, 21, 63, 126, 252, 756, 1260)},
        "paths": {"h21": _paths(closes, btc, 21), "h63": _paths(closes, btc, 63)},
        "geom": {
            "support": None if not support else {k: support[k] for k in ("slope", "intercept", "i1", "i2", "touches", "last_touch_ago")},
            "resistance": None if not resistance else {k: resistance[k] for k in ("slope", "intercept", "i1", "i2", "touches", "last_touch_ago")},
            "reg": reg_draw,
        },
        "trend": {
            "support_ago": None if not support else support["last_touch_ago"],
            "resistance_ago": None if not resistance else resistance["last_touch_ago"],
            "support_touches": None if not support else support["touches"],
            "resistance_touches": None if not resistance else resistance["touches"],
            "reg_r2": None if not reg_draw else round(reg_draw["r2"], 3),
            "window": REG_SHORT,
            "week_pct": None if not reg_draw else math.exp(reg_draw["slope"] * 5) - 1,
        },
        "stance": build_stance(closes, scores),
    }


def write_story(mark: float, parity: float | None, mnav: float | None, target: dict, regime: dict, street: dict | None) -> list[str]:
    lines = []
    if parity and parity > 0 and mnav is not None:
        gap = mark / parity - 1
        if abs(gap) < 0.005:
            lines.append(
                f"The stock is within 0.5% of gross bitcoin parity at ${parity:,.2f}, "
                f"so equity is {mnav:.2f}× the bitcoin held per basic share."
            )
        else:
            side = "under" if gap < 0 else "over"
            lines.append(
                f"The stock is {abs(gap)*100:.1f}% {side} gross bitcoin parity of ${parity:,.2f}, "
                f"so equity is {mnav:.2f}× the bitcoin held per basic share."
            )
    upside = target["base"] / mark - 1
    where = "above" if upside >= 0 else "below"
    lines.append(
        f"The {target['label'].lower()} base is ${target['base']:,.2f}, "
        f"{abs(upside)*100:.1f}% {where} the live mark, "
        f"with a band from ${target['bear']:,.2f} to ${target['bull']:,.2f}."
    )
    lines.append(regime["sentence"])
    if street and street.get("mean") and street.get("low") is not None and street.get("high") is not None:
        lines.append(
            f"Nasdaq's analyst mean is ${street['mean']:,.2f}, "
            f"with printed targets from ${street['low']:,.2f} to ${street['high']:,.2f} "
            f"and {street.get('buy')} buy, {street.get('hold')} hold, {street.get('sell')} sell."
        )
    likely = target.get("likely") or None
    if likely and likely.get("near") is not None and likely.get("price"):
        lines.append(
            f"The median path finishes at ${likely['price']:,.2f} ({likely['return']*100:+.1f}%). "
            f"{likely['near']*100:.0f}% of {likely['n']} similar stretches ended within 10% of that."
        )
    return lines

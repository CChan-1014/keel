"""Live weekly and monthly swing stance from the factors that passed validation/PREREGISTERED_SWING.md.

The score is an equal-weight vote (weekly: reversal + turn of month + volatility regime; monthly: reversal +
volatility regime). Its meaning comes from the measured table in validation/swing_model.json: how often periods
with that score went up, and their return above the stock's normal, pooled over every stock tested. Grades
compare the up-rate with the normal up-rate for that horizon, so a bearish reading is graded as clearly as a
bullish one. Thresholds were fixed before the UI was built.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from . import swing_factors as SF

MODEL = Path(__file__).resolve().parents[1] / "validation" / "swing_model.json"
STRONG, MILD = 0.05, 0.02           # up-rate lift vs normal: >= 5 pts strong, >= 2 pts mild
GRADES = ("strong_bull", "bull", "neutral", "bear", "strong_bear")
WORD = {"strong_bull": "Strong bullish", "bull": "Bullish", "neutral": "Neutral", "bear": "Bearish", "strong_bear": "Strong bearish"}
NOTE = {
    "tsmom": "12-month trend: pointed the wrong way for single stocks in 2017–2026 (right in 1–3 of 10 years).",
    "trend200": "200-day trend: wrong way in every year tested; stocks under their 200-day did better, not worse.",
    "market": "Market trend: no reliable link at these horizons.",
    "halloween": "Nov–Apr season: no reliable link (right in 3–5 of 10 years).",
    "samemonth": "Same month in past years: no reliable link with only ~10 years per stock.",
}


@lru_cache(maxsize=1)
def load_model():
    try:
        return json.loads(MODEL.read_text())
    except (OSError, ValueError):
        return None


def grade(lift):
    if lift >= STRONG:
        return "strong_bull"
    if lift >= MILD:
        return "bull"
    if lift <= -STRONG:
        return "strong_bear"
    if lift <= -MILD:
        return "bear"
    return "neutral"


def _read(model, horizon, s):
    lv = model["levels"][horizon].get(str(s))
    if not lv:
        return None
    base = model["base_up"][horizon]
    lift = lv["up"] - base
    return {"score": s, "up": lv["up"], "base_up": base, "lift": lift, "excess": lv["excess"], "n": lv["n"], "grade": grade(lift)}


def build(bars, bench_pairs, model=None):
    model = model or load_model()
    if not model or len(bars) < 300:
        return None
    fr = SF.Frame(bars, bench_pairs)
    i = fr.n - 1
    out = {"as_of": fr.dates[i], "version": model["version"], "tested": model["tested"], "horizons": {}, "calls": {}}
    for name, h in SF.HORIZONS.items():
        weights = model["weights"][name]
        votes = fr.votes(i, h)
        if votes is None:
            continue
        s = SF.score(votes, weights)
        read = _read(model, name, s)
        rows = []
        for f in SF.FACTORS:
            if name == "monthly" and f == "tom":
                continue
            t = model["factors"][name].get(f, {})
            rows.append({"id": f, "label": SF.LABEL[f], "vote": votes[f], "in_blend": f in weights,
                         "years_positive": t.get("years_positive"), "years": t.get("years"), "spread": t.get("spread"),
                         "note": None if f in weights else NOTE.get(f, "Did not hold up in testing.")})
        out["horizons"][name] = {"sessions": h, **(read or {}), "votes": rows,
                                 "levels": [{"score": int(k), **v, "lift": v["up"] - model["base_up"][name], "grade": grade(v["up"] - model["base_up"][name])}
                                            for k, v in sorted(model["levels"][name].items(), key=lambda kv: int(kv[0]))]}
        # Chart calls: at each week's (or month's) last session, a marker when the grade changes to non-neutral.
        calls, prev = [], None
        for k in range(300, fr.n):
            last_of_period = k == fr.n - 1 or (fr.dates[k + 1][:7] != fr.dates[k][:7] if name == "monthly"
                                               else _week(fr.dates[k + 1]) != _week(fr.dates[k]))
            if not last_of_period:
                continue
            v = fr.votes(k, h)
            if v is None:
                continue
            r = _read(model, name, SF.score(v, weights))
            g = r["grade"] if r else "neutral"
            if g != prev and g != "neutral":
                calls.append({"time": fr.dates[k], "side": "buy" if g in ("bull", "strong_bull") else "sell", "grade": g,
                              "up": round(r["up"], 3)})
            prev = g
        out["calls"][name] = calls
    return out


def _week(iso):
    from datetime import date
    y, w, _ = date.fromisoformat(iso).isocalendar()
    return (y, w)

"""Signal confidence: how likely a signal day is to work, from facts known at that day's close.

A "call day" is a session on which at least one of the 20 signals fires on one side. Its outcome is a triple
barrier (Lopez de Prado): enter at the next open; a BUY wins if price reaches +2 ATR before -2 ATR within 20
sessions (a SELL mirrors it); if neither is touched, the sign of the move at the 20th close decides. Barriers
are symmetric on purpose: a random entry wins about half the time, so any lift above 50% is skill, not an
exit plan that trades many small wins for a few large losses.

``features`` turns a call day into numbers; a logistic model (fitted in ``confidence_study.py``, stored in
validation/confidence_model.json) turns them into a probability. Scoring here is pure Python so the live app
needs no extra dependency.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from . import signals as S
from .volmodel import VolModel

UP, DOWN, HORIZON = 2.0, 2.0, 20
FAMILIES = ("Trend", "Momentum", "Mean reversion", "Volatility", "Price action")
NAMES = ("same", "opp", "fams", "trend200", "slope50", "market", "volreg", "adx", "rsi", "mom20", "mom60",
         "ext", "relvol", "hi52") + tuple(f"fam_{f}" for f in FAMILIES)
MODEL_PATH = Path(__file__).resolve().parents[1] / "validation" / "confidence_model.json"
MODEL_VERSION = "confidence-1.0"


def _sign(v):
    return 1.0 if v > 0 else -1.0 if v < 0 else 0.0


class Book:
    """Everything needed to describe any bar of one stock: signals, fresh counts, volatility, market."""

    def __init__(self, bars, bench_pairs):
        self.x, self.trig = S.compute(bars, bench_pairs)
        x = self.x
        self.fa = S.fresh_arrays(self.trig, x.n)
        self.vm = VolModel(x.c, phi=0.92, lr_window=756, lam=0.97)
        bm = dict(bench_pairs)
        self.qqq = [bm.get(d) for d in x.dates]
        self.qqq50 = [None] * x.n
        run = []
        for i, v in enumerate(self.qqq):
            run.append(v)
            w = [z for z in run[-50:] if z is not None]
            self.qqq50[i] = sum(w) / len(w) if len(w) >= 45 else None
        c = x.c
        self.r = [0.0] + [math.log(c[k] / c[k - 1]) for k in range(1, x.n)]
        self.fired = {"buy": [[] for _ in range(x.n)], "sell": [[] for _ in range(x.n)]}
        for d, _ in S.SIGNALS:
            for side in ("buy", "sell"):
                for i, t in enumerate(self.trig[d.id][side]):
                    if t:
                        self.fired[side][i].append(d.id)

    def call_days(self, side):
        return [i for i in range(S.WARMUP, self.x.n) if self.fired[side][i]]

    def features(self, i, side):
        x, s = self.x, (1.0 if side == "buy" else -1.0)
        c, atr = x.c[i], x.atr[i]
        if not atr or x.sma200[i] is None or i < 63:
            return None
        same = self.fa["buys" if side == "buy" else "sells"][i]
        opp = self.fa["sells" if side == "buy" else "buys"][i]
        fams = self.fa["fam_buys" if side == "buy" else "fam_sells"][i]
        sd = math.sqrt(sum(v * v for v in self.r[i - 59:i + 1]) / 60) or 1e-9
        ratio = self.vm.regime(i) or 1.0
        mkt = 0.0 if self.qqq[i] is None or self.qqq50[i] is None else _sign(self.qqq[i] - self.qqq50[i])
        hi = max(x.h[max(0, i - 251):i + 1])
        today = {S.DEFS[k].family for k in self.fired[side][i]}
        row = [
            math.log1p(same), math.log1p(opp), float(fams),
            s * _sign(c - x.sma200[i]),
            s * _sign(x.ema50[i] - x.ema50[i - 10]),
            s * mkt,
            math.log(ratio),
            (x.adx[i] or 0.0) / 25.0,
            s * ((x.rsi14[i] if x.rsi14[i] is not None else 50.0) - 50.0) / 50.0,
            s * math.log(c / x.c[i - 20]) / (sd * math.sqrt(20)),
            s * math.log(c / x.c[i - 60]) / (sd * math.sqrt(60)),
            s * (c - x.ema21[i]) / atr,
            math.log(x.relvol[i]) if x.relvol[i] else 0.0,
            s * (c / hi - 1.0) * 10.0,
        ] + [1.0 if f in today else 0.0 for f in FAMILIES]
        return row

    def outcome(self, i, side):
        """(win, r_multiple) of the triple barrier from the next open, or None if not yet known."""
        x = self.x
        if i + HORIZON >= x.n or not x.atr[i]:
            return None
        entry, a = x.o[i + 1], x.atr[i]
        up, dn = (entry + UP * a, entry - DOWN * a) if side == "buy" else (entry - UP * a, entry + DOWN * a)
        for k in range(i + 1, i + HORIZON + 1):
            hi, lo = x.h[k], x.l[k]
            if side == "buy":
                hit_loss, hit_win = lo <= dn, hi >= up
            else:
                hit_loss, hit_win = hi >= dn, lo <= up
            if hit_loss:                       # both on one bar: assume the stop came first
                return 0, -DOWN
            if hit_win:
                return 1, UP
        move = (x.c[i + HORIZON] - entry) / a * (1 if side == "buy" else -1)
        return (1 if move > 0 else 0), move


# ------------------------------------------------------------------ scoring (pure Python)

@lru_cache(maxsize=1)
def load_model():
    try:
        return json.loads(MODEL_PATH.read_text())
    except (OSError, ValueError):
        return None


GRADES = ((0.58, "high"), (0.55, "good"), (0.52, "fair"), (0.0, "low"))   # fixed before the UI was built


def grade(p):
    for floor, name in GRADES:
        if p >= floor:
            return name
    return "low"


def odds(vm, i, side, model=None):
    """Measured odds for a ``side`` signal at bar ``i``: the win rate of that side's call days in the same
    volatility band, pooled over every stock tested. The band is the only input that passed a pre-registered test."""
    model = model or load_model()
    ratio = vm.regime(i) if vm is not None else None
    if not model or ratio is None:
        return None
    for b in model["sides"][side]["bands"]:
        if b["from"] <= ratio < b["to"] and b["win"] is not None:
            return {"p": round(b["win"], 4), "r": round(b["r"], 3), "band": b["band"], "ratio": round(ratio, 3),
                    "grade": grade(b["win"]), "n": b["calls"]}
    return None


def live_vm(closes):
    return VolModel(closes, phi=0.92, lr_window=756, lam=0.97)

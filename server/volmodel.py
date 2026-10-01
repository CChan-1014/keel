"""Volatility-forecast ranges: the part of price behaviour that is measurably predictable.

Direction has shown no confirmed edge on this project; the size of moves has. Volatility clusters (a wild week tends to
be followed by another) and mean-reverts towards the stock's own long-run level. This module turns that into an 80%
range for h sessions ahead:

  variance tomorrow  = EWMA of squared daily log returns (RiskMetrics, lambda 0.94)
  long-run variance  = mean squared daily log return over the last 756 sessions (3 years)
  variance k days on = long-run + (tomorrow - long-run) * PHI**(k-1)     (GARCH-style decay, PHI 0.985)
  h-session variance = sum of the above over k = 1..h
  range              = close * exp(q10 * sigma_h) .. close * exp(q90 * sigma_h)

q10 and q90 are the 10th and 90th percentiles of this stock's own past standardized h-session returns (realized log
return divided by the sigma_h that was forecast at the time), over the last 1260 origins whose outcome was already known.
That keeps fat tails and any persistent drift without assuming a normal distribution. With fewer than 60 past outcomes
the normal values (+/-1.2816) are used.

All parameters are textbook defaults fixed before testing; nothing here was tuned on the evaluation
(server/range_study.py, validation/range_evidence.json).
"""
from __future__ import annotations

import math

LAMBDA = 0.94
PHI = 0.985
LR_WINDOW = 756
Z_WINDOW = 1260
MIN_Z = 60
NORMAL_Q = 1.2815515655446004
MODEL_VERSION = "range-1.0"


def log_returns(closes):
    """r[k] = log(c[k] / c[k-1]); r[0] = 0."""
    return [0.0] + [math.log(closes[k] / closes[k - 1]) for k in range(1, len(closes))]


class VolModel:
    """Causal variance forecasts for every bar of one series. Index i uses closes[0..i] only."""

    def __init__(self, closes, phi=PHI, lr_window=LR_WINDOW, lam=LAMBDA):
        self.closes, self.phi, self.lr_window = closes, phi, lr_window
        r = log_returns(closes)
        n = len(r)
        sq = [x * x for x in r]
        self.prefix = [0.0]
        for x in sq:
            self.prefix.append(self.prefix[-1] + x)
        seed = sum(sq[1:21]) / max(1, min(20, n - 1))
        ew = [seed] * n
        for k in range(1, n):
            ew[k] = lam * ew[k - 1] + (1 - lam) * sq[k]
        self.ew = ew
        self._z = {}

    def long_run(self, i):
        lo = max(1, i - self.lr_window + 1)
        return (self.prefix[i + 1] - self.prefix[lo]) / (i + 1 - lo)

    def sigma(self, i, h):
        """Forecast standard deviation of log(close[i+h] / close[i]) made at the close of bar i."""
        lr, now = self.long_run(i), self.ew[i]
        decay = (1 - self.phi ** h) / (1 - self.phi)
        return math.sqrt(max(1e-12, h * lr + (now - lr) * decay))

    def zscores(self, h):
        """z[j] = realized h-session log return from j over the sigma forecast at j (None until known)."""
        if h not in self._z:
            c, n = self.closes, len(self.closes)
            z = [None] * n
            for j in range(min(LR_WINDOW, n), n - h):
                z[j] = math.log(c[j + h] / c[j]) / self.sigma(j, h)
            self._z[h] = z
        return self._z[h]

    def quantiles(self, i, h, lo=0.10, hi=0.90):
        """Empirical quantiles of past standardized returns whose outcome was known at i."""
        z = self.zscores(h)
        past = sorted(v for v in z[max(0, i - h - Z_WINDOW + 1):max(0, i - h + 1)] if v is not None)
        if len(past) < MIN_Z:
            return -NORMAL_Q, NORMAL_Q, len(past)
        return _q(past, lo), _q(past, hi), len(past)

    def band(self, i, h, lo=0.10, hi=0.90, empirical=True):
        s = self.sigma(i, h)
        ql, qh, n = self.quantiles(i, h, lo, hi) if empirical else (-NORMAL_Q, NORMAL_Q, 0)
        c = self.closes[i]
        return {"low": c * math.exp(ql * s), "high": c * math.exp(qh * s), "sigma": s, "q_low": ql, "q_high": qh, "z_n": n}

    def regime(self, i):
        """Today's forecast daily vol relative to the stock's own 3-year norm (1.0 = ordinary)."""
        lr = self.long_run(i)
        return math.sqrt(self.ew[i] / lr) if lr > 0 else None


def _q(sorted_vals, p):
    if not sorted_vals:
        return None
    pos = p * (len(sorted_vals) - 1)
    a = int(pos)
    b = min(a + 1, len(sorted_vals) - 1)
    return sorted_vals[a] + (sorted_vals[b] - sorted_vals[a]) * (pos - a)


def interval_score(low, high, y, alpha=0.2):
    """Gneiting-Raftery interval score in log units: width plus 2/alpha times any miss. Lower is better."""
    L, U, Y = math.log(low), math.log(high), math.log(y)
    return (U - L) + (2 / alpha) * max(0.0, L - Y) + (2 / alpha) * max(0.0, Y - U)


def regime_label(ratio):
    if ratio is None:
        return None
    return "calm" if ratio < 0.8 else "stormy" if ratio > 1.25 else "normal"


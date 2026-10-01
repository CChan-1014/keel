"""Weekly and monthly swing factors: trend, seasonality, reversal and volatility, each from published research.

Every factor is a +1 / 0 / -1 vote known at the close of bar i, sign-aligned so +1 means "expect above-normal
returns over the next h sessions". The list and the sign of each vote were fixed from the literature before
any KEEL data was examined; ``swing_study.py`` then measures which votes held up.

  tsmom      12-1 month time-series momentum (Moskowitz, Ooi & Pedersen 2012): sign of the return from
             252 to 21 sessions ago.
  trend200   close above its 200-day average (Faber 2007; Brock, Lakonishok & LeBaron 1992).
  market     QQQ above its 200-day average: the market's own trend.
  reversal   short-term reversal (Jegadeesh 1990; Lehmann 1990): minus the sign of the last h sessions' return.
  halloween  November-April vs May-October (Bouman & Jacobsen 2002).
  tom        turn of the month (Ariel 1987; McConnell & Xu 2008): the next h sessions contain the last trading
             day of a month and the first three of the next. Weekly horizon only; every month contains one.
  samemonth  same-calendar-month seasonality (Heston & Sadka 2008): this stock's average return in the coming
             calendar month in earlier years, against its average month. Needs 4 earlier years.
  volregime  volatility regime (KEEL's own pre-registered result, validation/PREREGISTERED_CONFIDENCE.md):
             +1 when forecast volatility is at least 1.25x the stock's norm, -1 below 0.8x.
"""
from __future__ import annotations

import math

from .volmodel import VolModel

FACTORS = ("tsmom", "trend200", "market", "reversal", "halloween", "tom", "samemonth", "volregime")
HORIZONS = {"weekly": 5, "monthly": 21}
LABEL = {
    "tsmom": "12-month trend", "trend200": "200-day trend", "market": "Market trend", "reversal": "Short-term reversal",
    "halloween": "Nov–Apr season", "tom": "Turn of the month", "samemonth": "Same month in past years",
    "volregime": "Volatility regime",
}


def _sma(vals, n):
    out, s = [None] * len(vals), 0.0
    q = []
    for i, v in enumerate(vals):
        if v is None:
            q, s = [], 0.0
            continue
        q.append(v)
        s += v
        if len(q) > n:
            s -= q.pop(0)
        if len(q) == n:
            out[i] = s / n
    return out


class Frame:
    """Per-bar factor votes for one stock. Index i uses data up to and including bar i only."""

    def __init__(self, bars, bench_pairs):
        self.bars = bars
        self.n = len(bars)
        self.dates = [b["date"] for b in bars]
        self.c = [b["close"] for b in bars]
        self.o = [b["open"] for b in bars]
        self.sma200 = _sma(self.c, 200)
        bm = dict(bench_pairs)
        self.q = [bm.get(d) for d in self.dates]
        self.q200 = _sma(self.q, 200)
        self.vm = VolModel(self.c, phi=0.92, lr_window=756, lam=0.97)
        # month-end flags: bar k is the last trading day of its month
        self.month_end = [k + 1 < self.n and self.dates[k + 1][5:7] != self.dates[k][5:7] for k in range(self.n)]
        self._monthly = self._month_returns()

    def _month_returns(self):
        """{(year, month): return} for completed calendar months, close to close."""
        out, start = {}, None
        for k in range(self.n):
            if k == 0 or self.dates[k][5:7] != self.dates[k - 1][5:7]:
                if start is not None and k - 1 >= 0:
                    prev_close = self.c[start - 1] if start > 0 else self.o[start]
                    out[(int(self.dates[k - 1][:4]), int(self.dates[k - 1][5:7]), k - 1)] = self.c[k - 1] / prev_close - 1
                start = k
        return out

    def votes(self, i, h):
        if i < 260:
            return None
        c, d = self.c, self.dates[i]
        v = {}
        v["tsmom"] = _sign(c[i - 21] / c[i - 252] - 1)
        v["trend200"] = _sign(c[i] - self.sma200[i]) if self.sma200[i] else 0
        v["market"] = _sign(self.q[i] - self.q200[i]) if self.q[i] and self.q200[i] else 0
        v["reversal"] = -_sign(c[i] / c[i - h] - 1)
        month = int(d[5:7])
        nxt = month if h <= 5 else (month % 12) + 1 if int(d[8:10]) > 15 else month
        v["halloween"] = 1 if nxt in (11, 12, 1, 2, 3, 4) else -1
        if h <= 5:
            tom = 0
            for k in range(i + 1, min(self.n, i + h + 1)):
                if self.month_end[k] or (k >= 1 and _first3(self.dates, k)):
                    tom += 1
            v["tom"] = 1 if tom >= 2 else -1
        else:
            v["tom"] = 0
        v["samemonth"] = self._same_month(i, nxt)
        r = self.vm.regime(i)
        v["volregime"] = 0 if r is None else 1 if r >= 1.25 else -1 if r < 0.8 else 0
        return v

    def _same_month(self, i, month):
        """Heston-Sadka: average return of this calendar month in completed earlier years vs all completed months."""
        year = int(self.dates[i][:4])
        same, every = [], []
        for (y, m, end), ret in self._monthly.items():
            if end >= i:
                continue
            every.append(ret)
            if m == month and y < year:
                same.append(ret)
        if len(same) < 4 or len(every) < 36:
            return 0
        return _sign(sum(same) / len(same) - sum(every) / len(every))


def _sign(x):
    return 1 if x > 0 else -1 if x < 0 else 0


def _first3(dates, k):
    """Bar k is among the first three trading days of its month."""
    m = dates[k][5:7]
    j = k
    count = 0
    while j >= 0 and dates[j][5:7] == m:
        count += 1
        j -= 1
        if count > 3:
            return False
    return count <= 3


def score(votes, weights):
    return sum(weights.get(f, 0) * votes.get(f, 0) for f in weights)

"""When is a better day to add to a crypto DCA? A within-window cost study.

python -m server.crypto_study          # writes validation/crypto_evidence.json and crypto_model.json

Metric. A good DCA entry is a day after which the price rises more than after other days. For each rule:
forward return from a signal day's close to the close H days later (H = 30, 90) minus the mean forward return of
the non-signal days, in all regimes and in bull regimes (decided from past prices only). Block bootstrap by
calendar quarter. A simulated random walk scores ~0 for every rule (checked in ``null_check``).
Two earlier metrics were discarded before any test because they flatter "buy after a drop" rules mechanically:
signal-day price vs the window's average price (the window holds the earlier, higher prices), and forward return
vs the same quarter's average forward return (a mid-quarter dip lowers the earlier days' forward returns).

Rules (all known at the day's close; the buy is assumed at that close):
  funding_neg     daily funding (sum of 8h rates) below zero: shorts paying longs
  funding_low     funding in the bottom fifth of its trailing 90 days
  premium_neg     perp below the spot index (backwardation) at the daily close
  taker_sell      perp taker-buy share in the bottom fifth of its trailing 90 days (aggressive selling)
  dip7            7-day return below -1 standard deviation (of 7-day returns, trailing 365 days)
  crash_day       daily return below -2 sigma on at least 1.5x 20-day volume (a liquidation-cascade proxy)
  rsi_low         RSI(14) under 35
  below_sma20     close below its 20-day average
  momentum7       7-day return above zero (rival hypothesis: crypto short-term momentum, Liu & Tsyvinski 2021)
  Added in a second development round, after round 1 showed dip rules underperforming (disclosed):
  funding_high    funding in the top fifth of its trailing 90 days (overheated longs; expected negative)
  above_sma50     close above its 50-day average
  breakout20      close at a new 20-day high
  trend_combo     close above the 20-day AND the 50-day average AND 7-day return above zero

Development on BTC and ETH; the rules that hold are pre-registered (validation/PREREGISTERED_CRYPTO.md) and tested
once on SOL and 13 other coins. Results are reported for all regimes and for bull regimes (close above a 200-day
average that is itself higher than 30 days ago).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np

from . import crypto_data as CD

OUT = Path(__file__).resolve().parents[1] / "validation" / "crypto_evidence.json"
RULES = ("funding_neg", "funding_low", "premium_neg", "taker_sell", "dip7", "crash_day", "rsi_low", "below_sma20", "momentum7",
         "funding_high", "above_sma50", "breakout20", "trend_combo")
SEED = 3


def load(sym):
    return json.loads((CD.OUT / f"{sym}.json").read_text())


def _rsi(c, n=14):
    out = [None] * len(c)
    g = l = 0.0
    for i in range(1, len(c)):
        d = c[i] - c[i - 1]
        up, dn = max(d, 0), max(-d, 0)
        if i <= n:
            g += up / n
            l += dn / n
            if i == n:
                out[i] = 100 - 100 / (1 + g / l) if l else 100
        else:
            g = (g * (n - 1) + up) / n
            l = (l * (n - 1) + dn) / n
            out[i] = 100 - 100 / (1 + g / l) if l else 100
    return out


def _pct_rank(series, i, window):
    vals = [v for v in series[max(0, i - window):i] if v is not None]
    if len(vals) < window // 2 or series[i] is None:
        return None
    return sum(v < series[i] for v in vals) / len(vals)


def features(rows):
    """Per-day dict of rule flags (None when not computable) plus regime."""
    c = [r["close"] for r in rows]
    v = [r["volume"] for r in rows]
    n = len(rows)
    rsi = _rsi(c)
    ret = [None] + [c[i] / c[i - 1] - 1 for i in range(1, n)]
    r7 = [None] * n
    for i in range(7, n):
        r7[i] = c[i] / c[i - 7] - 1
    out = []
    for i in range(n):
        f = {}
        fund = rows[i]["funding"]
        f["funding_neg"] = None if fund is None else fund < 0
        pr = _pct_rank([r["funding"] for r in rows], i, 90)
        f["funding_low"] = None if pr is None else pr < 0.2
        f["funding_high"] = None if pr is None else pr >= 0.8
        f["premium_neg"] = None if rows[i]["premium"] is None else rows[i]["premium"] < 0
        tr = _pct_rank([r["taker_buy"] for r in rows], i, 90)
        f["taker_sell"] = None if tr is None else tr < 0.2
        if i >= 372:
            past7 = [x for x in r7[i - 365:i] if x is not None]
            sd7 = float(np.std(past7))
            f["dip7"] = r7[i] < -sd7
            f["momentum7"] = r7[i] > 0
        else:
            f["dip7"] = f["momentum7"] = None
        if i >= 40:
            sd1 = float(np.std([x for x in ret[i - 30:i] if x is not None]))
            vavg = sum(v[i - 20:i]) / 20
            f["crash_day"] = ret[i] < -2 * sd1 and v[i] >= 1.5 * vavg
            sma20 = sum(c[i - 19:i + 1]) / 20
            f["below_sma20"] = c[i] < sma20
            f["breakout20"] = c[i] >= max(c[i - 19:i + 1])
        else:
            f["crash_day"] = f["below_sma20"] = f["breakout20"] = None
        if i >= 60:
            sma50 = sum(c[i - 49:i + 1]) / 50
            f["above_sma50"] = c[i] > sma50
        else:
            f["above_sma50"] = None
        f["trend_combo"] = (None if f["above_sma50"] is None or f["below_sma20"] is None or r7[i] is None
                            else (not f["below_sma20"]) and f["above_sma50"] and r7[i] > 0)
        f["rsi_low"] = None if rsi[i] is None else rsi[i] < 35
        if i >= 230:
            sma = sum(c[i - 199:i + 1]) / 200
            sma30 = sum(c[i - 229:i - 29]) / 200
            f["bull"] = c[i] > sma and sma > sma30
        else:
            f["bull"] = None
        out.append(f)
    return out


def window_key(date, kind):
    y, m = int(date[:4]), int(date[5:7])
    return f"{y}-{m:02d}" if kind == "month" else f"{y}-Q{(m - 1) // 3 + 1}"


def advantages(rows, feats, h, bull_only=False):
    """{rule: [(quarter, edge)]}: each signal day's forward return minus the mean forward return of the NON-signal
    days in the same regime sample (all days, or bull days). No same-period averaging, so a random walk scores 0."""
    n = len(rows)
    fwd = [rows[i + h]["close"] / rows[i]["close"] - 1 if i + h < n else None for i in range(n)]
    days = [i for i in range(n) if fwd[i] is not None and (not bull_only or feats[i]["bull"] is True)]
    out = {k: [] for k in RULES}
    covered = {k: 0 for k in RULES}
    for k in RULES:
        valid = [i for i in days if feats[i][k] is not None]
        on = [i for i in valid if feats[i][k]]
        off = [fwd[i] for i in valid if not feats[i][k]]
        if not on or not off:
            continue
        base = sum(off) / len(off)
        out[k] = [(window_key(rows[i]["date"], "quarter"), fwd[i] - base) for i in on]
        covered[k] = len(on) / len(valid)
    return out, covered, 1


def boot(pairs, boot=2000, seed=SEED):
    """Window-block bootstrap of the mean advantage: (mean, lo, hi, share <= 0)."""
    if len(pairs) < 10:
        return None
    by = {}
    for w, a in pairs:
        by.setdefault(w, []).append(a)
    keys = list(by)
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(boot):
        pick = rng.integers(0, len(keys), len(keys))
        vals = [a for k in pick for a in by[keys[k]]]
        draws.append(np.mean(vals))
    d = np.array(draws)
    return {"mean": float(np.mean([a for _, a in pairs])), "lo": float(np.percentile(d, 2.5)), "hi": float(np.percentile(d, 97.5)),
            "p_le0": float((d <= 0).mean()), "days": len(pairs), "windows": len(keys)}


def table(symbols, h, bull_only):
    res = {}
    pooled = {k: [] for k in RULES}
    for s in symbols:
        rows = load(s)
        feats = features(rows)
        adv, cov, elig = advantages(rows, feats, h, bull_only)
        res[s] = {k: {**(boot(adv[k], boot=600) or {}), "share_of_days": cov[k]} for k in RULES}
        for k in RULES:
            pooled[k] += [(f"{s}:{w}", a) for w, a in adv[k]]
    res["_pooled"] = {k: boot(pooled[k]) for k in RULES}
    return res


def null_check(seed=1, years=8):
    """Random-walk prices with real-looking volatility: every rule should score ~0."""
    rng = np.random.default_rng(seed)
    n = 365 * years
    c = 100 * np.exp(np.cumsum(rng.normal(0.0, 0.04, n)))
    rows = [{"date": time.strftime("%Y-%m-%d", time.gmtime(1.5e9 + 86400 * k)), "open": float(c[k]), "high": float(c[k]) * 1.02,
             "low": float(c[k]) * 0.98, "close": float(c[k]), "volume": float(rng.lognormal(10, 0.5)),
             "taker_buy": float(rng.uniform(0.4, 0.6)), "funding": float(rng.normal(0.0001, 0.0003)), "premium": float(rng.normal(0, 0.001))}
            for k in range(n)]
    feats = features(rows)
    adv, _, _ = advantages(rows, feats, 30)
    return {k: float(np.mean([a for _, a in v])) if v else None for k, v in adv.items()}


def main():
    t0 = time.time()
    log = lambda s: print(f"[{time.time() - t0:5.0f}s] {s}", flush=True)
    result = {"generated": time.strftime("%Y-%m-%d"), "dev": {}}
    nulls = [null_check(seed) for seed in range(1, 65)]
    result["null_check"] = {k: float(np.mean([z[k] for z in nulls if z[k] is not None])) for k in RULES}
    log("null (random walk, 64 runs, h30): " + "  ".join(f"{k} {v * 100:+.2f}%" for k, v in result["null_check"].items()))
    for h in (30, 90):
        for bull in (False, True):
            key = f"h{h}{'_bull' if bull else ''}"
            t = table(CD.DEV, h, bull)
            result["dev"][key] = t
            log(f"DEV {key}")
            for k in RULES:
                p = t["_pooled"][k]
                per = "  ".join(f"{s} {t[s][k].get('mean', float('nan')) * 100:+.2f}%" for s in CD.DEV)
                if p:
                    log(f"   {k:12s} pooled {p['mean'] * 100:+.2f}% CI {p['lo'] * 100:+.2f}..{p['hi'] * 100:+.2f} days {p['days']:5d}  {per}  share of days {t['BTC'][k]['share_of_days']:.2f}")
    # ---- pre-registered test (validation/PREREGISTERED_CRYPTO.md)
    test = {}
    for bull in (False, True):
        t = table(CD.TEST, 30, bull)
        test["h30_bull" if bull else "h30"] = t
    p1 = test["h30"]["_pooled"]["above_sma50"]
    result["test"] = {"coins": CD.TEST, "tables": test,
                      "H1": {**p1, "passed": p1["p_le0"] < 0.05 and p1["mean"] > 0},
                      "H1_SOL": test["h30"]["SOL"]["above_sma50"],
                      "H2_bull": test["h30_bull"]["_pooled"]["above_sma50"],
                      "H3_below_sma20": test["h30"]["_pooled"]["below_sma20"],
                      "H4": {k: test["h30"]["_pooled"][k] for k in ("funding_neg", "funding_low", "crash_day")},
                      "strategy": {s: tilt_strategy(s) for s in CD.TEST}}
    h = result["test"]
    log(f"TEST H1 above_sma50 pooled {p1['mean'] * 100:+.2f}% CI {p1['lo'] * 100:+.2f}..{p1['hi'] * 100:+.2f} p={p1['p_le0']:.4f} -> {'PASS' if h['H1']['passed'] else 'FAIL'}")
    sol = h["H1_SOL"]
    log(f"     SOL alone {sol['mean'] * 100:+.2f}% CI {sol['lo'] * 100:+.2f}..{sol['hi'] * 100:+.2f} p={sol['p_le0']:.3f}")
    b = h["H2_bull"]
    log(f"     H2 bull {b['mean'] * 100:+.2f}% CI {b['lo'] * 100:+.2f}..{b['hi'] * 100:+.2f} p={b['p_le0']:.3f}")
    b = h["H3_below_sma20"]
    log(f"     H3 below_sma20 {b['mean'] * 100:+.2f}% CI {b['lo'] * 100:+.2f}..{b['hi'] * 100:+.2f}")
    for k, v in h["H4"].items():
        log(f"     H4 {k} {v['mean'] * 100:+.2f}% CI {v['lo'] * 100:+.2f}..{v['hi'] * 100:+.2f}")
    for k in RULES:
        v = test["h30"]["_pooled"][k]
        log(f"     all rules {k:12s} {v['mean'] * 100:+.2f}% CI {v['lo'] * 100:+.2f}..{v['hi'] * 100:+.2f}  SOL {test['h30']['SOL'][k].get('mean', float('nan')) * 100:+.2f}%")
    nulls = []
    for seed in range(12):
        rng = np.random.default_rng(100 + seed)
        n = 365 * 7
        cc = 100 * np.exp(np.cumsum(rng.normal(0, 0.045, n)))
        fake = [{"date": time.strftime("%Y-%m-%d", time.gmtime(1.5e9 + 86400 * k)), "open": float(cc[k]), "high": float(cc[k]),
                 "low": float(cc[k]), "close": float(cc[k]), "volume": 1.0, "taker_buy": 0.5, "funding": 0.0001, "premium": 0.0} for k in range(n)]
        nulls.append(tilt_strategy(None, rows=fake)["mean"])
    h["strategy_null_mean"] = float(np.mean(nulls))
    h["strategy_real_mean"] = float(np.mean([v["mean"] for v in h["strategy"].values()]))
    log(f"     tilt vs plain, mean: real {h['strategy_real_mean'] * 100:+.1f}% vs random-walk null {h['strategy_null_mean'] * 100:+.1f}%")
    h90 = table(CD.TEST, 90, False)["_pooled"]
    model = {"version": "crypto-dca-1.0", "generated": result["generated"], "test_coins": CD.TEST,
             "H1_passed": h["H1"]["passed"], "rules": {}, "strategy": {"real": h["strategy_real_mean"], "null": h["strategy_null_mean"]}}
    for k in RULES:
        a, b = test["h30"]["_pooled"][k], test["h30_bull"]["_pooled"].get(k)
        model["rules"][k] = {"h30": a["mean"], "h30_ci": [a["lo"], a["hi"]], "h90": h90[k]["mean"], "h90_ci": [h90[k]["lo"], h90[k]["hi"]],
                             "h30_bull": b["mean"] if b else None, "sol_h30": test["h30"]["SOL"][k].get("mean"),
                             "dev_h30": result["dev"]["h30"]["_pooled"][k]["mean"]}
    (OUT.parent / "crypto_model.json").write_text(json.dumps(model, indent=1))
    log("     tilted weekly DCA vs plain, median over rolling 1-year windows: " +
        "  ".join(f"{s} {v['median'] * 100:+.1f}% (better {v['share_better'] * 100:.0f}%)" for s, v in h["strategy"].items()))
    OUT.write_text(json.dumps(result, indent=1))


def tilt_strategy(sym, up=1.5, down=0.5, rows=None):
    """Weekly DCA over every rolling 365-day window: tilted (by close vs 50-day) vs plain, final value per dollar."""
    rows = rows or load(sym)
    feats = features(rows)
    c = [r["close"] for r in rows]
    weekly = list(range(60, len(rows), 7))
    diffs = []
    for start in range(0, len(weekly) - 53, 4):
        buys = weekly[start:start + 52]
        end = buys[-1] + 7
        if end >= len(rows):
            break
        w = [up if feats[i]["above_sma50"] else down for i in buys]
        scale = len(buys) / sum(w)                       # same total dollars as plain DCA
        plain = sum(c[end] / c[i] for i in buys) / len(buys)
        tilt = sum(scale * wi * c[end] / c[i] for wi, i in zip(w, buys)) / len(buys)
        diffs.append(tilt / plain - 1)
    if not diffs:
        return None
    return {"windows": len(diffs), "median": float(np.median(diffs)), "mean": float(np.mean(diffs)),
            "share_better": float(np.mean([d > 0 for d in diffs]))}


if __name__ == "__main__":
    main()

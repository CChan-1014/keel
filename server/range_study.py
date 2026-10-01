"""Which 1-2 month range is more accurate: the shipped error-band, or a volatility forecast?

python -m server.range_study          # writes validation/range_evidence.json (a few minutes)

Plan, written before any result was seen:
  Methods      current   the shipped band: 10th-90th percentile of the adaptive estimate's own past errors
               sigma63   close * exp(+/-1.2816 * 63-day sigma * sqrt(h)), the "typical 1-sigma move" line, widened to 80%
               vol_norm  server/volmodel.py variance forecast with normal quantiles
               vol       server/volmodel.py variance forecast with the stock's own past standardized-return quantiles
  Score        Gneiting-Raftery interval score for an 80% interval, in log units (width + 10x any miss); lower is better.
               It rewards ranges that are narrow when they can be and wide when they must be. Coverage is reported
               overall and by volatility regime (forecast daily vol / own 3-year norm: calm < 0.8, stormy > 1.25).
  Origins      every h-th session from bar 1260 on, so outcomes do not overlap within a stock; every method must
               have a band at the origin.
  Samples      development: MSTR, TSLA and the 38-stock exploratory universe; held out: the 36 confirmation stocks
               (their prices were used for the signal confirmation, never for any range or volatility rule).
  Decision     ship `vol` if, on the HELD-OUT stocks at h = 21, its mean interval score is lower than `current`
               with a t-statistic across stocks of at least 3, and its 80% band covers 77-83% overall.
               Other horizons and the dev sample are reported, not used to decide.
Round 1 failed its rule. Round 2 (range11) was chosen on all 76 used stocks and tested once on 48 fresh ones;
see validation/PREREGISTERED_RANGES.md.
"""
from __future__ import annotations

import json
import math
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .forecast import forecast_history
from .indicators import sanitize_bars
from .volmodel import NORMAL_Q, VolModel, interval_score, regime_label

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "validation" / "data"
OUT = ROOT / "validation" / "range_evidence.json"
HORIZONS = (5, 10, 21, 42)
METHODS = ("current", "sigma63", "vol_norm", "vol", "range11")
# Round 2 configuration, chosen on the 76 used stocks before the fresh set was downloaded (PREREGISTERED_RANGES.md).
ROUND2 = {"phi": 0.92, "lr_window": 756, "lam": 0.97}
START = 1260


def files(group):
    if group == "fresh":
        return {p.stem: p for p in sorted((DATA / "fresh").glob("*.json")) if not p.stem.startswith("_")}
    if group == "dev":
        rows = {"MSTR": DATA / "MSTR.json", "TSLA": DATA / "TSLA.json"}
        rows.update({p.stem: p for p in sorted((DATA / "universe").glob("*.json")) if not p.stem.startswith("_")})
        return rows
    return {p.stem: p for p in sorted((DATA / "confirm").glob("*.json")) if not p.stem.startswith("_")}


def _sigma63(closes, i):
    r = [math.log(closes[k] / closes[k - 1]) for k in range(i - 62, i + 1)]
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1))


def one_stock(args):
    sym, path = args
    bars = sanitize_bars(json.loads(Path(path).read_text()))[0]
    closes = [b["close"] for b in bars]
    vm = VolModel(closes)
    v2 = VolModel(closes, **ROUND2)
    rows = []
    for h in HORIZONS:
        _, _, _, current = forecast_history(bars, h)
        for i in range(START, len(bars) - h, h):
            if i not in current:
                continue
            y, c = closes[i + h], closes[i]
            s63 = _sigma63(closes, i) * math.sqrt(h)
            vb = vm.band(i, h)
            vs = vb["sigma"]
            r2 = v2.band(i, h, empirical=False)
            bands = {
                "current": current[i],
                "sigma63": (c * math.exp(-NORMAL_Q * s63), c * math.exp(NORMAL_Q * s63)),
                "vol_norm": (c * math.exp(-NORMAL_Q * vs), c * math.exp(NORMAL_Q * vs)),
                "vol": (vb["low"], vb["high"]),
                "range11": (r2["low"], r2["high"]),
            }
            rows.append({
                "h": h, "regime": regime_label(v2.regime(i)),
                **{f"is_{m}": interval_score(lo, hi, y) for m, (lo, hi) in bands.items()},
                **{f"in_{m}": lo <= y <= hi for m, (lo, hi) in bands.items()},
                **{f"w_{m}": math.log(hi / lo) for m, (lo, hi) in bands.items()},
            })
    return sym, rows


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def summarize(per_stock, h):
    out = {"stocks": 0, "origins": 0, "methods": {}, "by_regime": {}}
    stock_rows = {s: [r for r in rows if r["h"] == h] for s, rows in per_stock.items()}
    stock_rows = {s: rs for s, rs in stock_rows.items() if rs}
    out["stocks"] = len(stock_rows)
    pooled = [r for rs in stock_rows.values() for r in rs]
    out["origins"] = len(pooled)
    for m in METHODS:
        out["methods"][m] = {
            "interval_score": _mean([r[f"is_{m}"] for r in pooled]),
            "coverage": _mean([r[f"in_{m}"] for r in pooled]),
            "mean_width_pct": _mean([math.exp(r[f"w_{m}"] / 2) - 1 for r in pooled]),
        }
    for m in METHODS:
        if m == "current":
            continue
        diffs = [_mean([r[f"is_{m}"] - r["is_current"] for r in rs]) for rs in stock_rows.values()]
        mu = _mean(diffs)
        sd = math.sqrt(sum((d - mu) ** 2 for d in diffs) / (len(diffs) - 1)) if len(diffs) > 1 else None
        better = sum(d < 0 for d in diffs)
        out["methods"][m].update({
            "vs_current": mu, "vs_current_pct": mu / out["methods"]["current"]["interval_score"],
            "t_stat": (mu / (sd / math.sqrt(len(diffs)))) if sd else None,
            "stocks_better": better,
        })
    for reg in ("calm", "normal", "stormy"):
        rs = [r for r in pooled if r["regime"] == reg]
        out["by_regime"][reg] = {"origins": len(rs), **{m: {"coverage": _mean([r[f"in_{m}"] for r in rs]),
                                                            "interval_score": _mean([r[f"is_{m}"] for r in rs])}
                                                        for m in METHODS}}
    return out


def run_group(group):
    with ProcessPoolExecutor() as pool:
        per_stock = dict(pool.map(one_stock, files(group).items()))
    return {f"h{h}": summarize(per_stock, h) for h in HORIZONS}


def decide(sample, method, stormy_rule):
    m = sample["h21"]["methods"]
    v, cur = m[method], m["current"]
    stormy = sample["h21"]["by_regime"]["stormy"][method]["coverage"]
    passed = (v["t_stat"] is not None and v["t_stat"] <= -3 and v["interval_score"] < cur["interval_score"]
              and 0.77 <= v["coverage"] <= 0.83 and (not stormy_rule or 0.72 <= stormy <= 0.88))
    return {"ship": passed, "method": method,
            "rule": "h=21: interval score below current with t <= -3 across stocks, coverage 77-83%"
                    + (", stormy-regime coverage 72-88%" if stormy_rule else ""),
            "t_stat": v["t_stat"], "coverage": v["coverage"], "stormy_coverage": stormy,
            "improvement_pct": -v["vs_current_pct"], "stocks_better": v["stocks_better"], "stocks": sample["h21"]["stocks"]}


def main():
    t0 = time.time()
    dev = run_group("dev")
    held = run_group("held_out")
    fresh = run_group("fresh")
    result = {"generated": time.strftime("%Y-%m-%d"), "plan": __doc__.split("Plan, written")[1].split("No parameter")[0].strip(),
              "round2": ROUND2, "dev": dev, "held_out": held, "fresh": fresh,
              "round1_decision": decide(held, "vol", False), "decision": decide(fresh, "range11", True),
              "seconds": round(time.time() - t0)}
    OUT.write_text(json.dumps(result, indent=1))
    for name, part in (("DEV", dev), ("HELD-OUT", held), ("FRESH", fresh)):
        print(f"\n{name}")
        for hk, s in part.items():
            print(f"  {hk}: {s['stocks']} stocks, {s['origins']} origins")
            for meth, v in s["methods"].items():
                extra = "" if meth == "current" else f"  vs current {v['vs_current_pct']:+.1%} t={v['t_stat']:.1f} better on {v['stocks_better']}/{s['stocks']}"
                print(f"    {meth:9s} IS {v['interval_score']:.4f} cover {v['coverage']:.1%} width ±{v['mean_width_pct']:.1%}{extra}")
            print("    coverage by regime: " + "; ".join(
                f"{reg} n={r['origins']}: " + " ".join(f"{m} {r[m]['coverage']:.0%}" for m in METHODS if r[m]['coverage'] is not None)
                for reg, r in s["by_regime"].items()))
    print("\nROUND 1", result["round1_decision"])
    print("ROUND 2", result["decision"], f"({result['seconds']}s)")


if __name__ == "__main__":
    main()

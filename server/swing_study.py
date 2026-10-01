"""Which weekly and monthly swing factors hold up, and does an equal-weight blend of them predict anything?

python -m server.swing_study          # writes validation/swing_evidence.json and swing_model.json

Plan:
  Outcome   return from the next open to the close h sessions later (h = 5 weekly, 21 monthly), minus this
            stock's own causal average for that horizon (so a stock that simply rose is not credited).
  Origins   weekly: every 5th session; monthly: every 21st session; from bar 260.
  Step 1    (development, 124 previously used stocks) each factor's spread: mean excess return when it votes +1
            minus when it votes -1, per calendar year and pooled, with a month-block bootstrap.
  Step 2    a factor enters the blend only if its pooled spread has the literature's sign AND that sign held in at
            least 6 of the years. Weights are equal (+1 each); nothing is fitted.
  Step 3    pre-registered (validation/PREREGISTERED_SWING.md) test on stocks never downloaded before: top third of
            blend score minus bottom third, mean excess return, month-block bootstrap.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import swing_factors as SF
from .indicators import sanitize_bars

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "validation" / "data"
OUT = ROOT / "validation" / "swing_evidence.json"
MODEL = ROOT / "validation" / "swing_model.json"
MIN_BASE = 100
SEED = 5


def files(group):
    if group == "dev":
        rows = {"MSTR": DATA / "MSTR.json", "TSLA": DATA / "TSLA.json"}
        for sub in ("universe", "confirm", "fresh"):
            rows.update({p.stem: p for p in sorted((DATA / sub).glob("*.json")) if not p.stem.startswith("_")})
        return rows
    return {p.stem: p for p in sorted((DATA / group).glob("*.json")) if not p.stem.startswith("_")}


def _bench():
    return [(b["date"], b["close"]) for b in json.loads((DATA / "QQQ.json").read_text())]


def one_stock(args):
    sym, path = args
    bars = sanitize_bars(json.loads(Path(path).read_text()))[0]
    fr = SF.Frame(bars, _bench())
    out = {}
    for name, h in SF.HORIZONS.items():
        fwd = [fr.c[j + h] / fr.o[j + 1] - 1 if j + h < fr.n else None for j in range(fr.n)]
        rows, total, count = [], 0.0, 0
        done = 0
        for i in range(fr.n):
            # causal baseline: outcomes completed by bar i
            while done <= i - h:
                if fwd[done] is not None:
                    total += fwd[done]
                    count += 1
                done += 1
            if i < 260 or fwd[i] is None or count < MIN_BASE or (i - 260) % h:
                continue
            v = fr.votes(i, h)
            if v is None:
                continue
            rows.append({"date": fr.dates[i], "fwd": fwd[i], "ex": fwd[i] - total / count, "v": v})
        out[name] = rows
    return sym, out


def build(group):
    with ProcessPoolExecutor() as pool:
        return dict(pool.map(one_stock, files(group).items()))


def month_boot(rows, stat, boot=2000, seed=SEED):
    rng = np.random.default_rng(seed)
    groups = {}
    for r in rows:
        groups.setdefault(r["date"][:7], []).append(r)
    keys = list(groups)
    draws = []
    for _ in range(boot):
        pick = rng.integers(0, len(keys), len(keys))
        sample = [r for k in pick for r in groups[keys[k]]]
        val = stat(sample)
        if val is not None:
            draws.append(val)
    d = np.array(draws)
    return float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5)), float((d <= 0).mean())


def spread(rows, f):
    up = [r["ex"] for r in rows if r["v"][f] > 0]
    dn = [r["ex"] for r in rows if r["v"][f] < 0]
    return (float(np.mean(up)) - float(np.mean(dn))) if up and dn else None


def factor_table(rows, boot=True):
    years = sorted({r["date"][:4] for r in rows})
    out = {}
    for f in SF.FACTORS:
        by_year = {y: spread([r for r in rows if r["date"][:4] == y], f) for y in years}
        valid = {y: s for y, s in by_year.items() if s is not None}
        pooled = spread(rows, f)
        if pooled is None:
            continue
        ci = month_boot(rows, lambda s: spread(s, f), boot=600) if boot else None
        out[f] = {"spread": pooled, "years_positive": sum(s > 0 for s in valid.values()), "years": len(valid),
                  "by_year": valid, "ci": ci[:2] if ci else None, "p_le0": ci[2] if ci else None,
                  "share_up": float(np.mean([r["v"][f] > 0 for r in rows])),
                  "share_down": float(np.mean([r["v"][f] < 0 for r in rows]))}
    return out


def blend_eval(rows, weights):
    """Terciles of the blend score: excess return and hit rate; top-minus-bottom with month-block bootstrap."""
    for r in rows:
        r["s"] = SF.score(r["v"], weights)
    s = np.array([r["s"] for r in rows], dtype=float)
    lo_cut, hi_cut = np.quantile(s, [1 / 3, 2 / 3])
    top = [r for r in rows if r["s"] > hi_cut] or [r for r in rows if r["s"] >= hi_cut]
    bot = [r for r in rows if r["s"] < lo_cut] or [r for r in rows if r["s"] <= lo_cut]

    def tb(sample):
        t = [r["ex"] for r in sample if r["s"] > hi_cut or (r["s"] >= hi_cut and not any(x["s"] > hi_cut for x in rows))]
        b = [r["ex"] for r in sample if r["s"] < lo_cut or (r["s"] <= lo_cut and not any(x["s"] < lo_cut for x in rows))]
        return (np.mean(t) - np.mean(b)) if t and b else None

    t_ex = [r["ex"] for r in top]
    b_ex = [r["ex"] for r in bot]
    ci_lo, ci_hi, p = month_boot(rows, lambda smp: (np.mean([r["ex"] for r in smp if r["s"] > hi_cut] or [np.nan]) -
                                                     np.mean([r["ex"] for r in smp if r["s"] < lo_cut] or [np.nan])))
    by_score = {}
    for r in rows:
        by_score.setdefault(int(r["s"]), []).append(r)
    return {"n": len(rows), "cuts": [float(lo_cut), float(hi_cut)],
            "top": {"n": len(top), "excess": float(np.mean(t_ex)), "up": float(np.mean([r["fwd"] > 0 for r in top]))},
            "bottom": {"n": len(bot), "excess": float(np.mean(b_ex)), "up": float(np.mean([r["fwd"] > 0 for r in bot]))},
            "all_up": float(np.mean([r["fwd"] > 0 for r in rows])),
            "top_minus_bottom": float(np.mean(t_ex) - np.mean(b_ex)), "ci": [ci_lo, ci_hi], "p_le0": p,
            "by_score": {k: {"n": len(v), "excess": float(np.mean([r["ex"] for r in v])), "up": float(np.mean([r["fwd"] > 0 for r in v]))}
                         for k, v in sorted(by_score.items())}}


def main():
    t0 = time.time()
    log = lambda s: print(f"[{time.time() - t0:5.0f}s] {s}", flush=True)
    dev = build("dev")
    result = {"generated": time.strftime("%Y-%m-%d"), "dev": {}, "weights": {}}
    for name in SF.HORIZONS:
        rows = [r for d in dev.values() for r in d[name]]
        tab = factor_table(rows)
        weights = {f: 1 for f, t in tab.items() if t["spread"] > 0 and t["years_positive"] >= 6}
        result["dev"][name] = {"rows": len(rows), "factors": tab, "blend": blend_eval(rows, weights)}
        result["weights"][name] = weights
        log(f"{name.upper()} dev: {len(rows):,} origins")
        for f, t in tab.items():
            log(f"   {f:10s} spread {t['spread'] * 1e4:+7.1f} bp  CI {t['ci'][0] * 1e4:+.0f}..{t['ci'][1] * 1e4:+.0f}  "
                f"years + {t['years_positive']}/{t['years']}  share +{t['share_up']:.2f}/-{t['share_down']:.2f}")
        b = result["dev"][name]["blend"]
        log(f"   blend {sorted(weights)}: top-bottom {b['top_minus_bottom'] * 1e4:+.1f} bp CI {b['ci'][0] * 1e4:+.0f}..{b['ci'][1] * 1e4:+.0f}; "
            f"up% top {b['top']['up']:.3f} bottom {b['bottom']['up']:.3f} all {b['all_up']:.3f}")
        log("   by score: " + "; ".join(f"{k}: n={v['n']} ex {v['excess'] * 1e4:+.0f}bp up {v['up']:.2f}" for k, v in b["by_score"].items()))
    assert result["weights"] == PREREGISTERED, f"weights drifted from the pre-registration: {result['weights']}"

    test = build("fresh2")
    result["test"] = {"stocks": len(test), "horizons": {}}
    for name in SF.HORIZONS:
        rows = [r for d in test.values() for r in d[name]]
        b = blend_eval(rows, result["weights"][name])
        tab = factor_table(rows, boot=False)
        passed = b["p_le0"] < 0.05 and b["top_minus_bottom"] > 0
        result["test"]["horizons"][name] = {"rows": len(rows), "blend": b, "factors": tab, "passed": bool(passed)}
        log(f"TEST {name} ({len(test)} new stocks, {len(rows):,} origins): top-bottom {b['top_minus_bottom'] * 1e4:+.1f} bp "
            f"CI {b['ci'][0] * 1e4:+.0f}..{b['ci'][1] * 1e4:+.0f} p={b['p_le0']:.4f} -> {'PASS' if passed else 'FAIL'}; "
            f"up% top {b['top']['up']:.3f} bottom {b['bottom']['up']:.3f} all {b['all_up']:.3f}")
        log("   by score: " + "; ".join(f"{k}: n={v['n']} ex {v['excess'] * 1e4:+.0f}bp up {v['up']:.2f}" for k, v in b["by_score"].items()))
        log("   factors: " + "; ".join(f"{f} {t['spread'] * 1e4:+.0f}bp {t['years_positive']}/{t['years']}" for f, t in tab.items()))

    # Live table: up-rate and excess return per score level, pooled over every stock (development + test).
    model = {"version": "swing-1.0", "generated": result["generated"], "weights": result["weights"],
             "tested": {k: {"passed": v["passed"], "top_minus_bottom": v["blend"]["top_minus_bottom"], "ci": v["blend"]["ci"],
                            "p": v["blend"]["p_le0"], "stocks": len(test)} for k, v in result["test"]["horizons"].items()},
             "levels": {}, "base_up": {}, "factors": {}}
    for name, h in SF.HORIZONS.items():
        rows = [r for d in list(dev.values()) + list(test.values()) for r in d[name]]
        for r in rows:
            r["s"] = SF.score(r["v"], result["weights"][name])
        levels = {}
        for r in rows:
            levels.setdefault(int(r["s"]), []).append(r)
        model["levels"][name] = {str(k): {"n": len(v), "up": float(np.mean([r["fwd"] > 0 for r in v])),
                                          "excess": float(np.mean([r["ex"] for r in v])), "median": float(np.median([r["fwd"] for r in v]))}
                                 for k, v in sorted(levels.items())}
        model["base_up"][name] = float(np.mean([r["fwd"] > 0 for r in rows]))
        model["factors"][name] = {f: {"spread": t["spread"], "years_positive": t["years_positive"], "years": t["years"],
                                      "in_blend": f in result["weights"][name]}
                                  for f, t in result["dev"][name]["factors"].items()}
    MODEL.write_text(json.dumps(model, indent=1))
    OUT.write_text(json.dumps(result, indent=1))
    log(f"wrote {OUT.name} and {MODEL.name}")


PREREGISTERED = {"weekly": {"reversal": 1, "tom": 1, "volregime": 1}, "monthly": {"reversal": 1, "volregime": 1}}


if __name__ == "__main__":
    main()

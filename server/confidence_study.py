"""Can we tell good signal days from bad ones? A meta-labeling study for the 20 KEEL signals.

python -m server.confidence_study            # writes validation/confidence_evidence.json and confidence_model.json

Unit, label and features: see server/confidence.py. Plan:
  1. Development (76 stocks already used by KEEL): walk-forward by calendar year. For year Y the model is fitted on
     call days whose outcome was known before Y begins, and scored on Y. Reported: AUC, calibration, and the win
     rate of the top and bottom fifth of predictions against all call days and against every day (a random entry).
  2. The meta-model failed step 1 (out-of-time AUC 0.49 / 0.50), so it was not taken further. The one stable input,
     the volatility regime, was pre-registered (validation/PREREGISTERED_CONFIDENCE.md) and tested once on the 48
     fresh stocks: buy call days in stormy regimes (>= 1.25x norm) against calm ones (< 0.8x).
  3. Live table: win rate and average R of each side's call days by volatility band, pooled over all 124 stocks,
     written to validation/confidence_model.json with the test result.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import confidence as C
from .indicators import sanitize_bars

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "validation" / "data"
OUT = ROOT / "validation" / "confidence_evidence.json"
SPLIT = "2023-01-01"
L2 = 1.0
SEED = 11


def files(group):
    if group == "dev":
        rows = {"MSTR": DATA / "MSTR.json", "TSLA": DATA / "TSLA.json"}
        for sub in ("universe", "confirm"):
            rows.update({p.stem: p for p in sorted((DATA / sub).glob("*.json")) if not p.stem.startswith("_")})
        return rows
    return {p.stem: p for p in sorted((DATA / "fresh").glob("*.json")) if not p.stem.startswith("_")}


def _bench():
    return [(b["date"], b["close"]) for b in json.loads((DATA / "QQQ.json").read_text())]


def one_stock(args):
    sym, path = args
    bars = sanitize_bars(json.loads(Path(path).read_text()))[0]
    book = C.Book(bars, _bench())
    x = book.x
    rows = []
    for side in ("buy", "sell"):
        calls = set(book.call_days(side))
        for i in range(C.S.WARMUP, x.n):
            out = book.outcome(i, side)
            if out is None:
                continue
            if i in calls:
                f = book.features(i, side)
                if f is None:
                    continue
                rows.append({"sym": sym, "side": side, "date": x.dates[i], "out_date": x.dates[i + C.HORIZON],
                             "win": out[0], "r": out[1], "f": f, "call": 1, "signals": book.fired[side][i],
                             "v": book.vm.regime(i)})
            else:
                rows.append({"sym": sym, "side": side, "date": x.dates[i], "win": out[0], "r": out[1], "call": 0,
                             "v": book.vm.regime(i)})
    return sym, rows


def build(group):
    with ProcessPoolExecutor() as pool:
        return dict(pool.map(one_stock, files(group).items()))


# ------------------------------------------------------------------ model

def fit(X, y, l2=L2, iters=60):
    """L2 logistic regression by Newton's method on standardized features."""
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    Z1 = np.hstack([np.ones((len(Z), 1)), Z])
    w = np.zeros(Z1.shape[1])
    reg = np.eye(Z1.shape[1]) * l2
    reg[0, 0] = 0.0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(Z1 @ w, -30, 30)))
        g = Z1.T @ (p - y) + reg @ w
        H = (Z1 * (p * (1 - p))[:, None]).T @ Z1 + reg
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return {"intercept": float(w[0]), "coef": w[1:].tolist(), "mean": mu.tolist(), "std": sd.tolist()}


def predict(m, X):
    Z = (X - np.array(m["mean"])) / np.array(m["std"])
    return 1 / (1 + np.exp(-np.clip(m["intercept"] + Z @ np.array(m["coef"]), -30, 30)))


def auc(p, y):
    order = np.argsort(p)
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    pos = y == 1
    n1, n0 = pos.sum(), (~pos).sum()
    return float((ranks[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else None


def cluster_boot(values_by_cluster, stat, boot=1000, seed=SEED):
    """Bootstrap over month clusters: returns (2.5%, 97.5%, share of draws <= 0)."""
    rng = np.random.default_rng(seed)
    keys = list(values_by_cluster)
    draws = []
    for _ in range(boot):
        pick = rng.integers(0, len(keys), len(keys))
        sample = [r for k in pick for r in values_by_cluster[keys[k]]]
        draws.append(stat(sample))
    draws = np.array([d for d in draws if d is not None])
    return float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5)), float((draws <= 0).mean())


def evaluate(rows, p, all_days):
    """Quintiles of predicted probability vs realized win rate and R; lift of the top fifth."""
    y = np.array([r["win"] for r in rows])
    rr = np.array([r["r"] for r in rows])
    q = np.quantile(p, [0.2, 0.4, 0.6, 0.8])
    band = np.searchsorted(q, p, side="right")
    bands = []
    for b in range(5):
        m = band == b
        bands.append({"n": int(m.sum()), "predicted": float(p[m].mean()), "win": float(y[m].mean()), "r": float(rr[m].mean())})
    by_month = {}
    for r, bb in zip(rows, band):
        by_month.setdefault(r["date"][:7], []).append((r["win"], bb))
    spread = lambda s: (np.mean([w for w, b in s if b == 4]) - np.mean([w for w, b in s if b == 0])
                        if any(b == 4 for _, b in s) and any(b == 0 for _, b in s) else None)
    lo, hi, p_le0 = cluster_boot(by_month, spread)
    base_all = float(np.mean([r["win"] for r in all_days])) if all_days else None
    top_vs_all = None
    if all_days:
        months = {}
        for r, bb in zip(rows, band):
            if bb == 4:
                months.setdefault(r["date"][:7], []).append(("t", r["win"]))
        for r in all_days:
            months.setdefault(r["date"][:7], []).append(("a", r["win"]))
        diff = lambda s: (np.mean([w for k, w in s if k == "t"]) - np.mean([w for k, w in s if k == "a"])
                          if any(k == "t" for k, _ in s) else None)
        top_vs_all = dict(zip(("ci_low", "ci_high", "p_le0"), cluster_boot(months, diff)))
    return {"n": len(rows), "auc": auc(p, y), "brier": float(np.mean((p - y) ** 2)), "base_call": float(y.mean()),
            "base_all_days": base_all, "bands": bands,
            "top_minus_bottom": bands[4]["win"] - bands[0]["win"], "top_minus_bottom_ci": [lo, hi], "top_minus_bottom_p": p_le0,
            "top_minus_all_days": (bands[4]["win"] - base_all) if base_all is not None else None, "top_minus_all_days_ci": top_vs_all}


def matrix(rows):
    return np.array([r["f"] for r in rows], dtype=float), np.array([r["win"] for r in rows], dtype=float)


def walk_forward(dev, side):
    calls = [r for rows in dev.values() for r in rows if r["call"] and r["side"] == side]
    days = [r for rows in dev.values() for r in rows if not r["call"] and r["side"] == side]
    years = sorted({r["date"][:4] for r in calls})
    preds, kept = [], []
    for y in years:
        train = [r for r in calls if r["out_date"] < f"{y}-01-01"]
        test = [r for r in calls if r["date"][:4] == y]
        if len(train) < 3000 or not test:
            continue
        m = fit(*matrix(train))
        preds.append(predict(m, matrix(test)[0]))
        kept += test
    first = kept[0]["date"][:4] if kept else None
    return evaluate(kept, np.concatenate(preds), [d for d in days if first and d["date"][:4] >= first]), first


BANDS = ((0.0, 0.8, "calm"), (0.8, 1.0, "quiet"), (1.0, 1.25, "normal"), (1.25, 1.6, "stormy"), (1.6, 99.0, "extreme"))
MODEL = ROOT / "validation" / "confidence_model.json"
BOOT = 2000


def _rate(rows):
    return float(np.mean([r["win"] for r in rows])) if rows else None


def month_boot(groups, stat, boot=BOOT, seed=SEED):
    """groups: {month: [rows...]}; stat(list_of_rows) -> number. Returns (lo, hi, share <= 0, draws)."""
    return cluster_boot(groups, stat, boot, seed)


def regime_tests(rows, since=None):
    rows = [r for r in rows if since is None or r["date"] >= since]
    out = {}
    for side in ("buy", "sell"):
        calls = [r for r in rows if r["call"] and r["side"] == side and r["v"] is not None]
        days = [r for r in rows if r["side"] == side and r["v"] is not None]
        stormy = [r for r in calls if r["v"] >= 1.25]
        calm = [r for r in calls if r["v"] < 0.8]
        by_month = {}
        for r in stormy:
            by_month.setdefault(r["date"][:7], []).append(("s", r["win"]))
        for r in calm:
            by_month.setdefault(r["date"][:7], []).append(("c", r["win"]))
        diff = lambda smp: (np.mean([w for k, w in smp if k == "s"]) - np.mean([w for k, w in smp if k == "c"])
                            if any(k == "s" for k, _ in smp) and any(k == "c" for k, _ in smp) else None)
        lo, hi, p = month_boot(by_month, diff)
        sm = {}
        for r in stormy:
            sm.setdefault(r["date"][:7], []).append(r["win"])
        s_lo, s_hi, _ = month_boot(sm, lambda smp: float(np.mean(smp)) - 0.5)
        bands = []
        for a, b, name in BANDS:
            c_ = [r for r in calls if a <= r["v"] < b]
            d_ = [r for r in days if a <= r["v"] < b]
            bands.append({"band": name, "from": a, "to": b, "calls": len(c_), "win": _rate(c_),
                          "r": float(np.mean([r["r"] for r in c_])) if c_ else None,
                          "every_day_win": _rate(d_), "signal_minus_every_day": (_rate(c_) - _rate(d_)) if c_ and d_ else None})
        out[side] = {"calls": len(calls), "win": _rate(calls), "every_day_win": _rate(days),
                     "stormy": {"n": len(stormy), "win": _rate(stormy), "ci": [s_lo + 0.5, s_hi + 0.5]},
                     "calm": {"n": len(calm), "win": _rate(calm)},
                     "stormy_minus_calm": (_rate(stormy) - _rate(calm)) if stormy and calm else None,
                     "ci": [lo, hi], "p_one_sided": p, "bands": bands}
    return out


def main():
    t0 = time.time()
    log = lambda s: print(f"[{time.time() - t0:5.0f}s] {s}", flush=True)
    dev = build("dev")
    log(f"dev: {len(dev)} stocks, {sum(r['call'] for rs in dev.values() for r in rs):,} call days")
    result = {"generated": time.strftime("%Y-%m-%d"), "barrier": {"up_atr": C.UP, "down_atr": C.DOWN, "sessions": C.HORIZON},
              "features": list(C.NAMES), "dev": {}}
    for side in ("buy", "sell"):
        ev, first = walk_forward(dev, side)
        result["dev"][side] = {**ev, "from_year": first}
        log(f"DEV {side}: n={ev['n']:,} AUC {ev['auc']:.3f} base(call) {ev['base_call']:.3f} base(all days) {ev['base_all_days']:.3f}")
        for k, b in enumerate(ev["bands"]):
            log(f"   q{k + 1}: predicted {b['predicted']:.3f} won {b['win']:.3f} avg R {b['r']:+.3f}  n={b['n']:,}")
        log(f"   top-bottom {ev['top_minus_bottom']:+.3f} CI {ev['top_minus_bottom_ci']}; top-all days {ev['top_minus_all_days']:+.3f} {ev['top_minus_all_days_ci']}")
    result["meta_model"] = {"verdict": "failed", "reason": "out-of-time AUC at or below 0.5 on the development stocks"}
    result["dev_regime"] = regime_tests([r for rs in dev.values() for r in rs])

    fresh = build("fresh")
    log(f"fresh: {len(fresh)} stocks, {sum(r['call'] for rs in fresh.values() for r in rs):,} call days")
    fr = [r for rs in fresh.values() for r in rs]
    h1 = regime_tests(fr)
    h2 = regime_tests(fr, since="2023-01-01")
    b = h1["buy"]
    passed = b["p_one_sided"] < 0.05 and b["stormy"]["ci"][0] > 0.5
    result["fresh"] = {"stocks": len(fresh), "H1_all_years": h1, "H2_since_2023": h2,
                       "decision": {"passed": bool(passed), "rule": "buy stormy-minus-calm win rate, month-block p < 0.05, and stormy win-rate CI above 50%",
                                    "difference": b["stormy_minus_calm"], "ci": b["ci"], "p": b["p_one_sided"],
                                    "stormy_win": b["stormy"]["win"], "stormy_ci": b["stormy"]["ci"]}}
    for name, t in (("H1 fresh, all years", h1), ("H2 fresh, since 2023", h2)):
        for side in ("buy", "sell"):
            x = t[side]
            log(f"{name} {side}: calls {x['calls']:,} win {x['win']:.3f} (every day {x['every_day_win']:.3f}); "
                f"stormy {x['stormy']['win']:.3f} n={x['stormy']['n']} CI {x['stormy']['ci'][0]:.3f}-{x['stormy']['ci'][1]:.3f}; "
                f"calm {x['calm']['win']:.3f} n={x['calm']['n']}; diff {x['stormy_minus_calm']:+.3f} CI {x['ci'][0]:+.3f}..{x['ci'][1]:+.3f} p={x['p_one_sided']:.3f}")
            log("      bands: " + "; ".join(f"{bb['band']} {bb['win']:.3f} (every day {bb['every_day_win']:.3f}, n={bb['calls']})" for bb in x["bands"] if bb["win"] is not None))
    log(f"DECISION {result['fresh']['decision']}")

    pooled = regime_tests([r for rs in list(dev.values()) + list(fresh.values()) for r in rs])
    model = {"version": C.MODEL_VERSION, "generated": result["generated"], "barrier": result["barrier"],
             "stocks": len(dev) + len(fresh), "tested": result["fresh"]["decision"],
             "sides": {side: {"base": pooled[side]["win"], "every_day": pooled[side]["every_day_win"], "bands": pooled[side]["bands"]}
                       for side in ("buy", "sell")}}
    MODEL.write_text(json.dumps(model, indent=1))
    result["pooled"] = pooled
    OUT.write_text(json.dumps(result, indent=1))
    log(f"wrote {OUT.name} and {MODEL.name}")


if __name__ == "__main__":
    main()

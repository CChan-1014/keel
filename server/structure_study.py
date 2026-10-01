"""Do gaps and stretches from the mean really "get filled", or is that just geometry?

python -m server.structure_study      # writes validation/structure_evidence.json (about a minute)

Price revisits any nearby level within a few days, so a high fill rate alone proves nothing. For every gap (or stretch)
the fill level is compared with RANDOM levels at the same distance in ATRs, taken on every ordinary day of the same stock:
the control probability that price touches such a level within h sessions. A real "magnet" would show a clear positive
gap-minus-control lift; none of this is tuned. Run on the exploratory universe and, separately, on stocks not used to
choose any rule. The two new signals (gap_fade, zscore) are also event-studied on the unseen stocks.
"""
import bisect
import json
import time
from pathlib import Path

from . import gaps as G
from . import signals as S
from .indicators import atr_adx, sanitize_bars
from .research import FOCUS, PRIMARY, bootstrap, events_for, make_factors, prep, summarize, t_stat

HS = (5, 10, 20)
DIST_BINS = ((0.0, 0.5, "under 0.5 ATR"), (0.5, 1.0, "0.5–1 ATR"), (1.0, 2.0, "1–2 ATR"), (2.0, 99.0, "2+ ATR"))


def _bars(path):
    return sanitize_bars(json.loads(Path(path).read_text()))[0]


def _excursions(bars, atr, h):
    down, up = [], []
    for j in range(252, len(bars) - h):
        a = atr[j]
        if not a:
            continue
        lo = min(b["low"] for b in bars[j + 1:j + h + 1])
        hi = max(b["high"] for b in bars[j + 1:j + h + 1])
        down.append((bars[j]["close"] - lo) / a)
        up.append((hi - bars[j]["close"]) / a)
    return sorted(down), sorted(up)


def _touch_prob(sorted_exc, dist):
    return 1 - bisect.bisect_left(sorted_exc, dist) / len(sorted_exc)


def collect(files):
    """Per-event (hit, control) for gaps and mean stretches, keyed by (kind, horizon, label, direction)."""
    out = {}

    def put(kind, h, label, direction, hit, ctl):
        for d in (direction, "all"):
            for lab in (label, "all"):
                out.setdefault((kind, h, lab, d), []).append((hit, ctl))

    for sym, path in files.items():
        bars = _bars(path)
        n = len(bars)
        atr = atr_adx(bars)[0]
        x, _ = S.compute(bars)
        exc = {h: _excursions(bars, atr, h) for h in HS}
        for g in G.find_gaps(bars, atr, start=252):
            i = g["index"]
            if g["filled_same_day"] or not atr[i]:
                continue
            close = bars[i]["close"]
            if (g["direction"] == "up" and close <= g["prev_close"]) or (g["direction"] == "down" and close >= g["prev_close"]):
                continue
            dist = abs(close - g["prev_close"]) / atr[i]
            side = 0 if g["direction"] == "up" else 1          # level below price after an up gap
            for h in HS:
                if i + h < n:
                    hit = g["fill_index"] is not None and g["fill_index"] - i <= h
                    put("gap", h, G.bucket(g["size_atr"]), g["direction"], hit, _touch_prob(exc[h][side], dist))
        # Mean stretch: first close at or beyond 2 sigma from the 20-day mean; the level is the mean.
        for i in range(253, n - 1):
            lo, up_, mid, a = x.bb_lo[i], x.bb_up[i], x.bb_mid[i], atr[i]
            if not (a and mid):
                continue
            below, above = bars[i]["close"] <= lo, bars[i]["close"] >= up_
            was = x.bb_lo[i - 1] is not None and (bars[i - 1]["close"] <= x.bb_lo[i - 1] or bars[i - 1]["close"] >= x.bb_up[i - 1])
            if (not below and not above) or was:
                continue
            dist = abs(mid - bars[i]["close"]) / a
            side = 1 if below else 0                              # the mean is above price after a drop
            direction = "below" if below else "above"
            for h in HS:
                if i + h < n:
                    seg = bars[i + 1:i + h + 1]
                    hit = (max(b["high"] for b in seg) >= mid) if below else (min(b["low"] for b in seg) <= mid)
                    put("mean", h, "stretch", direction, hit, _touch_prob(exc[h][side], dist))
    return out


def table(collected, kind, labels):
    res = {}
    for h in HS:
        res[f"h{h}"] = {}
        for lab in labels:
            row = {}
            for d in ("all", "up", "down", "below", "above"):
                v = collected.get((kind, h, lab, d))
                if v and len(v) >= 30:
                    p, c = sum(a for a, _ in v) / len(v), sum(b for _, b in v) / len(v)
                    row[d] = {"n": len(v), "event": p, "control": c, "lift": p - c}
            if row:
                res[f"h{h}"][lab] = row
    return res


def unseen_signals(root, universe_files, confirm_files):
    bench = _bars(root / "QQQ.json")
    pairs = [(b["date"], b["close"]) for b in bench]
    data = {s: _bars(p) for s, p in universe_files.items() if s in ("SPY", "IWM")}
    factors = make_factors(data, bench)
    prepped = {s: prep(s, _bars(p), pairs, factors) for s, p in confirm_files.items()}
    out = {}
    for sid in ("gap_fill", "zscore"):
        out[sid] = {}
        for side in ("buy", "sell"):
            for kind, alpha in (("raw", False), ("alpha", True)):
                ev = [e for p in prepped.values() for e in events_for(p, sid, side, PRIMARY, alpha=alpha)]
                st = summarize(ev)
                if ev:
                    lo, hi, pv = bootstrap(ev, boot=1000)
                    st.update({"ci95": [lo, hi] if lo is not None else None, "p": pv, "t": t_stat(ev)})
                out[sid].setdefault(side, {})[kind] = st
    return out


def main():
    t0 = time.time()
    root = Path("validation/data")
    uni = {s: root / f"{s}.json" for s in FOCUS}
    uni.update({p.stem: p for p in sorted((root / "universe").glob("*.json")) if not p.stem.startswith("_")})
    unseen = {p.stem: p for p in sorted((root / "confirm").glob("*.json")) if not p.stem.startswith("_")}
    labels = [b[2] for b in G.BUCKETS] + ["all"]
    out = {"horizons": list(HS), "definition": {"min_gap_atr": G.MIN_ATR, "stretch": "first close beyond 2 standard deviations of the 20-day mean"},
           "universe_sizes": {"exploratory": len(uni), "unseen": len(unseen)}}
    for name, files in (("exploratory", uni), ("unseen", unseen)):
        col = collect(files)
        out.setdefault("gaps", {})[name] = table(col, "gap", labels)
        out.setdefault("mean", {})[name] = table(col, "mean", ["stretch", "all"])
        print(f"[{time.time() - t0:4.0f}s] {name}: gap events {sum(len(v) for k, v in col.items() if k[0] == 'gap' and k[2] == 'all' and k[3] == 'all' and k[1] == 10)}")
    # Gap fill rates by size, for the product: unconditional on control (descriptive), pooled over the exploratory universe.
    fills = {}
    for sym, path in uni.items():
        bars = _bars(path)
        atr = atr_adx(bars)[0]
        for g in G.find_gaps(bars, atr, start=252):
            g["_n"] = len(bars)
            fills.setdefault("rows", []).append(g)
    rows = fills["rows"]
    desc = {}
    for direction in ("all", "up", "down"):
        for _, _, name in G.BUCKETS + ((0, 0, "all"),):
            sub = [g for g in rows if (direction == "all" or g["direction"] == direction) and (name == "all" or G.bucket(g["size_atr"]) == name)]
            op = [g for g in sub if not g["filled_same_day"]]
            if len(sub) < 30:
                continue
            e = {"n": len(sub), "same_day": sum(g["filled_same_day"] for g in sub) / len(sub), "true_gap_share": sum(g["true_gap"] for g in sub) / len(sub)}
            for h in G.HORIZONS:
                el = [g for g in op if g["index"] + h < g["_n"]]
                e[f"p{h}"] = sum(g["fill_index"] is not None and g["fill_index"] - g["index"] <= h for g in el) / len(el) if len(el) >= 30 else None
            days = sorted(g["days_to_fill"] for g in op if g["fill_index"] is not None)
            e["median_days"] = days[len(days) // 2] if days else None
            e["never"] = sum(g["fill_index"] is None for g in op) / max(1, len(op))
            desc[f"{direction}|{name}"] = e
    out["gap_fill_rates"] = desc
    out["new_signals_unseen"] = unseen_signals(root, uni, unseen)
    out["input_note"] = "Exploratory universe: MSTR, TSLA and 38 others. Unseen: 36 other tickers (not used to pick these rules)."
    dest = Path("validation/structure_evidence.json")
    dest.write_text(json.dumps(out, indent=1, allow_nan=False, default=float))
    print(f"[{time.time() - t0:4.0f}s] wrote {dest}")


if __name__ == "__main__":
    main()

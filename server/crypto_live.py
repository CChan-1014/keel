"""Live crypto desk: DCA conditions with tested evidence, funding, positioning and an estimated liquidation map.

Tested (validation/PREREGISTERED_CRYPTO.md): trend vs the 50/20-day, funding, crash days, premium, momentum, all
judged on 30- and 90-day forward returns across 14 coins never used to choose them.
Untested, live context only (Binance keeps ~30 days): open interest, long/short ratios, taker flow, and the
liquidation map, which is an ESTIMATE: positions are assumed to open when open interest rises, split long/short by
that hour's taker flow, spread over typical leverage, and removed when price trades through their liquidation price
or when open interest falls. Exchanges do not publish where real liquidation levels sit.
"""
from __future__ import annotations

import asyncio
import json
import math
import time
from functools import lru_cache
from pathlib import Path

import httpx

from . import crypto_data as CD
from . import crypto_study as CS

MODEL = Path(__file__).resolve().parents[1] / "validation" / "crypto_model.json"
COINS = ["SOL", "BTC", "ETH"] + [c for c in CD.TEST if c != "SOL"]
LEVERAGE = ((5, 0.15), (10, 0.30), (25, 0.30), (50, 0.15), (100, 0.10))
MAINT = 0.005
RULE_TEXT = {
    "above_sma50": ("Above the 50-day average", "trend"),
    "trend_combo": ("Above 20- and 50-day, up on the week", "trend"),
    "breakout20": ("At a 20-day high", "trend"),
    "momentum7": ("Up over the last 7 days", "trend"),
    "funding_high": ("Funding in its top fifth (90 days)", "funding"),
    "below_sma20": ("Below the 20-day average", "dip"),
    "dip7": ("Sharp 7-day drop", "dip"),
    "rsi_low": ("RSI under 35", "dip"),
    "crash_day": ("Crash day on heavy volume (liquidation flush)", "dip"),
    "funding_neg": ("Negative funding (shorts paying)", "funding"),
    "funding_low": ("Funding in its bottom fifth (90 days)", "funding"),
    "premium_neg": ("Perp below spot (backwardation)", "funding"),
    "taker_sell": ("Aggressive selling (taker flow, bottom fifth)", "flow"),
}

_cache: dict = {}


@lru_cache(maxsize=1)
def load_model():
    try:
        return json.loads(MODEL.read_text())
    except (OSError, ValueError):
        return None


async def _cached(key, ttl, factory):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = await factory()
    _cache[key] = (time.time(), val)
    return val


async def build(symbol: str = "SOL") -> dict:
    symbol = symbol.upper()
    if symbol not in COINS:
        raise ValueError(f"{symbol} is not on the crypto desk.")
    async with httpx.AsyncClient(timeout=20) as client:
        hist, live = await asyncio.gather(
            _cached(f"hist:{symbol}", 900, lambda: CD.history(client, symbol)),
            _cached(f"live:{symbol}", 60, lambda: CD.live(client, symbol)),
        )
    return await asyncio.to_thread(assemble, symbol, hist, live)


def assemble(symbol, hist, live):
    model = load_model() or {}
    feats = CS.features(hist)
    i = len(hist) - 1
    c = [r["close"] for r in hist]
    f = feats[i]
    last = hist[i]
    mark = float((live.get("premium_now") or {}).get("markPrice") or last["close"])
    sma = lambda n: sum(c[i - n + 1:i + 1]) / n if i + 1 >= n else None
    sma20, sma50, sma200 = sma(20), sma(50), sma(200)
    sma200_prev = sum(c[i - 229:i - 29]) / 200 if i >= 230 else None
    bull = bool(sma200 and sma200_prev and c[i] > sma200 and sma200 > sma200_prev)

    # ---- tested conditions active now
    rules = model.get("rules", {})
    conditions = []
    for k, (label, group) in RULE_TEXT.items():
        r = rules.get(k)
        if r is None:
            continue
        status = "primary" if k == "above_sma50" else "confirmed" if k in ("below_sma20", "funding_neg", "crash_day", "funding_low") else "exploratory"
        conditions.append({"id": k, "label": label, "group": group, "status": status, "active": bool(f.get(k)), "h30": r["h30"], "h30_ci": r["h30_ci"],
                           "h90": r["h90"], "h90_ci": r["h90_ci"], "sol_h30": r.get("sol_h30"),
                           "verdict": _verdict(r)})
    order = {"primary": 0, "confirmed": 1, "exploratory": 2}
    conditions.sort(key=lambda x: (order[x["status"]], not x["active"], -abs(x["h30"])))
    above50 = bool(f.get("above_sma50"))
    knife = bool(f.get("below_sma20")) and (bool(f.get("crash_day")) or bool(f.get("funding_neg")) or bool(f.get("dip7")))
    if above50 and not f.get("below_sma20"):
        grade, word = "good", "Good time to add"
    elif above50:
        grade, word = "fair", "OK to add"
    elif knife:
        grade, word = "avoid", "Falling knife: steady DCA only"
    else:
        grade, word = "weak", "Steady DCA only"
    h1 = rules.get("above_sma50", {})
    below = rules.get("below_sma20", {})

    return {
        "symbol": symbol, "as_of": last["date"], "price": mark, "close": last["close"],
        "change_24h": mark / c[i] - 1 if c[i] else None, "change_7d": c[i] / c[i - 7] - 1, "change_30d": c[i] / c[i - 30] - 1,
        "levels": {"sma20": sma20, "sma50": sma50, "sma200": sma200, "high_365": max(c[-365:]), "low_365": min(c[-365:]),
                   "drawdown": c[i] / max(c[-365:]) - 1},
        "regime": {"bull": bull, "above_200": bool(sma200 and c[i] > sma200), "sma200_rising": bool(sma200 and sma200_prev and sma200 > sma200_prev),
                   "note": "Bull regime = close above a 200-day average that is higher than a month ago."},
        "dca": {"grade": grade, "word": word, "above_50": above50, "above_20": not f.get("below_sma20"),
                "edge_now": h1.get("h30") if above50 else below.get("h30") if f.get("below_sma20") else None,
                "conditions": conditions, "passed": model.get("H1_passed"), "strategy": model.get("strategy"),
                "test_coins": len(model.get("test_coins", []))},
        "funding": _funding(hist, live),
        "positioning": _positioning(live, mark),
        "liquidations": {"map": liquidation_map(live, mark), "recent": _okx_liqs(live, mark)},
        "chart": [{"time": r["date"], "open": r["open"], "high": r["high"], "low": r["low"], "close": r["close"]} for r in hist[-400:]],
        "coins": COINS,
    }


def _verdict(r):
    lo, hi = r["h30_ci"]
    if lo > 0:
        return "better entries"
    if hi < 0:
        return "worse entries"
    return "no clear effect"


def _funding(hist, live):
    recent = [(int(x["fundingTime"]), float(x["fundingRate"])) for x in live.get("recent_funding") or []]
    pn = live.get("premium_now") or {}
    now = float(pn["lastFundingRate"]) if pn.get("lastFundingRate") not in (None, "") else (recent[-1][1] if recent else None)
    daily = [r["funding"] for r in hist[-365:] if r["funding"] is not None]
    d30 = [r["funding"] for r in hist[-30:] if r["funding"] is not None]
    today = daily[-1] if daily else None
    pct = (sum(v < today for v in daily) / len(daily)) if daily and today is not None else None
    return {"now_8h": now, "annualized": now * 3 * 365 if now is not None else None,
            "avg30_daily": sum(d30) / len(d30) if d30 else None, "percentile_1y": pct,
            "next_time": pn.get("nextFundingTime"), "premium": float(pn["markPrice"]) / float(pn["indexPrice"]) - 1 if pn.get("indexPrice") else None,
            "series": [{"time": t // 1000, "rate": r} for t, r in recent[-270:]]}


def _positioning(live, mark):
    oi = live.get("oi_hist") or []
    ser = [{"time": int(x["timestamp"]) // 1000, "usd": float(x["sumOpenInterestValue"]), "coins": float(x["sumOpenInterest"])} for x in oi]
    now_coins = float((live.get("oi_now") or {}).get("openInterest") or (ser[-1]["coins"] if ser else 0))
    chg = lambda hours: (ser[-1]["usd"] / ser[-1 - hours]["usd"] - 1) if len(ser) > hours else None
    ls = live.get("global_ls") or []
    top = live.get("top_ls") or []
    tk = live.get("taker") or []
    taker24 = None
    if tk:
        b = sum(float(x["buyVol"]) for x in tk[-24:])
        s = sum(float(x["sellVol"]) for x in tk[-24:])
        taker24 = b / (b + s) if b + s else None
    return {"oi_coins": now_coins, "oi_usd": now_coins * mark, "oi_change_24h": chg(24), "oi_change_7d": chg(168),
            "oi_series": [{"time": x["time"], "usd": x["usd"]} for x in ser],
            "long_short_accounts": float(ls[-1]["longShortRatio"]) if ls else None,
            "long_share_accounts": float(ls[-1]["longAccount"]) if ls else None,
            "long_short_top_positions": float(top[-1]["longShortRatio"]) if top else None,
            "ls_series": [{"time": int(x["timestamp"]) // 1000, "ratio": float(x["longShortRatio"])} for x in ls],
            "taker_buy_share_24h": taker24}


def liquidation_map(live, mark, span=0.30, bins=60):
    """Estimated liquidation notional by price, from hourly open-interest changes (see module docstring)."""
    oi = {int(x["timestamp"]): float(x["sumOpenInterest"]) for x in live.get("oi_hist") or []}
    bars = live.get("hourly") or []
    if len(oi) < 48 or len(bars) < 48:
        return None
    buckets = []          # [side, liq_price, coins]
    prev = None
    for k in bars:
        t, hi, lo, close, vol, tb = int(k[0]), float(k[2]), float(k[3]), float(k[4]), float(k[5]), float(k[9])
        # liquidate anything this bar traded through
        buckets = [b for b in buckets if not ((b[0] == "long" and lo <= b[1]) or (b[0] == "short" and hi >= b[1]))]
        cur = oi.get(t + 3_600_000) or oi.get(t)
        if cur is None:
            continue
        if prev is not None:
            delta = cur - prev
            if delta > 0:
                buy = tb / vol if vol else 0.5
                for side, share in (("long", buy), ("short", 1 - buy)):
                    for lev, w in LEVERAGE:
                        px = close * (1 - 1 / lev + MAINT) if side == "long" else close * (1 + 1 / lev - MAINT)
                        buckets.append([side, px, delta * share * w])
            elif delta < 0:
                total = sum(b[2] for b in buckets)
                if total > 0:
                    keep = max(0.0, 1 + delta / total)
                    for b in buckets:
                        b[2] *= keep
        prev = cur
    lo_px, hi_px = mark * (1 - span), mark * (1 + span)
    step = (hi_px - lo_px) / bins
    grid = [{"price": lo_px + step * (j + 0.5), "long_usd": 0.0, "short_usd": 0.0} for j in range(bins)]
    for side, px, coins in buckets:
        if lo_px <= px < hi_px:
            j = int((px - lo_px) / step)
            grid[j][f"{side}_usd"] += coins * px
    below = [g for g in grid if g["price"] < mark]
    above = [g for g in grid if g["price"] > mark]
    big_long = max(below, key=lambda g: g["long_usd"], default=None)
    big_short = max(above, key=lambda g: g["short_usd"], default=None)
    return {"bins": grid, "step": step, "span": span, "hours": len(bars),
            "largest_long": big_long and {"price": big_long["price"], "usd": big_long["long_usd"], "distance": big_long["price"] / mark - 1},
            "largest_short": big_short and {"price": big_short["price"], "usd": big_short["short_usd"], "distance": big_short["price"] / mark - 1},
            "long_total": sum(g["long_usd"] for g in below), "short_total": sum(g["short_usd"] for g in above),
            "note": "Estimate: positions assumed to open as open interest rose, split by taker flow, spread over 5–100× leverage; "
                    "removed when price traded through them. Not exchange data."}


def _okx_liqs(live, mark):
    data = (live.get("okx_liquidations") or {}).get("data") or []
    rows = []
    for d in data:
        for x in d.get("details", []):
            try:
                rows.append({"time": int(x["ts"]) // 1000, "side": "long" if x.get("posSide") == "long" else "short",
                             "price": float(x["bkPx"]), "size": float(x["sz"])})
            except (KeyError, ValueError):
                continue
    rows.sort(key=lambda r: r["time"], reverse=True)
    span_h = (rows[0]["time"] - rows[-1]["time"]) / 3600 if len(rows) > 1 else None
    return {"rows": rows[:25], "count": len(rows), "longs": sum(r["side"] == "long" for r in rows),
            "shorts": sum(r["side"] == "short" for r in rows), "hours": span_h,
            "note": "Most recent filled liquidations on OKX perpetual swaps (size in contracts). A sample, not the whole market."}

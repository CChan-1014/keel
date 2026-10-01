"""Crypto market data from public, keyless endpoints (Binance spot + USD-M futures, OKX).

python -m server.crypto_data            # research history -> validation/data/crypto/<SYM>.json

History (full, from listing): daily spot candles, daily perpetual candles (with taker-buy volume), funding rate
(every 8h) and the daily premium index (perp vs spot basis). Live-only (Binance keeps ~30 days): open interest,
long/short account ratios and taker buy/sell ratio, used for context and the estimated liquidation map, never in
backtests.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

SPOT = "https://api.binance.com"
FUT = "https://fapi.binance.com"
OKX = "https://www.okx.com"
OUT = Path(__file__).resolve().parents[1] / "validation" / "data" / "crypto"
DEV = ["BTC", "ETH"]
TEST = ["SOL", "BNB", "XRP", "ADA", "DOGE", "AVAX", "LINK", "DOT", "LTC", "BCH", "NEAR", "ATOM", "UNI", "AAVE"]
DAY = 86_400_000


async def _get(client, url, params):
    for attempt in range(4):
        r = await client.get(url, params=params)
        if r.status_code in (418, 429):
            await asyncio.sleep(2 + attempt * 3)
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()


async def klines(client, sym, futures=False, interval="1d", start=1_500_000_000_000, end=None):
    url = f"{FUT}/fapi/v1/klines" if futures else f"{SPOT}/api/v3/klines"
    out, t = [], start
    end = end or int(time.time() * 1000)
    while t < end:
        rows = await _get(client, url, {"symbol": f"{sym}USDT", "interval": interval, "startTime": t, "limit": 1000 if not futures else 1500})
        if not rows:
            break
        out += rows
        t = rows[-1][0] + 1
        if len(rows) < 500:
            break
    return out


async def funding(client, sym, start=1_500_000_000_000):
    out, t = [], start
    while True:
        rows = await _get(client, f"{FUT}/fapi/v1/fundingRate", {"symbol": f"{sym}USDT", "startTime": t, "limit": 1000})
        if not rows:
            break
        out += [{"t": r["fundingTime"], "rate": float(r["fundingRate"])} for r in rows]
        t = rows[-1]["fundingTime"] + 1
        if len(rows) < 1000:
            break
    return out


async def premium(client, sym, start=1_500_000_000_000):
    out, t = [], start
    end = int(time.time() * 1000)
    while t < end:
        rows = await _get(client, f"{FUT}/fapi/v1/premiumIndexKlines", {"symbol": f"{sym}USDT", "interval": "1d", "startTime": t, "limit": 1500})
        if not rows:
            break
        out += rows
        t = rows[-1][0] + 1
        if len(rows) < 1500:
            break
    return out


def _day(ms):
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def assemble(spot, perp, fund, prem):
    """One row per UTC day: spot OHLCV, perp taker-buy share, mean funding (daily sum of 8h rates), close premium."""
    pmap = {_day(k[0]): k for k in perp}
    fmap = {}
    for f in fund:
        fmap.setdefault(_day(f["t"]), []).append(f["rate"])
    qmap = {_day(k[0]): float(k[4]) for k in prem}
    rows = []
    for k in spot:
        d = _day(k[0])
        if k[0] + DAY > time.time() * 1000:          # skip today's unfinished candle
            continue
        p = pmap.get(d)
        vol = float(p[5]) if p else None
        rows.append({"date": d, "open": float(k[1]), "high": float(k[2]), "low": float(k[3]), "close": float(k[4]),
                     "volume": float(k[5]),
                     "taker_buy": (float(p[9]) / vol) if p and vol else None,
                     "funding": sum(fmap[d]) if d in fmap else None,
                     "premium": qmap.get(d)})
    return rows


async def history(client, sym):
    spot, perp, fund, prem = await asyncio.gather(klines(client, sym), klines(client, sym, futures=True),
                                                  funding(client, sym), premium(client, sym))
    return assemble(spot, perp, fund, prem)


# ------------------------------------------------------------------ live context (last ~30 days only)

async def live(client, sym):
    s = f"{sym}USDT"

    async def safe(coro, default=None):
        try:
            return await coro
        except Exception:
            return default

    oi_now, oi_hist, glsr, top, taker, prem_now, recent_fund, liq = await asyncio.gather(
        safe(_get(client, f"{FUT}/fapi/v1/openInterest", {"symbol": s})),
        safe(_get(client, f"{FUT}/futures/data/openInterestHist", {"symbol": s, "period": "1h", "limit": 500}), []),
        safe(_get(client, f"{FUT}/futures/data/globalLongShortAccountRatio", {"symbol": s, "period": "1h", "limit": 168}), []),
        safe(_get(client, f"{FUT}/futures/data/topLongShortPositionRatio", {"symbol": s, "period": "1h", "limit": 168}), []),
        safe(_get(client, f"{FUT}/futures/data/takerlongshortRatio", {"symbol": s, "period": "1h", "limit": 168}), []),
        safe(_get(client, f"{FUT}/fapi/v1/premiumIndex", {"symbol": s})),
        safe(_get(client, f"{FUT}/fapi/v1/fundingRate", {"symbol": s, "limit": 270}), []),
        safe(_get(client, f"{OKX}/api/v5/public/liquidation-orders", {"instType": "SWAP", "uly": f"{sym}-USDT", "state": "filled", "limit": 100}), {}),
    )
    hourly = await safe(klines(client, sym, futures=True, interval="1h", start=int(time.time() * 1000) - 21 * DAY), [])
    return {"oi_now": oi_now, "oi_hist": oi_hist, "global_ls": glsr, "top_ls": top, "taker": taker,
            "premium_now": prem_now, "recent_funding": recent_fund, "okx_liquidations": liq, "hourly": hourly}


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=30) as client:
        for sym in DEV + TEST:
            if (OUT / f"{sym}.json").exists() and "--refresh" not in sys.argv:
                continue
            try:
                rows = await history(client, sym)
                (OUT / f"{sym}.json").write_text(json.dumps(rows))
                fund = [r for r in rows if r["funding"] is not None]
                print(sym, len(rows), rows[0]["date"], rows[-1]["date"], f"funding days {len(fund)}", flush=True)
            except Exception as e:
                print(sym, "FAILED", type(e).__name__, str(e)[:100], file=sys.stderr)
            await asyncio.sleep(0.5)


if __name__ == "__main__":
    asyncio.run(main())

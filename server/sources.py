"""Fetch the public tapes KEEL reads. Results are cached; a failed refresh keeps the last good copy."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import date, timedelta
from urllib.parse import quote

import httpx

from .parse import (
    filing_url,
    html_to_text,
    parse_8k_text,
    parse_analyst,
    parse_binance_klines,
    parse_cnbc_chart,
    parse_cnbc_quotes,
    parse_coingecko_treasury,
    parse_earnings,
    parse_earnings_date,
    parse_nasdaq_history,
    parse_rss,
    classify_headline,
)
from .indicators import sanitize_bars

log = logging.getLogger("keel")

BROWSER = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)
# SEC rejects user-agents whose contact address is not a normal email.
SEC_UA = os.environ.get("KEEL_SEC_UA", "KEEL MSTR Desk contact@example.com")  # set KEEL_SEC_UA to a real contact; SEC asks for one
CIK = "0001050446"
TSLA_CIK = "0001318605"
KEEP_FORMS = {
    "8-K", "8-K/A", "10-Q", "10-K", "10-K/A",
    "424B2", "424B3", "424B4", "424B5", "424B7",
    "S-3", "S-3ASR", "FWP",
}
FORM_TAGS = {
    "10-Q": ["earnings"],
    "10-K": ["earnings"],
    "10-K/A": ["earnings"],
    "424B2": ["capital"],
    "424B3": ["capital"],
    "424B4": ["capital"],
    "424B5": ["capital"],
    "424B7": ["capital"],
    "S-3": ["capital"],
    "S-3ASR": ["capital"],
    "FWP": ["capital"],
}


class Feed:
    def __init__(self):
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=10.0),
            follow_redirects=True,
            headers={"User-Agent": BROWSER, "Accept": "application/json"},
        )
        self.store: dict[str, tuple[float, object]] = {}
        self.inflight: dict[str, asyncio.Task] = {}
        self.stale_keys: set[str] = set()
        self.data_notes: dict[str, dict] = {}  # per-feed sanitizer reports, for the data-quality panel
        self.lock = asyncio.Lock()

    async def aclose(self):
        await self.client.aclose()

    async def cached(self, key: str, ttl: float, factory):
        async with self.lock:
            hit = self.store.get(key)
            now = time.monotonic()
            if hit and now - hit[0] < ttl:
                return hit[1]
            task = self.inflight.get(key)
            if task is None or task.cancelled():
                task = asyncio.create_task(self._store(key, factory))
                self.inflight[key] = task
        # Shield: one caller disconnecting (a closed browser tab) must not cancel the fetch other callers share.
        return await asyncio.shield(task)

    async def _store(self, key: str, factory):
        me = asyncio.current_task()
        try:
            try:
                value = await factory()
            except Exception:
                async with self.lock:
                    stale = self.store.get(key)
                if stale:
                    self.stale_keys.add(key)
                    log.warning("refresh failed for %s; using the previous copy", key, exc_info=True)
                    return stale[1]
                raise
            async with self.lock:
                self.store[key] = (time.monotonic(), value)
                self.stale_keys.discard(key)
            return value
        finally:
            # Always unregister, including on cancellation, or the key stays poisoned until restart.
            if self.inflight.get(key) is me:
                self.inflight.pop(key, None)

    async def _json(self, url: str, headers: dict | None = None, params: dict | None = None):
        response = await self.client.get(url, headers=headers, params=params)
        response.raise_for_status()
        return response.json()

    async def _text(self, url: str, headers: dict | None = None):
        response = await self.client.get(url, headers=headers)
        response.raise_for_status()
        return response.text

    async def quotes(self) -> dict[str, dict]:
        return await self.cached("quotes", 6, self._quotes)

    async def quotes_for(self, symbol: str) -> dict[str, dict]:
        if symbol == "MSTR":
            return await self.quotes()
        symbols = f"{symbol}|QQQ|.VIX|US10Y|.DXY"
        return await self.cached(f"quotes:{symbol}", 6, lambda: self._quotes_symbols(symbols, symbol))

    async def _quotes(self) -> dict[str, dict]:
        return await self._quotes_symbols("MSTR|.VIX|QQQ|US10Y|.DXY|BTC.CM=", "MSTR")

    async def _quotes_symbols(self, symbols: str, required: str) -> dict[str, dict]:
        payload = await self._json(
            "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol",
            params={
                "symbols": symbols,
                "requestMethod": "itv",
                "noform": "1",
                "partnerId": "2",
                "fund": "1",
                "exthrs": "1",
                "output": "json",
            },
        )
        found = parse_cnbc_quotes(payload)
        if required not in found:
            raise RuntimeError(f"CNBC returned no {required} quote")
        return found

    async def daily(self) -> list[dict]:
        return await self.cached("daily", 900, self._daily)

    def _clean(self, key: str, bars: list[dict]) -> list[dict]:
        clean, report = sanitize_bars(bars)
        self.data_notes[key] = report
        if report["repaired"] or report["dropped"]:
            log.warning("%s: repaired %d bars, dropped %d", key, len(report["repaired"]), len(report["dropped"]))
        return clean

    async def history(self, symbol: str, asset: str = "stocks") -> list[dict]:
        return await self.cached(f"hist:{symbol}:{asset}", 900, lambda: self._history(symbol, asset))

    async def _history(self, symbol: str, asset: str) -> list[dict]:
        today = date.today().isoformat()
        payload = await self._json(
            f"https://api.nasdaq.com/api/quote/{symbol}/historical",
            headers={"User-Agent": BROWSER, "Accept": "application/json", "Referer": "https://www.nasdaq.com/"},
            params={"assetclass": asset, "fromdate": "2014-01-01", "todate": today, "limit": "99999"},
        )
        bars = self._clean(f"hist:{symbol}:{asset}", parse_nasdaq_history(payload))
        if len(bars) < 80:
            raise RuntimeError(f"Nasdaq history for {symbol} is too short ({len(bars)} bars)")
        log.info("history %s bars=%s", symbol, len(bars))
        return bars

    async def _daily(self) -> list[dict]:
        today = date.today().isoformat()
        payload = await self._json(
            "https://api.nasdaq.com/api/quote/MSTR/historical",
            headers={"User-Agent": BROWSER, "Accept": "application/json", "Referer": "https://www.nasdaq.com/"},
            params={"assetclass": "stocks", "fromdate": "2014-01-01", "todate": today, "limit": "99999"},
        )
        bars = self._clean("daily", parse_nasdaq_history(payload))
        if len(bars) < 80:
            raise RuntimeError(f"Nasdaq history is too short ({len(bars)} bars)")
        return bars

    async def btc(self) -> list[tuple[str, float]]:
        return await self.cached("btc", 900, self._btc)

    async def _btc(self) -> list[tuple[str, float]]:
        url = "https://api.binance.com/api/v3/klines"
        first = await self._json(url, params={"symbol": "BTCUSDT", "interval": "1d", "limit": 1000})
        if not first:
            raise RuntimeError("Binance returned no bitcoin candles")
        end = int(first[0][0]) - 1
        second = await self._json(url, params={"symbol": "BTCUSDT", "interval": "1d", "limit": 1000, "endTime": end})
        pairs = parse_binance_klines(list(second) + list(first))
        if len(pairs) < 80:
            raise RuntimeError("bitcoin history is too short")
        return pairs

    async def macro(self) -> dict[str, list[tuple[str, float]]]:
        return await self.cached("macro", 900, self._macro)

    async def _macro_period(self, symbol: str, period: str) -> list[tuple[str, float]]:
        url = f"https://ts-api.cnbc.com/harmony/app/charts/{period}.json?symbol={quote(symbol, safe='.')}"
        try:
            payload = await self._json(url)
        except Exception:
            log.warning("macro chart failed for %s %s", symbol, period, exc_info=True)
            return []
        daily = [b for b in parse_cnbc_chart(payload) if isinstance(b["time"], str)]
        return [(b["date"], b["close"]) for b in daily]

    async def _macro_symbol(self, symbol: str) -> list[tuple[str, float]]:
        for period in ("6M", "1Y"):
            pairs = await self._macro_period(symbol, period)
            daily = [{"date": d} for d, _ in pairs]
            if _daily_enough(daily):
                return pairs
        return []

    async def macro_longest(self, symbol: str, periods: tuple[str, ...]) -> list[tuple[str, float]]:
        found = await asyncio.gather(*(self._macro_period(symbol, period) for period in periods))
        return max(found, key=len, default=[])

    async def tsla_market(self) -> dict[str, list[tuple[str, float]]]:
        return await self.cached("tsla-market", 900, self._tsla_market)

    async def _tsla_market(self) -> dict[str, list[tuple[str, float]]]:
        qqq_bars, vix, dxy, coarse, fine = await asyncio.gather(
            self.history("QQQ", "etf"),
            self.macro_longest(".VIX", ("10Y", "5Y", "1Y")),
            self.macro_longest(".DXY", ("10Y", "5Y", "1Y")),
            self.macro_longest("US10Y", ("10Y", "5Y")),
            self.macro_longest("US10Y", ("1Y",)),
        )
        merged = {day: value for day, value in coarse}
        merged.update({day: value for day, value in fine})
        yld = sorted(merged.items())
        return {
            "qqq": [(bar["date"], bar["close"]) for bar in qqq_bars],
            "vix": vix,
            "dxy": dxy,
            "us10y": yld,
        }

    async def _macro(self) -> dict[str, list[tuple[str, float]]]:
        names = {"vix": ".VIX", "dxy": ".DXY", "us10y": "US10Y"}
        loaded = await asyncio.gather(*(self._macro_symbol(symbol) for symbol in names.values()))
        out = {}
        for key, pairs in zip(names, loaded):
            out[key] = pairs
            log.info("macro %s bars=%s", key, len(pairs))
        try:
            qqq = await self.history("QQQ", "etf")
            out["qqq"] = [(b["date"], b["close"]) for b in qqq]
        except Exception:
            out["qqq"] = []
        return out

    async def analyst(self):
        return await self.analyst_for("MSTR")

    async def analyst_for(self, symbol: str):
        key = "analyst" if symbol == "MSTR" else f"analyst:{symbol}"
        return await self.cached(key, 6 * 3600, lambda: self._analyst_symbol(symbol))

    async def _analyst(self):
        return await self._analyst_symbol("MSTR")

    async def _analyst_symbol(self, symbol: str):
        payload = await self._json(
            f"https://api.nasdaq.com/api/analyst/{symbol}/targetprice",
            headers={"User-Agent": BROWSER, "Accept": "application/json", "Referer": "https://www.nasdaq.com/"},
        )
        return parse_analyst(payload)

    async def earnings(self):
        return await self.earnings_for("MSTR")

    async def earnings_for(self, symbol: str):
        key = "earnings" if symbol == "MSTR" else f"earnings:{symbol}"
        return await self.cached(key, 6 * 3600, lambda: self._earnings_symbol(symbol))

    async def _earnings(self):
        return await self._earnings_symbol("MSTR")

    async def _earnings_symbol(self, symbol: str):
        payload = await self._json(
            f"https://api.nasdaq.com/api/company/{symbol}/earnings-surprise",
            headers={"User-Agent": BROWSER, "Accept": "application/json", "Referer": "https://www.nasdaq.com/"},
        )
        return parse_earnings(payload)

    async def intraday(self, period: str, symbol: str = "MSTR") -> list[dict]:
        return await self.cached(f"intra:{symbol}:{period}", 20, lambda: self._intraday(period, symbol))

    async def _intraday(self, period: str, symbol: str = "MSTR") -> list[dict]:
        url = f"https://ts-api.cnbc.com/harmony/app/charts/{period}.json?symbol={symbol}"
        payload = await self._json(url)
        bars = [b for b in parse_cnbc_chart(payload) if isinstance(b["time"], int)]
        if period == "1D" and bars:
            last_day = bars[-1]["date"]
            same = [b for b in bars if b["date"] == last_day]
            if len(same) >= 10:
                bars = same
        if len(bars) < 2:
            raise RuntimeError(f"no intraday bars for {period}")
        return bars

    async def filings(self) -> dict:
        return await self.filings_for(CIK)

    async def filings_for(self, cik: str) -> dict:
        key = "sec" if cik == CIK else f"sec:{cik}"
        return await self.cached(key, 600, lambda: self._filings_cik(cik))

    async def _filings(self) -> dict:
        return await self._filings_cik(CIK)

    async def _filings_cik(self, cik: str) -> dict:
        payload = await self._json(
            f"https://data.sec.gov/submissions/CIK{cik}.json",
            headers={"User-Agent": SEC_UA, "Accept": "application/json"},
        )
        recent = payload["filings"]["recent"]
        rows = []
        count = len(recent["form"])
        for i in range(count):
            rows.append({
                "form": recent["form"][i],
                "filingDate": recent["filingDate"][i],
                "accessionNumber": recent["accessionNumber"][i],
                "primaryDocument": recent["primaryDocument"][i],
                "primaryDocDescription": recent["primaryDocDescription"][i],
                "items": (recent.get("items") or [""] * count)[i],
                "accepted": (recent.get("acceptanceDateTime") or [""] * count)[i],
            })
        return {"cik": payload.get("cik") or cik, "name": payload.get("name"), "rows": rows}

    async def sec_json(self, url: str):
        return await self._json(url, headers={"User-Agent": SEC_UA, "Accept": "application/json"})

    async def sec_text(self, url: str):
        return await self._text(url, headers={"User-Agent": SEC_UA})

    async def tesla_quarters(self):
        from .tesla_quarters import fetch
        return await self.cached("tesla-quarters", 6 * 3600, lambda: fetch(self))

    async def earnings_date(self, symbol: str):
        return await self.cached(f"earnings-date:{symbol}", 6 * 3600, lambda: self._earnings_date(symbol))

    async def _earnings_date(self, symbol: str):
        payload = await self._json(
            f"https://api.nasdaq.com/api/analyst/{symbol}/earnings-date",
            headers={"User-Agent": BROWSER, "Accept": "application/json", "Referer": "https://www.nasdaq.com/"},
        )
        return parse_earnings_date(payload)

    async def treasury(self) -> dict | None:
        return await self.cached("treasury", 600, self._treasury)

    async def _treasury(self) -> dict | None:
        filings, gecko = await asyncio.gather(self.filings(), self._gecko_soft())
        parsed = None
        for row in [r for r in filings["rows"] if r["form"] in {"8-K", "8-K/A"}][:6]:
            url = filing_url(filings["cik"], row["accessionNumber"], row["primaryDocument"])

            async def pull(url=url):
                return await self._text(url, headers={"User-Agent": SEC_UA, "Accept": "text/html"})

            try:
                html = await self.cached(f"8k:{row['accessionNumber']}", 3600, pull)
            except Exception:
                log.warning("8-K fetch failed %s", row["accessionNumber"], exc_info=True)
                continue
            parsed = parse_8k_text(html if isinstance(html, str) else html_to_text(str(html)))
            if parsed:
                parsed["accession"] = row["accessionNumber"]
                parsed["filing_url"] = url
                parsed["filed"] = row["filingDate"]
                break
        if parsed and gecko:
            parsed["coingecko_mnav"] = gecko.get("coingecko_mnav")
            parsed["coingecko_btc_per_share"] = gecko.get("coingecko_btc_per_share")
            return parsed
        if parsed:
            return parsed
        if gecko:
            gecko["source"] = "CoinGecko"
            return gecko
        return None

    async def _gecko_soft(self):
        try:
            return await self.cached("gecko", 600, self._gecko)
        except Exception:
            log.warning("coingecko treasury failed", exc_info=True)
            return None

    async def _gecko(self):
        payload = await self._json("https://api.coingecko.com/api/v3/public_treasury/strategy")
        parsed = parse_coingecko_treasury(payload)
        if not parsed:
            raise RuntimeError("CoinGecko treasury payload had no bitcoin")
        return parsed

    async def news(self, treasury: dict | None) -> list[dict]:
        # Treasury is part of the cache key only through the closure of this call.
        # Headlines themselves are cached; the filing line is added after.
        items = await self.cached("rss", 90, self._rss)
        filings = await self.filings()
        return _merge_news(list(items), filings, treasury)

    async def news_for(self, desk) -> list[dict]:
        """News for a desk. ``desk`` is a Desk or, for older callers, the string 'mstr' / 'tsla'."""
        kind = getattr(desk, "kind", desk)
        if kind == "mstr" or (kind not in ("tsla", "generic")):
            treasury = None
            try:
                treasury = await self.treasury()
            except Exception:
                treasury = None
            return await self.news(treasury if isinstance(treasury, dict) else None)
        if kind == "tsla":
            items = await self.cached("rss:tsla", 90, self._rss_tsla)
            filings = await self.filings_for(TSLA_CIK)
            return _merge_news(list(items), filings, None)
        symbol, name = desk.symbol, desk.name
        items = await self.cached(f"rss:{symbol}", 90, lambda: self._rss_symbol(symbol, name))
        if getattr(desk, "cik", None):
            try:
                return _merge_news(list(items), await self.filings_for(desk.cik), None)
            except Exception:
                log.warning("filings for %s unavailable", symbol, exc_info=True)
        return list(items)

    async def _rss_symbol(self, symbol: str, name: str) -> list[dict]:
        label = name if name and name.upper() != symbol else symbol
        queries = [f'"{label}" OR {symbol} stock', f'"{label}" (earnings OR guidance OR "price target" OR downgrade OR upgrade)']
        texts = await asyncio.gather(*(
            self._text(
                "https://news.google.com/rss/search?q=" + quote(q) + "&hl=en-US&gl=US&ceid=US:en",
                headers={"User-Agent": BROWSER, "Accept": "application/rss+xml"},
            )
            for q in queries
        ), return_exceptions=True)
        items = []
        for text in texts:
            if isinstance(text, str):
                items.extend(parse_rss(text))
        return items

    async def cik_for(self, symbol: str) -> str | None:
        """SEC central index key for a ticker (cached a day); None if the SEC does not list it."""
        table = await self.cached("sec-tickers", 24 * 3600, self._sec_tickers)
        return table.get(symbol.upper())

    async def _sec_tickers(self) -> dict[str, str]:
        payload = await self._json("https://www.sec.gov/files/company_tickers.json",
                                   headers={"User-Agent": SEC_UA, "Accept": "application/json"})
        return {row["ticker"].upper(): f"{int(row['cik_str']):010d}" for row in payload.values()}

    async def probe_symbol(self, symbol: str) -> dict:
        """Validate a ticker for the watchlist: find its Nasdaq asset class, name and CIK. Raises ValueError if unknown."""
        last = None
        for asset in ("stocks", "etf"):
            try:
                bars = await self._history(symbol, asset)
            except Exception as exc:   # an unknown symbol is a normal outcome here, not an error to log loudly
                last = exc
                continue
            quotes = await self._quotes_symbols(f"{symbol}|QQQ", symbol)
            cik = None
            try:
                cik = await self.cik_for(symbol)
            except Exception:
                pass
            return {"symbol": symbol, "asset": asset, "name": quotes[symbol].get("name") or symbol, "bars": len(bars), "cik": cik}
        raise ValueError(f"Couldn't find daily history for {symbol}. Check the ticker.") from last

    async def _rss_tsla(self) -> list[dict]:
        queries = [
            'TSLA OR Tesla OR "Elon Musk"',
            'Tesla (deliveries OR earnings OR robotaxi OR Cybertruck OR "price target")',
        ]
        texts = await asyncio.gather(*(
            self._text(
                "https://news.google.com/rss/search?q=" + quote(q) + "&hl=en-US&gl=US&ceid=US:en",
                headers={"User-Agent": BROWSER, "Accept": "application/rss+xml"},
            )
            for q in queries
        ))
        items = []
        for text in texts:
            items.extend(parse_rss(text))
        return items

    async def _rss(self) -> list[dict]:
        queries = [
            'MSTR OR MicroStrategy OR "Strategy Inc" OR "Michael Saylor"',
            '"Strategy Inc" (bitcoin OR offering OR earnings OR "price target")',
        ]
        texts = await asyncio.gather(*(
            self._text(
                "https://news.google.com/rss/search?q=" + quote(q) + "&hl=en-US&gl=US&ceid=US:en",
                headers={"User-Agent": BROWSER, "Accept": "application/rss+xml, application/xml, text/xml"},
            )
            for q in queries
        ))
        items = []
        for text in texts:
            items.extend(parse_rss(text))
        return items


def _daily_enough(bars: list[dict]) -> bool:
    days = [b["date"] for b in bars]
    if len(days) < 180:
        return False
    gaps = []
    for i in range(1, len(days)):
        gaps.append((date.fromisoformat(days[i]) - date.fromisoformat(days[i - 1])).days)
    gaps.sort()
    return gaps[len(gaps) // 2] <= 4


def treasury_headline(treasury: dict) -> str:
    total = f"{treasury['btc']:,.0f}"
    as_of = treasury.get("as_of")
    lead = f"Strategy 8-K: holdings {total} BTC"
    if as_of:
        lead += f" as of {as_of}"
    bits = [lead]
    if treasury.get("period_btc") and treasury.get("period_avg"):
        bits.append(f"bought {treasury['period_btc']:,.0f} at ${treasury['period_avg']:,.0f}")
    if treasury.get("usd_reserve") is not None and treasury.get("usd_cash") is not None:
        bits.append(
            f"USD reserve ${treasury['usd_reserve']/1e9:.2f}B, USD cash ${treasury['usd_cash']/1e9:.2f}B"
        )
    return ". ".join(bits)


def _merge_news(rss_items: list[dict], filings: dict, treasury: dict | None) -> list[dict]:
    items = list(rss_items)
    cutoff = (date.today() - timedelta(days=30)).isoformat()
    forms = filings["rows"]
    n4 = sum(1 for row in forms if row["form"] == "4" and row["filingDate"] >= cutoff)
    n144 = sum(1 for row in forms if row["form"] == "144" and row["filingDate"] >= cutoff)
    rich_acc = (treasury or {}).get("accession")
    kept = 0
    for row in forms:
        if row["form"] not in KEEP_FORMS:
            continue
        if kept >= 24:
            break
        kept += 1
        url = filing_url(filings["cik"], row["accessionNumber"], row["primaryDocument"])
        if rich_acc and row["accessionNumber"] == rich_acc and treasury and treasury.get("btc"):
            title = treasury_headline(treasury)
            tags = ["treasury", "capital"]
        else:
            title = f"SEC {row['form']} filed {row['filingDate']}"
            tags = list(FORM_TAGS.get(row["form"], ["markets"]))
        items.append({
            "title": title,
            "url": url,
            "source": "SEC",
            "published": f"{row['filingDate']}T20:00:00+00:00",
            "tags": tags,
            "tone": "neutral",
            "kind": "filing",
        })
    if n4 or n144:
        latest = next((row["filingDate"] for row in forms if row["form"] in {"4", "144"}), date.today().isoformat())
        title = f"SEC tape: {n4} Form 4 insider filings and {n144} Form 144 notices in the last 30 days."
        tags, tone = classify_headline(title)
        items.append({
            "title": title,
            "url": "https://www.sec.gov/edgar/browse/?CIK=" + str(int(filings.get("cik") or CIK)),
            "source": "SEC",
            "published": f"{latest}T20:30:00+00:00",
            "tags": ["capital"],
            "tone": tone,
            "kind": "filing",
        })
    return _dedupe(items)


def _dedupe(items: list[dict], limit: int = 70, pin_filings: int = 8) -> list[dict]:
    """Newest headlines, with a few SEC filings kept even when the tape is crowded."""
    seen = set()
    ordered = []
    for item in sorted(items, key=lambda row: row.get("published") or "", reverse=True):
        key = "".join(ch for ch in item["title"].lower() if ch.isalnum())[:160]
        if not key or key in seen:
            continue
        seen.add(key)
        item = dict(item)
        item["id"] = key[:32]
        ordered.append(item)
    pinned = [item for item in ordered if item.get("kind") == "filing"][:pin_filings]
    pinned_ids = {item["id"] for item in pinned}
    rest = [item for item in ordered if item["id"] not in pinned_ids]
    chosen = rest[: max(0, limit - len(pinned))] + pinned
    chosen.sort(key=lambda row: row.get("published") or "", reverse=True)
    return chosen

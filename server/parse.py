"""Turn raw feed payloads into plain numbers. No network here."""

from __future__ import annotations

import re
import math
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

_TAG_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("treasury", ("bitcoin", "btc", "holdings", "saylor", "treasury")),
    ("capital", ("offering", "atm", "convertible", "preferred", "strc", "strk", "strf", "strd", "repurchase", "dilution", "prospectus", "shares")),
    ("earnings", ("earnings", "revenue", "quarter", "eps", "guidance")),
    ("analyst", ("price target", "upgrade", "downgrade", "overweight", "initiates", "analyst")),
    ("policy", ("regulator", "lawsuit", "probe", "investigation", "sec")),
    ("macro", ("fed", "yield", "inflation", "nasdaq", "rates", "dollar", "etf")),
]

_POS = {
    "surge", "surges", "surged", "soar", "soars", "soared", "rally", "rallies", "rallied",
    "jump", "jumps", "jumped", "beat", "beats", "upgrade", "upgrades", "upgraded",
    "outperform", "approved", "approval", "repurchase", "buyback", "buybacks",
    "profit", "profits", "raised", "raises",
}
_NEG = {
    "fall", "falls", "fell", "plunge", "plunges", "plunged", "selloff", "downgrade",
    "downgraded", "miss", "misses", "missed", "loss", "losses", "lawsuit", "probe",
    "dilution", "cut", "cuts", "weak", "crash", "decline", "declines", "investigation",
    "default", "halt", "slump", "sinks", "sink", "tumble", "tumbles", "recall",
    "recalls", "layoff", "layoffs", "delay", "delays", "fraud", "warning", "warns",
    "subpoena", "disappointing", "disappointed",
}
_ON_TOPIC = {
    "mstr": re.compile(r"microstrategy|saylor|strategy inc|\bmstr\b|\bstrategy\b", re.I),
    "tsla": re.compile(r"tesla|\btsla\b|musk|cybertruck|robotaxi", re.I),
}


def parse_compact(raw) -> float | None:
    if raw is None:
        return None
    s = str(raw).strip().replace("$", "").replace(",", "").replace("%", "")
    if not s or s.upper() in {"N/A", "NA", "NONE", "--", "UNCH"}:
        return None
    mult = 1.0
    suffix = s[-1].upper()
    if suffix in {"T", "B", "M", "K"} and len(s) > 1:
        mult = {"T": 1e12, "B": 1e9, "M": 1e6, "K": 1e3}[suffix]
        s = s[:-1]
    try:
        value = float(s) * mult
        return value if math.isfinite(value) else None
    except ValueError:
        return None


def parse_percent(raw) -> float | None:
    """'-1.57%' -> -0.0157."""
    n = parse_compact(raw)
    if n is None:
        return None
    return n / 100.0


def _money(raw) -> float | None:
    return parse_compact(raw)


def parse_nasdaq_history(payload: dict) -> list[dict]:
    table = ((payload or {}).get("data") or {}).get("tradesTable") or {}
    rows = table.get("rows") or []
    out = []
    for row in reversed(rows):
        close = _money(row.get("close"))
        high = _money(row.get("high"))
        low = _money(row.get("low"))
        open_ = _money(row.get("open"))
        if None in (close, high, low, open_) or min(close, high, low, open_) <= 0:
            continue
        try:
            day = datetime.strptime(row["date"], "%m/%d/%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        out.append({
            "date": day,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": _money(row.get("volume")) or 0.0,
        })
    dedup = {}
    for bar in out:
        dedup[bar["date"]] = bar
    return [dedup[k] for k in sorted(dedup)]


def parse_cnbc_chart(payload: dict) -> list[dict]:
    bars_in = ((payload or {}).get("barData") or {}).get("priceBars") or []
    out = []
    for bar in bars_in:
        stamp = str(bar.get("tradeTime") or "")
        try:
            o, h, l, c = (float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"]))
        except (KeyError, TypeError, ValueError):
            continue
        if min(o, h, l, c) <= 0:
            continue
        vol = float(bar.get("volume") or 0)
        if len(stamp) >= 14 and not stamp.endswith("000000"):
            dt = datetime.strptime(stamp[:14], "%Y%m%d%H%M%S").replace(tzinfo=ET)
            out.append({
                "time": int(dt.timestamp()),
                "date": dt.date().isoformat(),
                "open": o, "high": h, "low": l, "close": c, "volume": vol,
            })
        elif len(stamp) >= 8:
            day = f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}"
            out.append({
                "time": day, "date": day,
                "open": o, "high": h, "low": l, "close": c, "volume": vol,
            })
    return out


def parse_binance_klines(rows: list, now: datetime | None = None) -> list[tuple[str, float]]:
    """Conservative daily fallback: key by availability date, not opening date.

    The UTC candle opening on D completes at D+1 00:00 UTC. It must not be
    attached to the US stock close on D, which occurs earlier. This avoids
    look-ahead, but is deliberately a lagged factor, not a synchronized beta.
    """
    now = now or datetime.now(timezone.utc)
    out = []
    for row in rows:
        try:
            ms = int(row[6]) + 1
            close = float(row[4])
        except (TypeError, ValueError, IndexError):
            continue
        if not math.isfinite(close) or close <= 0 or ms > now.timestamp()*1000:
            continue
        day = datetime.fromtimestamp(ms / 1000, tz=ZoneInfo("UTC")).date().isoformat()
        out.append((day, close))
    dedup = {d: c for d, c in out}
    return sorted(dedup.items())


def parse_cnbc_quotes(payload: dict) -> dict[str, dict]:
    quotes = ((payload or {}).get("FormattedQuoteResult") or {}).get("FormattedQuote") or []
    found = {}
    for quote in quotes:
        symbol = quote.get("symbol")
        if not symbol:
            continue
        last = parse_compact(quote.get("last"))
        if last is None:
            continue
        ext = quote.get("ExtendedMktQuote") or {}
        ext_last = parse_compact(ext.get("last")) if isinstance(ext, dict) else None
        session = quote.get("curmktstatus") or "UNKNOWN"
        mark = last
        if ext_last and session in {"POST_MKT", "PRE_MKT"}:
            mark = ext_last
        change_pct = parse_percent(quote.get("change_pct"))
        # Yields are quoted as a percent level ("5.236%"), not a price.
        if symbol == "US10Y" and isinstance(quote.get("last"), str) and "%" in quote["last"]:
            last = parse_compact(quote["last"])
            mark = last
        found[symbol] = {
            "symbol": symbol,
            "name": quote.get("name") or quote.get("shortName") or symbol,
            "last": last,
            "mark": mark,
            "change": parse_compact(quote.get("change")),
            "change_pct": change_pct,
            "session": session,
            "as_of": quote.get("last_timedate") or quote.get("last_time"),
            "open": parse_compact(quote.get("open")),
            "high": parse_compact(quote.get("high")),
            "low": parse_compact(quote.get("low")),
            "prev_close": parse_compact(quote.get("previous_day_closing")),
            "volume": parse_compact(quote.get("volume")),
            "shares": parse_compact(quote.get("sharesout")),
            "market_cap": parse_compact(quote.get("mktcapView")),
            "equity_beta": parse_compact(quote.get("beta")),
            "extended": None if not (isinstance(ext, dict) and ext_last) else {
                "last": ext_last,
                "change": parse_compact(ext.get("change")),
                "change_pct": parse_percent(ext.get("change_pct")),
                "as_of": ext.get("last_timedate"),
                "volume": parse_compact(ext.get("volume")),
            },
        }
    return found


_ROW = re.compile(
    r"Aggregate BTC Holdings\s+Aggregate Purchase Price\s*\(in billions\)\s*(?:\(\d\)\s*)?"
    r"Average Purchase Price\s*(?:\(\d\)\s*)?"
    r"([\d,]+)\s+\$\s*([\d,.]+)\s+\$\s*([\d,]+)\s+"
    r"([\d,]+)\s+\$\s*([\d,.]+)\s+\$\s*([\d,]+)",
    re.I,
)
_ASOF = re.compile(r"As of ([A-Za-z]+ \d{1,2}, \d{4})\s+BTC Purchased", re.I)
_USD = re.compile(
    r"balances of the USD Reserve and USD Cash were \$([\d,.]+) billion and \$([\d,.]+) billion",
    re.I,
)
_USD_ASOF = re.compile(r"As of ([A-Za-z]+ \d{1,2}, \d{4}), the balances of the USD Reserve", re.I)


def html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<script[\s\S]*?</script>", " ", html)
    text = re.sub(r"(?is)<style[\s\S]*?</style>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&nbsp;", " ").replace("&#160;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


def _date_phrase(phrase: str | None) -> str | None:
    if not phrase:
        return None
    try:
        return datetime.strptime(phrase, "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def parse_8k_text(html: str) -> dict | None:
    text = html_to_text(html)
    match = _ROW.search(text)
    if not match:
        return None
    period_btc = parse_compact(match.group(1))
    period_cost_m = parse_compact(match.group(2))
    period_avg = parse_compact(match.group(3))
    total_btc = parse_compact(match.group(4))
    total_cost_b = parse_compact(match.group(5))
    avg_cost = parse_compact(match.group(6))
    if None in (total_btc, avg_cost, total_cost_b):
        return None
    if not (100_000 <= total_btc <= 2_000_000):
        return None
    if not (1_000 <= avg_cost <= 500_000):
        return None
    if not (1 <= total_cost_b <= 500):
        return None
    usd = _USD.search(text)
    reserve = parse_compact(usd.group(1)) * 1e9 if usd else None
    cash = parse_compact(usd.group(2)) * 1e9 if usd else None
    as_of = _date_phrase(_ASOF.search(text).group(1) if _ASOF.search(text) else None)
    usd_as_of = _date_phrase(_USD_ASOF.search(text).group(1) if _USD_ASOF.search(text) else None)
    return {
        "as_of": as_of or usd_as_of,
        "period_btc": period_btc,
        "period_cost_usd": None if period_cost_m is None else period_cost_m * 1e6,
        "period_avg": period_avg,
        "btc": total_btc,
        "cost_usd": total_cost_b * 1e9,
        "avg_cost": avg_cost,
        "usd_reserve": reserve,
        "usd_cash": cash,
        "source": "SEC 8-K",
    }


def parse_coingecko_treasury(payload: dict) -> dict | None:
    holdings = (payload or {}).get("holdings") or []
    btc = next((h for h in holdings if h.get("coin_id") == "bitcoin"), None)
    if not btc or not btc.get("amount"):
        return None
    return {
        "btc": float(btc["amount"]),
        "cost_usd": btc.get("total_entry_value_usd"),
        "avg_cost": btc.get("average_entry_value_usd"),
        "coingecko_mnav": payload.get("m_nav"),
        "coingecko_btc_per_share": btc.get("amount_per_share"),
        "source": "CoinGecko",
    }


def parse_analyst(payload: dict) -> dict | None:
    data = (payload or {}).get("data") or {}
    overview = data.get("consensusOverview") or {}
    mean = overview.get("priceTarget")
    if mean is None:
        return None
    history = []
    for row in data.get("historicalConsensus") or []:
        z = row.get("z") or {}
        target = row.get("y")
        raw_date = z.get("date")
        if target is None or not raw_date:
            continue
        try:
            day = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        history.append({
            "date": day,
            "target": float(target),
            "buy": z.get("buy"),
            "hold": z.get("hold"),
            "sell": z.get("sell"),
        })
    history.sort(key=lambda r: r["date"])
    return {
        "mean": float(mean),
        "low": overview.get("lowPriceTarget"),
        "high": overview.get("highPriceTarget"),
        "buy": overview.get("buy"),
        "hold": overview.get("hold"),
        "sell": overview.get("sell"),
        "history": history,
        "source": "Nasdaq",
    }


def parse_earnings(payload: dict) -> dict | None:
    rows = (((payload or {}).get("data") or {}).get("earningsSurpriseTable") or {}).get("rows") or []
    if not rows:
        return None
    row = rows[0]
    eps = parse_compact(row.get("eps"))
    consensus = parse_compact(row.get("consensusForecast"))
    surprise = parse_compact(row.get("percentageSurprise"))
    if eps is None:
        return None
    history = []
    for r in rows:
        try:
            reported = datetime.strptime(r.get("dateReported") or "", "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        e, c, sp = parse_compact(r.get("eps")), parse_compact(r.get("consensusForecast")), parse_compact(r.get("percentageSurprise"))
        history.append({"fiscal": r.get("fiscalQtrEnd"), "reported": reported, "eps": e, "consensus": c,
                        "surprise_pct": None if sp is None else sp / 100.0})
    return {
        "fiscal": row.get("fiscalQtrEnd"),
        "reported": row.get("dateReported"),
        "eps": eps,
        "consensus": consensus,
        "surprise_pct": None if surprise is None else surprise / 100.0,
        "history": history,
    }


def parse_earnings_date(payload: dict) -> dict | None:
    """Next earnings date from Nasdaq (Zacks). Flagged estimated when the vendor says it is algorithmic."""
    text = (((payload or {}).get("data") or {}).get("reportText")) or ""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if not m:
        return None
    eps = re.search(r"consensus EPS forecast for the quarter is \$(-?\d+(?:\.\d+)?)", text)
    return {"date": f"{int(m.group(3)):04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}",
            "estimated": "estimated" in text.lower(),
            "consensus_eps": float(eps.group(1)) if eps else None}


def headline_score(title: str) -> float | None:
    """Finance-word tone of one headline, from -1 to 1. None means no tone words."""
    lowered = title.lower()
    tokens = set(re.findall(r"[a-z0-9']+", lowered))
    pos = len(tokens & _POS)
    neg = len(tokens & _NEG)
    if "price target" in lowered and ({"cut", "cuts", "lower", "lowers"} & tokens):
        neg += 1
    if "price target" in lowered and ({"raise", "raises", "raised"} & tokens):
        pos += 1
    if pos + neg == 0:
        return None
    return (pos - neg) / (pos + neg + 1)


def classify_headline(title: str) -> tuple[list[str], str]:
    lowered = title.lower()
    tags = []
    for tag, words in _TAG_RULES:
        if any(word in lowered for word in words):
            tags.append(tag)
    if not tags:
        tags = ["markets"]
    score = headline_score(title)
    if score is not None and score > 0.2:
        tone = "positive"
    elif score is not None and score < -0.2:
        tone = "negative"
    else:
        tone = "neutral"
    return tags, tone


def tape_sentiment(items: list[dict], desk: str, today: date | None = None, pattern=None) -> dict:
    """Tone of on-topic headlines that carry a finance word. Today when the day has 3, otherwise the last 7 days."""
    pattern = pattern or _ON_TOPIC.get(desk) or _ON_TOPIC["mstr"]
    today = today or datetime.now(ET).date()
    week = today - timedelta(days=6)
    week_scores: list[float] = []
    day_scores: list[float] = []
    for item in items:
        if item.get("kind") == "filing":
            continue
        title = item.get("title") or ""
        if not pattern.search(title):
            continue
        published = item.get("published") or ""
        try:
            day = datetime.fromisoformat(published).astimezone(ET).date()
        except (TypeError, ValueError):
            continue
        if day < week or day > today:
            continue
        value = headline_score(title)
        week_scores.append(value)
        if day == today:
            day_scores.append(value)
    def spoken(scores: list[float]) -> list[float]:
        return [value for value in scores if value is not None]

    day_spoken = spoken(day_scores)
    week_spoken = spoken(week_scores)
    use_today = len(day_spoken) >= 3
    use = day_spoken if use_today else week_spoken
    scanned = len(day_scores) if use_today else len(week_scores)
    window = "today" if use_today else "the last 7 days"
    if len(use) < 3:
        return {
            "score": None,
            "n": len(use),
            "today": len(day_spoken),
            "window": window,
            "label": "Thin",
            "note": "Fewer than 3 headlines with a finance tone word in the last 7 days, so there is no tone to read.",
        }
    score = sum(use) / len(use)
    if score >= 0.08:
        label = "Positive"
    elif score <= -0.08:
        label = "Negative"
    else:
        label = "Mixed"
    return {
        "score": round(score, 4),
        "n": len(use),
        "today": len(day_spoken),
        "window": window,
        "label": label,
        "note": (
            f"{len(use)} of {scanned} on-topic headlines from {window} carry a tone word. "
            "This is descriptive word tone, not a tested predictor of future returns. "
            "It is excluded from price estimates and swing signals."
        ),
    }


def parse_rss(xml_text: str) -> list[dict]:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items = []
    for node in root.findall(".//item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        source = (node.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -(len(source) + 3)].strip()
        elif " - " in title and not source:
            title, source = title.rsplit(" - ", 1)
            title, source = title.strip(), source.strip()
        published = node.findtext("pubDate") or ""
        try:
            when = parsedate_to_datetime(published).isoformat()
        except (TypeError, ValueError, IndexError):
            when = None
        if not title or not when:
            continue
        tags, tone = classify_headline(title)
        items.append({
            "title": title,
            "url": link,
            "source": source or "News",
            "published": when,
            "tags": tags,
            "tone": tone,
            "kind": "news",
        })
    return items


def filing_url(cik: str, accession: str, document: str | None) -> str:
    cik_n = str(int(cik))
    acc = accession.replace("-", "")
    if document:
        return f"https://www.sec.gov/Archives/edgar/data/{cik_n}/{acc}/{document}"
    return f"https://www.sec.gov/Archives/edgar/data/{cik_n}/{acc}/{accession}-index.html"


def topic_pattern(symbol: str, name: str):
    """Regex for headlines that are about a given stock: its ticker, or the first words of its name."""
    words = [w for w in re.split(r"[^A-Za-z0-9&]+", name or "") if w and w.lower() not in {"inc", "corp", "corporation", "co", "ltd", "plc", "the", "company", "holdings", "group", "class", "common", "stock"}]
    parts = [rf"\b{re.escape(symbol)}\b"]
    if words:
        parts.append(re.escape(" ".join(words[:2])))
    return re.compile("|".join(parts), re.I)

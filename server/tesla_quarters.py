"""Tesla's quarterly business trend, straight from SEC filings.

* Financials: XBRL "company facts" (revenue, gross profit, operating income, net income) with their
  filing dates. Q4 is never filed on its own, so it is derived as full year minus Q1-Q3.
* Deliveries, production and storage: the delivery release Tesla furnishes as an 8-K exhibit in the
  first days after each quarter ends. That same release announces the earnings date.
Nothing is estimated except where labelled; a quarter missing a source simply shows a gap.
"""
import asyncio
import re
from datetime import date, datetime, timedelta

from .parse import html_to_text

TSLA_CIK = "0001318605"
CIK_INT = "1318605"
WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_release_cache: dict[str, dict | None] = {}


def parse_delivery_release(text: str) -> dict | None:
    head = text[:400]
    if not re.search(r"Production\s*(,|&#38;|&|and)\s*Deliveries|Deliveries\s*(,|&#38;|&|and)\s*Deployments", head, re.I):
        return None
    m = re.search(r"(First|Second|Third|Fourth)\s+Quarter\s+(?:of\s+)?(\d{4})", head, re.I)
    if not m:
        return None
    total = re.search(r"Total\s+([\d,]{5,})\s+([\d,]{5,})", text)
    if not total:
        return None
    gwh = re.search(r"deployed\s+([\d.]+)\s*GWh", text, re.I)
    when = re.search(r"financial results for the \w+ quarter of \d{4} after market close on \w+day,\s+(\w+ \d{1,2}, \d{4})", text, re.I)
    earnings = None
    if when:
        try:
            earnings = datetime.strptime(when.group(1), "%B %d, %Y").date().isoformat()
        except ValueError:
            pass
    return {"quarter": f"{int(m.group(2))}Q{WORDS[m.group(1).lower()]}",
            "production": int(total.group(1).replace(",", "")),
            "deliveries": int(total.group(2).replace(",", "")),
            "storage_gwh": float(gwh.group(1)) if gwh else None, "earnings_date": earnings}


def _facts(us: dict, name: str) -> dict:
    """{(year, quarter): (value, filed)} with Q4 derived as FY minus Q1..Q3."""
    rows = (us.get(name) or {}).get("units", {}).get("USD", [])
    q, fy = {}, {}
    for x in rows:
        if x.get("form") not in ("10-Q", "10-K"):
            continue
        frame = x.get("frame", "")
        mq = re.fullmatch(r"CY(\d{4})Q([1-4])", frame)
        my = re.fullmatch(r"CY(\d{4})", frame)
        if mq:
            q[(int(mq.group(1)), int(mq.group(2)))] = (x["val"], x["filed"])
        elif my:
            fy[int(my.group(1))] = (x["val"], x["filed"])
    for y, (val, filed) in fy.items():
        if (y, 4) not in q and all((y, k) in q for k in (1, 2, 3)):
            q[(y, 4)] = (val - sum(q[(y, k)][0] for k in (1, 2, 3)), filed)
    return q


def quarterly_financials(companyfacts: dict) -> dict:
    us = companyfacts["facts"]["us-gaap"]
    rev = _facts(us, "Revenues") or _facts(us, "RevenueFromContractWithCustomerExcludingAssessedTax")
    gp, op, ni = _facts(us, "GrossProfit"), _facts(us, "OperatingIncomeLoss"), _facts(us, "NetIncomeLoss")
    out = {}
    for (y, qn), (val, filed) in rev.items():
        out[f"{y}Q{qn}"] = {"revenue": val, "gross_profit": gp.get((y, qn), (None,))[0],
                            "operating_income": op.get((y, qn), (None,))[0],
                            "net_income": ni.get((y, qn), (None,))[0], "filed": filed}
    return out


def _end(key: str) -> str:
    y, q = int(key[:4]), int(key[5])
    return date(y, q * 3, 31 if q in (1, 4) else 30).isoformat()


def _prev_year(key: str) -> str:
    return f"{int(key[:4]) - 1}Q{key[5]}"


def _next(key: str) -> str:
    y, q = int(key[:4]), int(key[5])
    return f"{y + (q == 4)}Q{1 if q == 4 else q + 1}"


def merge(financials: dict, releases: dict, today: date, earnings_estimate: dict | None) -> dict:
    keys = sorted(set(financials) | set(releases))[-10:]
    rows = {}
    for k in keys:
        f, r = financials.get(k, {}), releases.get(k, {})
        rev, gp, op = f.get("revenue"), f.get("gross_profit"), f.get("operating_income")
        rows[k] = {"quarter": k, "end": _end(k), "deliveries": r.get("deliveries"), "production": r.get("production"),
                   "storage_gwh": r.get("storage_gwh"), "revenue": rev, "net_income": f.get("net_income"),
                   "gross_margin": gp / rev if rev and gp is not None else None,
                   "operating_margin": op / rev if rev and op is not None else None,
                   "filed": f.get("filed"), "delivery_release": r.get("release_date")}

    def yoy(k, field):
        a, b = (financials.get(k, {}) if field == "revenue" else releases.get(k, {})).get(field), \
               (financials.get(_prev_year(k), {}) if field == "revenue" else releases.get(_prev_year(k), {})).get(field)
        return a / b - 1 if a and b else None
    for k, row in rows.items():
        row["revenue_yoy"], row["deliveries_yoy"] = yoy(k, "revenue"), yoy(k, "deliveries")

    # Quarters that have ended but are not fully reported yet, and the year-ago figures they will be judged against.
    last_end = max((k for k in set(financials) | set(releases)), default=None)
    upcoming, k = [], _next(last_end) if last_end else None
    while k and len(upcoming) < 2 and _end(k) <= (today + timedelta(days=100)).isoformat():
        ended = _end(k) <= today.isoformat()
        nxt_month = date.fromisoformat(_end(k)) + timedelta(days=2)
        rel = releases.get(k)
        earnings, confirmed = (rel or {}).get("earnings_date"), bool(rel and rel.get("earnings_date"))
        if not earnings and earnings_estimate and ended and k == _next(last_end):
            earnings = earnings_estimate.get("date")
        upcoming.append({"quarter": k, "ended": ended, "end": _end(k),
                         "deliveries_expected": None if rel else nxt_month.isoformat(),
                         "deliveries_reported": bool(rel), "earnings_date": earnings, "earnings_confirmed": confirmed,
                         "earnings_consensus_eps": (earnings_estimate or {}).get("consensus_eps") if k == _next(last_end) else None,
                         "prior_year": rows.get(_prev_year(k)) or {}})
        k = _next(k)
    return {"quarters": [rows[k] for k in keys], "upcoming": upcoming,
            "sources": ["SEC XBRL company facts (financials)", "SEC 8-K exhibit 99.1 delivery releases (deliveries, production, storage)"]}


async def fetch(feed, today: date | None = None) -> dict:
    today = today or date.today()
    facts_payload = await feed.sec_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{TSLA_CIK}.json")
    financials = quarterly_financials(facts_payload)
    filings = await feed.filings_for(TSLA_CIK)
    candidates = [r for r in filings["rows"] if r["form"] == "8-K" and r["filingDate"][5:7] in ("01", "04", "07", "10")
                  and 1 <= int(r["filingDate"][8:10]) <= 6][:22]
    sem = asyncio.Semaphore(3)

    async def one(row):
        acc = row["accessionNumber"]
        if acc in _release_cache:
            return _release_cache[acc]
        async with sem:
            try:
                index = await feed.sec_json(f"https://www.sec.gov/Archives/edgar/data/{CIK_INT}/{acc.replace('-', '')}/index.json")
                names = [i["name"] for i in index["directory"]["item"] if re.match(r"(ex|exhibit)[-_]?99", i["name"], re.I)]
                parsed = None
                for name in names:
                    text = html_to_text(await feed.sec_text(f"https://www.sec.gov/Archives/edgar/data/{CIK_INT}/{acc.replace('-', '')}/{name}"))
                    parsed = parse_delivery_release(text)
                    if parsed:
                        parsed["release_date"] = row["filingDate"]
                        break
            except Exception:
                return None   # transient: do not cache, try again next refresh
        _release_cache[acc] = parsed
        return parsed

    releases = {}
    for parsed in await asyncio.gather(*(one(r) for r in candidates)):
        if parsed:
            releases[parsed["quarter"]] = parsed
    estimate = None
    try:
        estimate = await feed.earnings_date("TSLA")
    except Exception:
        pass
    return merge(financials, releases, today, estimate)

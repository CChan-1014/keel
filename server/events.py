"""Events and their measured price impact.

Everything here is measured, not guessed. SEC 8-K filings are classified by their item codes into earnings,
Tesla delivery releases, MSTR's Monday bitcoin updates, financing and other news; for each kind the stock's
actual reaction (close to close, on the first session that could trade on it) is measured from daily bars.
Upcoming events then carry "typical move" figures, and the 1-2 month outlook ranges are widened only where an
event falls inside the window. Direction is deliberately not predicted: the history shows how far the stock
moved, and how often up, never that the next one will go a particular way.
"""
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .journal import DATA_DIR

ET = ZoneInfo("America/New_York")

# FOMC decision days, from federalreserve.gov/monetarypolicy/fomccalendars.htm (read 30 Sep 2026).
FOMC = ("2026-10-28", "2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09",
        "2027-07-28", "2027-09-15", "2027-10-27", "2027-12-08")

ITEM_LABELS = {
    "1.01": "Material agreement", "1.02": "Agreement terminated", "2.02": "Results of operations",
    "2.03": "New financial obligation", "3.02": "Unregistered equity sale", "5.02": "Officer or director change",
    "7.01": "Regulation FD disclosure", "8.01": "Other events", "9.01": "Exhibits",
}
KIND_TITLE = {"earnings": "Earnings", "deliveries": "Deliveries report", "btc_update": "Bitcoin update (8-K)",
              "financing": "Financing / agreement (8-K)", "other_8k": "Other 8-K"}
MIN_EVENTS = 6


def describe_items(items: str) -> str:
    codes = [c for c in (items or "").split(",") if c and c != "9.01"]
    return ", ".join(f"{ITEM_LABELS.get(c, 'Item ' + c)} ({c})" for c in codes) or "Exhibits"


def classify_filing(row: dict, desk_kind: str) -> str | None:
    """Event kind for an 8-K row, or None for other forms."""
    if row.get("form") not in ("8-K", "8-K/A"):
        return None
    items = set((row.get("items") or "").split(","))
    day = date.fromisoformat(row["filingDate"])
    if "2.02" in items:
        return "deliveries" if desk_kind == "tsla" and day.month in (1, 4, 7, 10) and day.day <= 6 else "earnings"
    if desk_kind == "mstr" and day.weekday() == 0 and items & {"7.01", "8.01"}:
        return "btc_update"
    if items & {"1.01", "2.03", "3.02"}:
        return "financing"
    return "other_8k"


def reaction_day(row: dict) -> str:
    """First calendar day whose close could reflect the filing: same day if accepted before 4 pm ET, else the next."""
    day = date.fromisoformat(row["filingDate"])
    accepted = row.get("accepted") or ""
    try:
        t = datetime.fromisoformat(accepted.replace("Z", "+00:00")).astimezone(ET)
        if t.date() == day and t.hour >= 16:
            return (day + timedelta(days=1)).isoformat()
    except ValueError:
        pass
    return day.isoformat()


def _index_on_or_after(bars, day):
    lo, hi = 0, len(bars)
    while lo < hi:
        mid = (lo + hi) // 2
        if bars[mid]["date"] < day:
            lo = mid + 1
        else:
            hi = mid
    return lo if lo < len(bars) else None


def reaction(bars, day):
    """Close-to-close move on the first session on or after ``day``, or None."""
    i = _index_on_or_after(bars, day)
    if i is None or i < 1 or bars[i]["date"] > (date.fromisoformat(day) + timedelta(days=5)).isoformat():
        return None
    return {"date": bars[i]["date"], "move": bars[i]["close"] / bars[i - 1]["close"] - 1, "index": i}


def _typical_daily_abs(bars, upto=None):
    end = upto if upto is not None else len(bars)
    rets = [abs(bars[k]["close"] / bars[k - 1]["close"] - 1) for k in range(max(1, end - 250), end)]
    rets.sort()
    return rets[len(rets) // 2] if rets else None


def stats(moves, typical):
    n = len(moves)
    if n < MIN_EVENTS:
        return {"n": n, "enough": False}
    a = sorted(abs(m) for m in moves)
    rms = math.sqrt(sum(m * m for m in moves) / n)
    return {"n": n, "enough": True, "median_abs": a[n // 2], "p75_abs": a[int(0.75 * (n - 1))], "rms": rms,
            "up_share": sum(m > 0 for m in moves) / n, "typical_daily": typical,
            "ratio": a[n // 2] / typical if typical else None}


def load_custom(path: Path | None = None) -> list[dict]:
    try:
        rows = json.loads(Path(path or DATA_DIR / "events.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        try:
            date.fromisoformat(r["date"])
            out.append({"id": str(r.get("id") or f"{r['date']}-{len(out)}"), "date": r["date"],
                        "title": str(r["title"])[:80], "desk": str(r.get("desk") or "*")})
        except (KeyError, ValueError, TypeError):
            continue
    return out


def save_custom(rows: list[dict], path: Path | None = None) -> None:
    p = Path(path or DATA_DIR / "events.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rows, indent=1))


def _surprise_for(history, day):
    for r in history or []:
        if r.get("reported") and abs((date.fromisoformat(r["reported"]) - date.fromisoformat(day)).days) <= 2:
            return r
    return None


def _quarter_for(quarters, day):
    """The reported quarter an earnings date belongs to: latest quarter ending 10-70 days before it."""
    best = None
    for q in quarters or []:
        gap = (date.fromisoformat(day) - date.fromisoformat(q["end"])).days
        if 10 <= gap <= 70:
            best = q
    return best


def build(desk, bars, filings_rows, next_earnings, quarters, earnings_history, today=None, custom=None, benchmark=None):
    """Event payload for one desk. ``quarters`` is Tesla's SEC quarterly table (or None)."""
    today = today or date.today()
    kind = desk.kind
    last = bars[-1]["date"]
    typical = _typical_daily_abs(bars)
    by_kind: dict[str, list[dict]] = {}
    for row in filings_rows or []:
        k = classify_filing(row, kind)
        if not k or row["filingDate"] < bars[0]["date"]:
            continue
        r = reaction(bars, reaction_day(row))
        if r is None or r["index"] >= len(bars):
            continue
        by_kind.setdefault(k, []).append({"filed": row["filingDate"], "reacted": r["date"], "move": r["move"],
                                          "items": describe_items(row.get("items", "")), "accession": row.get("accessionNumber")})
    history = {}
    for k, rows in by_kind.items():
        rows.sort(key=lambda x: x["filed"])
        history[k] = {**stats([x["move"] for x in rows], typical), "title": KIND_TITLE[k], "rows": rows[-12:]}
    # Earnings reactions joined with the financial picture of the quarter they reported.
    if "earnings" in by_kind:
        table = []
        for x in sorted(by_kind["earnings"], key=lambda e: e["filed"])[-10:]:
            q = _quarter_for(quarters.get("quarters") if quarters else None, x["filed"])
            sp = _surprise_for(earnings_history, x["filed"])
            table.append({"date": x["filed"], "move": x["move"], "quarter": q["quarter"] if q else None,
                          "revenue_yoy": q.get("revenue_yoy") if q else None,
                          "operating_margin": q.get("operating_margin") if q else None,
                          "deliveries_yoy": q.get("deliveries_yoy") if q else None,
                          "eps_surprise": sp.get("surprise_pct") if sp else None})
        history["earnings"]["financials"] = table
    # Does an event really widen the realized 1-month range? Measured on this stock's own history, not assumed.
    var = ordinary_variance(bars, {r["reacted"] for h in history.values() for r in h.get("rows", [])})
    for k in ("earnings", "deliveries"):
        h = history.get(k)
        if h and h.get("enough") and var:
            disp = window_dispersion(bars, [r["reacted"] for r in h["rows"]])
            predicted = math.sqrt((var * 21 + max(0.0, h["rms"] ** 2 - var)) / (var * 21))
            h["widening"] = {"measured": disp["ratio"], "predicted": predicted, "windows_with": disp["n_with"]}
    upcoming = []

    def add(day, ek, title, estimated=False, note=None):
        d = date.fromisoformat(day)
        if d < today or d > today + timedelta(days=120):
            return
        impact = history.get(ek) if ek in history and history[ek].get("enough") else None
        upcoming.append({"id": f"{ek}:{day}", "date": day, "days": (d - today).days, "kind": ek, "title": title,
                         "estimated": estimated, "note": note,
                         "impact": None if not impact else {k: impact[k] for k in ("n", "median_abs", "p75_abs", "rms", "up_share", "ratio")}})
    if next_earnings and next_earnings.get("date"):
        eps = next_earnings.get("consensus_eps")
        add(next_earnings["date"], "earnings", f"{desk.symbol} earnings", bool(next_earnings.get("estimated", True)),
            None if eps is None else f"Consensus EPS {eps}")
    for u in (quarters or {}).get("upcoming", []):
        if u.get("deliveries_expected") and not u.get("deliveries_reported"):
            add(u["deliveries_expected"], "deliveries", f"{u['quarter'][:4]} Q{u['quarter'][5]} deliveries report", True,
                "Tesla usually reports on the 2nd day after quarter end")
        if u.get("earnings_confirmed") and u.get("earnings_date"):
            upcoming[:] = [e for e in upcoming if e["kind"] != "earnings"]
            add(u["earnings_date"], "earnings", f"{desk.symbol} earnings", False, "Date announced by the company")
    for day in FOMC:
        add(day, "fomc", "FOMC rate decision", False, "Market-wide event")
    for c in custom if custom is not None else load_custom():
        if c["desk"] in ("*", desk.id):
            add(c["date"], "custom", c["title"], False, "Your event")
    upcoming.sort(key=lambda e: e["date"])
    return {"as_of": last, "typical_daily": typical, "history": history, "upcoming": upcoming}


def ordinary_variance(bars, event_dates, end=None, window=126):
    """Variance of daily log returns over the last ``window`` sessions, skipping event reaction days so a past
    earnings spike does not inflate what an ordinary day looks like (the event is added back separately)."""
    end = len(bars) if end is None else end
    skip = set(event_dates)
    rets = [math.log(bars[k]["close"] / bars[k - 1]["close"]) for k in range(max(1, end - window), end)
            if bars[k]["date"] not in skip]
    if len(rets) < 30:
        return None
    m = sum(rets) / len(rets)
    return sum((r - m) ** 2 for r in rets) / (len(rets) - 1)


def event_days(events):
    return {r["reacted"] for h in events["history"].values() for r in h.get("rows", [])}


def stress_ranges(forecasts, bars, events):
    """STRESS case per forecast horizon: the ranges if every event in the window moves the stock as it typically has.

    Extra variance per event = max(0, RMS(event move)^2 - ordinary day variance); total variance = h * daily + extras.
    This is a what-if, not a forecast: on this stock's own history, 1-month windows containing an event were not measurably
    wider than windows without one (see ``widening`` in the events payload), so the base ranges stay the default.
    """
    var_d = ordinary_variance(bars, event_days(events))
    if var_d is None:
        return {}
    price = bars[-1]["close"]
    out = {}
    for f in forecasts:
        inside = [e for e in events["upcoming"] if e["impact"] and e["date"] <= (f.get("target_date") or "")]
        extra = sum(max(0.0, e["impact"]["rms"] ** 2 - var_d) for e in inside)
        base = var_d * f["sessions"]
        k = math.sqrt((base + extra) / base) if base > 0 else 1.0
        if k < 1.001:
            continue
        low, high = f.get("low"), f.get("high")
        move = math.sqrt(base + extra)
        out[str(f["sessions"])] = {
            "sessions": f["sessions"], "factor": k, "events": [{"title": e["title"], "date": e["date"]} for e in inside],
            "one_sigma_low": price * math.exp(-move), "one_sigma_high": price * math.exp(move),
            "low": None if low is None else price * math.exp(k * math.log(low / price)),
            "high": None if high is None else price * math.exp(k * math.log(high / price))}
    return out


def window_dispersion(bars, event_dates, h=21):
    """Validation of the widening idea. For every start day: realized |h-session return| divided by the ordinary daily
    sigma (event days excluded, measured before the start) times sqrt(h); reported as RMS for windows that contain an
    event reaction day versus windows that do not. A ratio above 1 means events really widen the realized range."""
    idx = sorted({i for i in (_index_on_or_after(bars, d) for d in event_dates) if i is not None})
    dates = {bars[i]["date"] for i in idx}
    with_, without = [], []
    for i in range(253, len(bars) - h):
        var = ordinary_variance(bars, dates, end=i + 1, window=126)
        if not var:
            continue
        z = abs(math.log(bars[i + h]["close"] / bars[i]["close"])) / math.sqrt(var * h)
        (with_ if any(i < e <= i + h for e in idx) else without).append(z)
    def rms(v): return math.sqrt(sum(x * x for x in v) / len(v)) if v else None
    a, b = rms(with_), rms(without)
    return {"with_event": a, "without_event": b, "ratio": a / b if a and b else None, "n_with": len(with_), "n_without": len(without)}


_build_cache: dict = {}


def build_cached(desk, bars, filings_rows, next_earnings, quarters, earnings_history, today=None):
    """``build`` memoized on its inputs' fingerprints (the dashboard refreshes every minute; the answer rarely changes)."""
    today = today or date.today()
    key = (desk.id, bars[-1]["date"], len(bars), len(filings_rows or []), (next_earnings or {}).get("date"),
           ((quarters or {}).get("quarters") or [{}])[-1].get("quarter"), today.isoformat(), len(load_custom()))
    hit = _build_cache.get(key)
    if hit is None:
        hit = build(desk, bars, filings_rows, next_earnings, quarters, earnings_history, today=today)
        if len(_build_cache) > 48:
            _build_cache.pop(next(iter(_build_cache)))
        _build_cache[key] = hit
    return hit

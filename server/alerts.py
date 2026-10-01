"""Alerts: the part of KEEL that tells you when something pops up.

A background loop refreshes every desk (every minute around market hours, every five minutes otherwise), applies a few
plain rules to what it finds, and stores any NEW alert once. Nothing is predicted here and nothing is sent anywhere:
alerts live in a local SQLite file, are pushed to the open dashboard over a live stream, and can raise a macOS
notification while the server runs.

Rules (all deterministic):
  signal   the chosen signal frequency changed to BUY or SELL
  oracle   the fortune teller turned bullish or bearish
  event    a scheduled event (earnings, deliveries, Fed decision, your own events) is days away
  move     the stock moved far more than usual today
  filing   a new SEC filing (8-K, 10-Q, 10-K, prospectus)
  gap      a new opening gap of at least one ATR
  data     a required feed is stale or incomplete
"""
import asyncio
import json
import logging
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import events as EV
from . import settings as SET
from .journal import DATA_DIR

log = logging.getLogger("keel")
ET = ZoneInfo("America/New_York")
WATCHED_FORMS = {"8-K", "8-K/A", "10-Q", "10-K", "10-K/A", "424B2", "424B3", "424B4", "424B5", "424B7", "S-3", "S-3ASR", "FWP"}
DIAL_LABEL = {"strict": "Selective", "balanced": "Standard", "active": "Frequent"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (id TEXT PRIMARY KEY, ts REAL, desk TEXT, kind TEXT, severity TEXT, title TEXT, body TEXT,
                                   data TEXT, read INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS watch_state (desk TEXT, key TEXT, value TEXT, updated REAL, PRIMARY KEY (desk, key));
"""


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DATA_DIR / "alerts.sqlite"

    def _db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.executescript(SCHEMA)
        return db

    def add(self, a: dict) -> bool:
        db = self._db()
        try:
            with db:
                cur = db.execute("INSERT OR IGNORE INTO alerts (id, ts, desk, kind, severity, title, body, data) VALUES (?,?,?,?,?,?,?,?)",
                                 (a["id"], a["ts"], a["desk"], a["kind"], a["severity"], a["title"], a["body"], json.dumps(a.get("data") or {})))
            return cur.rowcount == 1
        finally:
            db.close()

    def recent(self, limit: int = 60, unread_only: bool = False) -> list[dict]:
        db = self._db()
        try:
            rows = db.execute(f"SELECT id, ts, desk, kind, severity, title, body, data, read FROM alerts {'WHERE read=0' if unread_only else ''} "
                              "ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        finally:
            db.close()
        return [{"id": r[0], "ts": r[1], "desk": r[2], "kind": r[3], "severity": r[4], "title": r[5], "body": r[6],
                 "data": json.loads(r[7] or "{}"), "read": bool(r[8])} for r in rows]

    def counts(self) -> dict:
        db = self._db()
        try:
            rows = db.execute("SELECT desk, COUNT(*) FROM alerts WHERE read=0 GROUP BY desk").fetchall()
        finally:
            db.close()
        by = {d: n for d, n in rows}
        return {"unread": sum(by.values()), "by_desk": by}

    def mark_read(self, ids: list[str] | None = None) -> None:
        db = self._db()
        try:
            with db:
                if ids is None:
                    db.execute("UPDATE alerts SET read=1")
                else:
                    db.executemany("UPDATE alerts SET read=1 WHERE id=?", [(i,) for i in ids])
        finally:
            db.close()

    def get_state(self, desk: str, key: str):
        db = self._db()
        try:
            row = db.execute("SELECT value FROM watch_state WHERE desk=? AND key=?", (desk, key)).fetchone()
        finally:
            db.close()
        return None if row is None else row[0]

    def set_state(self, desk: str, key: str, value: str) -> None:
        db = self._db()
        try:
            with db:
                db.execute("INSERT OR REPLACE INTO watch_state VALUES (?,?,?,?)", (desk, key, value, time.time()))
        finally:
            db.close()


class Hub:
    """Pushes new alerts to every open dashboard."""

    def __init__(self):
        self.queues: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self.queues.add(q)
        return q

    def unsubscribe(self, q) -> None:
        self.queues.discard(q)

    def publish(self, alert: dict) -> None:
        for q in list(self.queues):
            try:
                q.put_nowait(alert)
            except asyncio.QueueFull:
                self.queues.discard(q)


def _alert(desk, kind, severity, title, body, id_, data=None, now=None):
    return {"id": id_, "ts": now or time.time(), "desk": desk, "kind": kind, "severity": severity, "title": title, "body": body, "data": data or {}}


def evaluate(desk, dash: dict, filings_rows: list[dict], state: dict, cfg: dict, today: str, now: float | None = None):
    """Apply the rules to one desk. Returns (alerts, new_state). Pure: callers do the storing and notifying.

    ``state`` holds what was seen last time (signal state, fortune-teller bias, newest filing). The first time a desk is
    seen it only records state, so starting the server never floods you with old news."""
    sym = desk.symbol
    out, new = [], {}
    model = dash.get("model") or {}
    sig = model.get("signals") or {}
    quote = dash.get("quote") or {}

    # 1. signals at the chosen frequency
    dial = (sig.get("dial") or {}).get(cfg["alert_dial"])
    if dial and not sig.get("blocked"):
        cur, prev = dial["state"], state.get("dial")
        new["dial"] = cur
        if prev is not None and prev != cur and cur in ("buy", "sell"):
            names = ", ".join(d["name"] for d in dial.get("drivers", [])[:4]) or "several signals"
            prov = " (based on a provisional bar)" if sig.get("provisional") else ""
            out.append(_alert(desk.id, "signal", "positive" if cur == "buy" else "negative", f"{sym}: {cur.upper()} signal",
                              f"{DIAL_LABEL[cfg['alert_dial']]} setting. {names}.{prov} Not a prediction: no signal has confirmed edge.",
                              f"signal:{desk.id}:{sig.get('as_of')}:{cur}:{cfg['alert_dial']}", {"as_of": sig.get("as_of")}, now))

    # 2. fortune teller
    o = model.get("oracle")
    if o and not o.get("blocked"):
        cur, prev = o["bias"], state.get("oracle")
        new["oracle"] = cur
        if prev is not None and prev != cur and cur in ("bullish", "bearish"):
            why = "; ".join(v["why"] for v in o["votes"] if v["vote"])
            out.append(_alert(desk.id, "oracle", "positive" if cur == "bullish" else "negative",
                              f"{sym}: fortune teller turned {cur} — {o['action']}", f"{why} For context only: its backtest found no edge.",
                              f"oracle:{desk.id}:{sig.get('as_of')}:{cur}", {"score": o["score"]}, now))

    # 3. scheduled events, once per distance bucket
    ev = model.get("event_impact") or {}
    buckets = sorted(cfg["event_days"])
    for e in ev.get("upcoming", []):
        near = [b for b in buckets if b >= e["days"]]
        if not near:
            continue
        b = near[0]
        when = "today" if e["days"] == 0 else "tomorrow" if e["days"] == 1 else f"in {e['days']} days"
        imp = e.get("impact")
        note = f" Past reactions: typically ±{imp['median_abs'] * 100:.0f}% in a day ({imp['ratio']:.0f}× a normal day)." if imp and imp.get("ratio") else ""
        est = " Date is an estimate." if e.get("estimated") else ""
        market = e["kind"] == "fomc"
        out.append(_alert("market" if market else desk.id, "event", "warning" if e["days"] <= 1 else "info",
                          f"{e['title']} {when}" if market else f"{sym}: {e['title']} {when}", (note + est).strip() or (e.get("note") or "Scheduled event."),
                          f"event:{'market' if market else desk.id}:{e['id']}:{b}", {"date": e["date"], "kind": e["kind"]}, now))

    # 4. unusually large move today
    chg, mark = quote.get("change_pct"), quote.get("mark") or quote.get("last")
    atr = ((model.get("swing") or {}).get("metrics") or {}).get("atr14")
    if chg is not None and mark and atr:
        thr = max(cfg["move_threshold_pct"] / 100, 2.5 * atr / mark)
        if abs(chg) >= thr:
            up = chg > 0
            out.append(_alert(desk.id, "move", "positive" if up else "negative", f"{sym} {chg * 100:+.1f}% today",
                              f"That is {abs(chg) / (atr / mark):.1f}× its typical daily range ({atr / mark * 100:.1f}%). Price {mark:,.2f}.",
                              f"move:{desk.id}:{today}:{'up' if up else 'down'}", {"change_pct": chg}, now))

    # 5. new SEC filings
    if filings_rows:
        newest = filings_rows[0]["accessionNumber"]
        seen = state.get("filing")
        new["filing"] = newest
        if seen is not None and seen != newest:
            for row in filings_rows:
                if row["accessionNumber"] == seen:
                    break
                if row["form"] not in WATCHED_FORMS:
                    continue
                kind = EV.classify_filing(row, desk.kind)
                label = EV.KIND_TITLE.get(kind, "") if kind else ""
                items = EV.describe_items(row.get("items", "")) if row["form"].startswith("8-K") else ""
                out.append(_alert(desk.id, "filing", "info", f"{sym} filed {row['form']}" + (f": {label}" if label else ""),
                                  items or row.get("primaryDocDescription") or "New SEC filing.",
                                  f"filing:{desk.id}:{row['accessionNumber']}", {"form": row["form"], "date": row["filingDate"],
                                                                                   "accession": row["accessionNumber"]}, now))

    # 6. a new opening gap on the latest bar (size at least one ATR)
    gap = (model.get("pricemap") or {}).get("gaps", {}).get("new")
    if gap and gap.get("size_atr", 0) >= 1.0 and not gap.get("filled_same_day"):
        up = gap["direction"] == "up"
        out.append(_alert(desk.id, "gap", "positive" if up else "negative", f"{sym} gapped {'up' if up else 'down'} {gap['size_pct'] * 100:.1f}%",
                          f"{gap['size_atr']:.1f} ATR, still open at the close. The fill level is the previous close, {gap['prev_close']:,.2f}. "
                          "Research: a gap is revisited about as often as any level that far away, and large gaps less often.",
                          f"gap:{desk.id}:{gap['date']}:{gap['direction']}", {"level": gap["prev_close"]}, now))

    # 7. data health
    dq = model.get("data_quality") or {}
    if dq.get("blocked"):
        out.append(_alert(desk.id, "data", "warning", f"{sym}: data problem",
                          "A required feed is stale or incomplete, so signals are paused until it recovers.", f"data:{desk.id}:{today}", {}, now))
    return out, new


async def notify_os(title: str, body: str) -> None:
    """macOS notification centre via osascript. Silent no-op elsewhere or on failure."""
    if sys.platform != "darwin":
        return
    esc = lambda t: t.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")[:200]
    try:
        proc = await asyncio.create_subprocess_exec("osascript", "-e", f'display notification "{esc(body)}" with title "{esc(title)}"',
                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(proc.wait(), 5)
    except Exception:
        log.debug("OS notification failed", exc_info=True)


def summarize(desk, dash: dict) -> dict:
    """What a Command Center card needs, from a full dashboard payload."""
    model = dash.get("model") or {}
    sig = model.get("signals") or {}
    quote = dash.get("quote") or {}
    o = model.get("oracle") or {}
    ev = (model.get("event_impact") or {}).get("upcoming") or []
    nxt = next((e for e in ev if e["kind"] != "fomc"), None)
    bars = (dash.get("chart") or {}).get("bars") or []
    dial = {k: (sig.get("dial") or {}).get(k, {}).get("state") for k in ("strict", "balanced", "active")}
    return {
        **desk.public(),
        "price": quote.get("mark") or quote.get("last"), "change": quote.get("change"), "change_pct": quote.get("change_pct"),
        "session": quote.get("session"), "as_of": sig.get("as_of"), "dial": dial,
        "fresh": (sig.get("dial") or {}).get("counts"), "swing": (model.get("swing") or {}).get("label"),
        "odds": {k: (sig.get("confidence") or {}).get(k) for k in ("buy", "sell")} if sig.get("confidence") else None,
        "oracle": {k: o.get(k) for k in ("label", "action", "bias", "score", "caution")} if o else None,
        "next_event": None if not nxt else {k: nxt[k] for k in ("title", "date", "days", "estimated", "kind")},
        "spark": [b["close"] for b in bars[-60:]],
        "data": {"blocked": bool(sig.get("blocked")), "provisional": bool(sig.get("provisional")),
                 "reason": sig.get("blocked_reason")},
        "warnings": dash.get("warnings", [])[:3], "updated": time.time(),
    }


def market_status(now: datetime | None = None) -> dict:
    from .sessions import calendar
    import pandas as pd
    now = now or datetime.now(ET)
    ts = pd.Timestamp(now).tz_convert("UTC")
    cal = calendar()
    open_ = bool(cal.is_open_on_minute(ts, ignore_breaks=True))
    nxt = cal.next_close(ts) if open_ else cal.next_open(ts)
    return {"open": open_, "label": "NYSE open" if open_ else "NYSE closed", "next_change": nxt.tz_convert(ET).isoformat(),
            "next_label": "closes" if open_ else "opens", "now": now.isoformat()}


def poll_seconds(now: datetime | None = None) -> int:
    """Refresh every minute from just before the open to just after the close, else every five minutes."""
    now = now or datetime.now(ET)
    if now.weekday() < 5 and (9, 15) <= (now.hour, now.minute) <= (16, 30):
        return 60
    return 300


class Engine:
    def __init__(self, feed, registry, store: Store, hub: Hub, build):
        self.feed, self.registry, self.store, self.hub, self.build = feed, registry, store, hub, build
        self.snapshots: dict[str, dict] = {}
        self._running: dict[str, asyncio.Task] = {}
        self.task: asyncio.Task | None = None
        self.last_tick = 0.0

    async def start(self):
        self.task = asyncio.create_task(self._loop())

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("alert tick failed", exc_info=True)
            await asyncio.sleep(poll_seconds())

    async def refresh(self, desk):
        """Rebuild one desk, remember its summary, and run the alert rules on it. Concurrent calls share one run."""
        running = self._running.get(desk.id)
        if running is not None and not running.done():
            return await asyncio.shield(running)
        task = asyncio.ensure_future(self._refresh(desk))
        self._running[desk.id] = task
        return await asyncio.shield(task)

    async def _refresh(self, desk):
        dash = await self.build(self.feed, desk)
        self.snapshots[desk.id] = summarize(desk, dash)
        cfg = SET.load()
        if not cfg["alerts_enabled"]:
            return []
        cik = desk.cik
        rows = []
        if not cik and desk.kind == "generic":
            try:
                cik = await self.feed.cik_for(desk.symbol)
            except Exception:
                cik = None
        if cik:
            try:
                rows = (await self.feed.filings_for(cik))["rows"]
            except Exception:
                rows = []
        state = {k: self.store.get_state(desk.id, k) for k in ("dial", "oracle", "filing")}
        today = datetime.now(ET).date().isoformat()
        alerts, new_state = evaluate(desk, dash, rows, state, cfg, today)
        for k, v in new_state.items():
            if v is not None:
                self.store.set_state(desk.id, k, v)
        fresh = [a for a in alerts if self.store.add(a)]
        for a in fresh:
            self.hub.publish(a)
        if fresh and cfg["os_notify"]:
            for a in fresh[:5]:
                await notify_os(f"KEEL · {a['title']}", a["body"])
        return fresh

    async def tick(self):
        results = await asyncio.gather(*(self.refresh(d) for d in self.registry.all()), return_exceptions=True)
        for d, r in zip(self.registry.all(), results):
            if isinstance(r, Exception) and not isinstance(r, asyncio.CancelledError):
                log.warning("refresh failed for %s: %s", d.symbol, r)
        self.last_tick = time.time()

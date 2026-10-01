"""KEEL server. One process: the model API, the live stream, the alert engine and the built UI."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from . import alerts as AL
from . import events as EV
from . import settings as SET
from .desks import Registry
from .service import RANGES, build_chart, build_dashboard, pack_quote_event
from .sources import Feed

log = logging.getLogger("keel")
ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "web" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.feed = Feed()
    app.state.registry = Registry()
    app.state.store = AL.Store()
    app.state.hub = AL.Hub()
    app.state.engine = AL.Engine(app.state.feed, app.state.registry, app.state.store, app.state.hub, build_dashboard)
    await app.state.engine.start()
    try:
        yield
    finally:
        await app.state.engine.stop()
        await app.state.feed.aclose()


app = FastAPI(title="KEEL", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


def _feed() -> Feed:
    return app.state.feed


def _desk(value: str | None):
    desk = app.state.registry.get(value)
    if desk is None:
        raise HTTPException(status_code=404, detail="Unknown desk.")
    return desk


def _same_origin(request: Request) -> None:
    """Changing anything requires a request from this page. Stops other websites from driving a local server."""
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(status_code=403, detail="Cross-origin request refused.")


@app.get("/api/health")
async def health():
    return {"ok": True}


# ---------------------------------------------------------------- desks

@app.get("/api/desks")
async def desks():
    return {"desks": [d.public() for d in app.state.registry.all()]}


@app.post("/api/desks")
async def add_desk(request: Request):
    _same_origin(request)
    body = await request.json()
    symbol = str(body.get("symbol", "")).strip().upper()
    if not re.match(r"^[A-Z][A-Z0-9.\-]{0,9}$", symbol):
        raise HTTPException(status_code=400, detail="Enter a ticker such as NVDA or SPY.")
    if app.state.registry.get(re.sub(r"[^a-z0-9]", "_", symbol.lower())):
        raise HTTPException(status_code=409, detail=f"{symbol} is already on the dashboard.")
    try:
        info = await _feed().probe_symbol(symbol)
        desk = app.state.registry.add(symbol, info["name"], info["asset"], info["cik"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    asyncio.create_task(app.state.engine.refresh(desk))   # warm it so the card fills in quickly
    return {"desk": desk.public()}


@app.delete("/api/desks/{desk_id}")
async def remove_desk(desk_id: str, request: Request):
    _same_origin(request)
    try:
        app.state.registry.remove(desk_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Unknown desk.") from exc
    app.state.engine.snapshots.pop(desk_id, None)
    return {"ok": True}


@app.get("/api/overview")
async def overview():
    engine, desks_ = app.state.engine, app.state.registry.all()
    # Never hold the request while desks warm up: a long-held request starves the browser's ~6 connections
    # per site and the desk page queues behind it. Warm in the background; cards show "pending" until done.
    warming = app.state.__dict__.setdefault("warming", {})
    for d in desks_:
        if d.id not in engine.snapshots and (d.id not in warming or warming[d.id].done()):
            warming[d.id] = asyncio.create_task(engine.refresh(d))
            warming[d.id].add_done_callback(lambda t: t.cancelled() or t.exception())   # a failed warm-up retries next poll
    pending = [warming[d.id] for d in desks_ if d.id not in engine.snapshots and d.id in warming]
    if pending:
        await asyncio.wait(pending, timeout=3)

    async def live(d):
        snap = dict(engine.snapshots.get(d.id) or {**d.public(), "pending": True})
        try:
            row = (await _feed().quotes_for(d.symbol))[d.symbol]
            snap.update({"price": row.get("mark") or row.get("last"), "change": row.get("change"),
                         "change_pct": row.get("change_pct"), "session": row.get("session")})
        except Exception:
            pass
        return snap

    cards = await asyncio.gather(*(live(d) for d in desks_))
    return {"desks": cards, "market": AL.market_status(), "alerts": app.state.store.counts(),
            "settings": SET.load(), "last_refresh": engine.last_tick}


# ---------------------------------------------------------------- dashboards

@app.get("/api/dashboard")
async def dashboard(desk: str = "mstr"):
    chosen = _desk(desk)
    try:
        return await build_dashboard(_feed(), chosen)
    except Exception as exc:
        log.warning("dashboard failed", exc_info=True)
        raise HTTPException(status_code=503, detail="The quote feed is not answering. Try again in a moment.") from exc


@app.get("/api/chart")
async def chart(range: str = "1Y", desk: str = "mstr"):
    span = range.upper()
    chosen = _desk(desk)
    if span not in RANGES:
        raise HTTPException(status_code=400, detail="Unknown range.")
    try:
        return await build_chart(_feed(), span, chosen)
    except Exception as exc:
        log.warning("chart %s failed", span, exc_info=True)
        raise HTTPException(status_code=503, detail=f"The {span} chart didn't load.") from exc


@app.get("/api/journal")
async def journal_view(desk: str = "mstr"):
    chosen = _desk(desk)
    from . import journal
    from .service import _cache
    if not _cache[chosen.id]["bars"]:
        try:
            await build_dashboard(_feed(), chosen)
        except Exception as exc:
            raise HTTPException(status_code=503, detail="History is not available yet.") from exc
    return await asyncio.to_thread(journal.outcomes, chosen.id, _cache[chosen.id]["bars"])


def _sse(event: str, payload) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


@app.get("/api/stream")
async def stream(desk: str = "mstr"):
    chosen = _desk(desk)
    symbol = chosen.symbol

    async def gen():
        yield ": ok\n\n"
        last_full = 0.0
        last_news = 0.0
        while True:
            try:
                quotes = await _feed().quotes_for(symbol)
                yield _sse("quote", pack_quote_event(quotes, symbol))
            except Exception:
                log.warning("stream quote failed", exc_info=True)
                yield _sse("problem", {"message": "The quote refresh missed."})
            now = asyncio.get_event_loop().time()
            if now - last_full > 60:
                try:
                    yield _sse("dashboard", await build_dashboard(_feed(), chosen))
                    last_full = now
                except Exception:
                    log.warning("stream dashboard failed", exc_info=True)
            if now - last_news > 90:
                try:
                    news = await _feed().news_for(chosen)
                    yield _sse("news", {"news": news})
                    last_news = now
                except Exception:
                    log.warning("stream news failed", exc_info=True)
            await asyncio.sleep(8)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------- crypto

@app.get("/api/crypto")
async def crypto(symbol: str = "SOL"):
    from . import crypto_live
    try:
        return await crypto_live.build(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        log.warning("crypto %s failed", symbol, exc_info=True)
        raise HTTPException(status_code=503, detail="The crypto feeds are not answering. Try again in a moment.") from exc


# ---------------------------------------------------------------- alerts, settings, events

@app.get("/api/alerts")
async def list_alerts(limit: int = 60, unread: bool = False):
    return {"alerts": app.state.store.recent(max(1, min(limit, 200)), unread), **app.state.store.counts()}


@app.post("/api/alerts/read")
async def read_alerts(request: Request):
    _same_origin(request)
    body = await request.json()
    ids = body.get("ids")
    app.state.store.mark_read(ids if isinstance(ids, list) else None)
    return app.state.store.counts()


@app.get("/api/events")
async def alert_stream():
    q = app.state.hub.subscribe()

    async def gen():
        yield ": ok\n\n"
        try:
            while True:
                try:
                    alert = await asyncio.wait_for(q.get(), 20)
                    yield _sse("alert", alert)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            app.state.hub.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/settings")
async def get_settings():
    return SET.load()


@app.post("/api/settings")
async def post_settings(request: Request):
    _same_origin(request)
    return SET.save(await request.json())


@app.get("/api/custom-events")
async def custom_events():
    return {"events": EV.load_custom()}


@app.post("/api/custom-events")
async def add_custom_event(request: Request):
    _same_origin(request)
    body = await request.json()
    try:
        date.fromisoformat(str(body.get("date")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Use a date like 2026-11-05.") from exc
    title = str(body.get("title", "")).strip()[:80]
    if not title:
        raise HTTPException(status_code=400, detail="Give the event a name.")
    desk_id = str(body.get("desk") or "*")
    if desk_id != "*" and app.state.registry.get(desk_id) is None:
        raise HTTPException(status_code=400, detail="Unknown desk.")
    rows = EV.load_custom()
    rows.append({"id": f"{body['date']}-{len(rows)}-{abs(hash(title)) % 10000}", "date": body["date"], "title": title, "desk": desk_id})
    EV.save_custom(rows)
    return {"events": rows}


@app.delete("/api/custom-events/{event_id}")
async def delete_custom_event(event_id: str, request: Request):
    _same_origin(request)
    rows = [r for r in EV.load_custom() if r["id"] != event_id]
    EV.save_custom(rows)
    return {"events": rows}


# ---------------------------------------------------------------- the built UI

NO_CACHE = {"Cache-Control": "no-cache"}            # always revalidate the page, so an update shows on reload
IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}   # hashed bundle names change on every build


@app.get("/")
async def index():
    page = DIST / "index.html"
    if page.exists():
        return FileResponse(page, headers=NO_CACHE)
    return HTMLResponse(
        "<p>KEEL is up, and the interface has not been built yet. "
        "From the web folder, run npm install and npm run build.</p>"
    )


@app.get("/{path:path}")
async def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(status_code=404)
    if not DIST.exists():
        raise HTTPException(status_code=404)
    candidate = (DIST / path).resolve()
    if candidate.is_file() and candidate.is_relative_to(DIST.resolve()):
        hashed = candidate.parent.name == "assets"
        return FileResponse(candidate, headers=IMMUTABLE if hashed else NO_CACHE)
    page = DIST / "index.html"
    if page.exists():
        return FileResponse(page, headers=NO_CACHE)
    raise HTTPException(status_code=404)

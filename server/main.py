"""KEEL server. One process: the model API, the live stream, and the built UI."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from .service import RANGES, build_chart, build_dashboard, pack_quote_event
from .sources import Feed

log = logging.getLogger("keel")
ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "web" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.feed = Feed()
    try:
        yield
    finally:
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


def _desk(value: str) -> str:
    desk = (value or "mstr").lower()
    if desk not in {"mstr", "tsla"}:
        raise HTTPException(status_code=400, detail="Unknown desk.")
    return desk


@app.get("/api/health")
async def health():
    return {"ok": True}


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
    if not _cache[chosen]["bars"]:
        try:
            await build_dashboard(_feed(), chosen)
        except Exception as exc:
            raise HTTPException(status_code=503, detail="History is not available yet.") from exc
    return await asyncio.to_thread(journal.outcomes, chosen, _cache[chosen]["bars"])


def _sse(event: str, payload) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


@app.get("/api/stream")
async def stream(desk: str = "mstr"):
    chosen = _desk(desk)
    symbol = "TSLA" if chosen == "tsla" else "MSTR"

    async def gen():
        yield ": ok\n\n"
        last_full = 0.0
        last_news = 0.0
        while True:
            try:
                quotes = await _feed().quotes_for(symbol)
                yield _sse("quote", pack_quote_event(quotes, symbol))
            except Exception as exc:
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


@app.get("/")
async def index():
    page = DIST / "index.html"
    if page.exists():
        return FileResponse(page)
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
        return FileResponse(candidate)
    page = DIST / "index.html"
    if page.exists():
        return FileResponse(page)
    raise HTTPException(status_code=404)

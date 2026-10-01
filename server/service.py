"""Assemble the desk: quotes, history, the model, and the tape."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
import time
import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone

from .engine import _Series, _align, analyze, make_drawing, write_story
from .parse import tape_sentiment, topic_pattern
from .sources import Feed
from .tsla import build_tsla_stance, market_link
from .swing import build_swing
from .status import build_status
from .rider import build_rider
from .tape import build_tape, reconcile, RECENT
from . import journal
from . import events as EV
from . import oracle as ORC
from .desks import Desk, builtin as builtin_desk
from .evidence import load as load_evidence
from .forecast import build_forecasts
from . import scorecard as SC
from .swing_stance import build as build_swing_stance
from .seasonal import build_seasonality
from .sessions import completed_bars
from .provisional import build_bar
from .pricemap import atr_band

log = logging.getLogger("keel")

RANGES = ("1D", "5D", "1M", "6M", "1Y", "5Y", "10Y")
SESSIONS = {"1M": 21, "6M": 126, "1Y": 252, "5Y": 1260, "10Y": 100000}

ASSUMPTIONS = [
    "Gross bitcoin parity is holdings times the live bitcoin price, divided by the basic share count on the quote. Debt and preferred stock are not subtracted.",
    "Daily OHLCV comes from Nasdaq. The feed has no adjustment-status metadata; verify corporate actions before relying on results. The live mark is the CNBC quote, and after hours it is the extended print.",
    "Bitcoin daily candles are assigned to their availability date after the UTC close. This prevents later Bitcoin prices entering an earlier equity signal, but the resulting beta is lagged. Synchronized intraday BTC data is still needed for a same-close beta.",
    "The history input is the last three years of forward stretches. When enough of them share today's macro score, the band uses that subset.",
    "Drawn trendlines are straight lines through confirmed swing pivots. The current chart fit uses 63 sessions and redraws as new data arrives; EMA21 is a causal trend overlay. The legacy scenario blend still includes 63- and 252-session fits.",
    "The historical median path is the median of similar past stretches, one session at a time. The percent is how many of those stretches finished within 10% of that ending price. Resistance is the same pivot line, extended to that horizon.",
    "The exploratory monthly vote needs two of five reads on the same side. A read votes for the side that was followed by the higher median next month on this stock, and only when that gap is at least 2 points with at least 80 sessions on each side. The record fixes those sides on the earlier history and reads them on the later months.",
    "Nasdaq's analyst mean is shown beside the model and is not mixed into it.",
    "The sentiment bar is the finance-word tone of today's on-topic headlines, or of the last 7 days when fewer than 3 of today's headlines carry a tone word. It is not an input to the band.",
    "Swing setups are separate fixed-rule, long-only paper trades. Entries use the next open; stops can gap, same-bar stop/target collisions take the stop first, and default friction is 10 basis points per side.",
    "The paper model risks 0.5% of its simulated equity and caps each position at 25%. These defaults are research settings, not personalized recommendations. No orders are placed.",
    "Forecast selection uses only completed earlier outcomes, with no-change as a baseline. Empirical bands are not guaranteed probabilities. The older scenario blend remains uncalibrated.",
    "An event calendar and point-in-time corporate-action validation are not connected. Signals require forward paper validation.",
    "This is a study tool. It is not investment advice.",
]

_cache: dict = defaultdict(lambda: {"bars": None, "geom": None, "model": None})


def _as_desk(desk) -> Desk:
    """Accept a Desk, or (for older callers and tests) the id of a built-in desk."""
    return desk if isinstance(desk, Desk) else builtin_desk(str(desk))


TSLA_ASSUMPTIONS = [
    "The market wing is this stock's own beta to the Nasdaq 100, with daily alpha shrunk halfway toward zero. It is not a claim on deliveries, energy storage, or robotaxis.",
    "Daily OHLCV comes from Nasdaq. The feed has no adjustment-status metadata; verify corporate actions before relying on results. QQQ is the Nasdaq ETF history on the same dates. The live mark is the CNBC quote, and after hours it is the extended print.",
    "The 10-year yield, the VIX, and the dollar sit in the macro score. The long yield chart is coarse, and the last year of it is the daily print.",
    "The history input is the last three years of forward stretches. When enough of them share today's macro score, the band uses that subset.",
    "Drawn trendlines are straight lines through confirmed swing pivots. The current chart fit uses 63 sessions and redraws as new data arrives; EMA21 is a causal trend overlay. The legacy scenario blend still includes 63- and 252-session fits.",
    "The historical median path is the median of similar past stretches, one session at a time. The percent is how many of those stretches finished within 10% of that ending price. Resistance is the same pivot line, extended to that horizon.",
    "The exploratory monthly context uses six Tesla reads: the Nasdaq's month, the 10-year's month, Tesla's month versus that Nasdaq move, the 63-session trend, realized volatility, and the distance from the 252-session high. A read votes only when both extremes have at least 80 sessions, the median next month differs by at least 2 points, and that edge still beats standing aside on later months. A buy or a sell needs two votes.",
    "Nasdaq's analyst mean is shown beside the model and is not mixed into it.",
    "The sentiment bar is the finance-word tone of today's on-topic headlines, or of the last 7 days when fewer than 3 of today's headlines carry a tone word. It is not an input to the band.",
    "Swing setups are separate fixed-rule, long-only paper trades. Entries use the next open; stops can gap, same-bar stop/target collisions take the stop first, and default friction is 10 basis points per side.",
    "The paper model risks 0.5% of its simulated equity and caps each position at 25%. These defaults are research settings, not personalized recommendations. No orders are placed.",
    "Forecast selection uses only completed earlier outcomes, with no-change as a baseline. Empirical bands are not guaranteed probabilities. The older scenario blend remains uncalibrated.",
    "An event calendar and point-in-time corporate-action validation are not connected. Signals require forward paper validation.",
    "This is a study tool. It is not investment advice.",
]


GENERIC_ASSUMPTIONS = [a for a in TSLA_ASSUMPTIONS if "Tesla" not in a and "deliveries" not in a] + [
    "This desk uses the same rules as the others. Generic desks have no company-specific model: signals, ranges, seasonality, events and the fortune teller only.",
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def _soft(label: str, awaitable, warnings: list[str], fallback):
    try:
        return await awaitable
    except Exception as exc:
        log.warning("%s failed", label, exc_info=True)
        warnings.append(f"{label} didn't load ({exc.__class__.__name__}).")
        return fallback


def _vwap(bars: list[dict]) -> list[dict]:
    points = []
    day = None
    pv = 0.0
    vol = 0.0
    for bar in bars:
        if bar["date"] != day:
            day = bar["date"]
            pv = 0.0
            vol = 0.0
        volume = bar.get("volume") or 0
        typical = (bar["high"] + bar["low"] + bar["close"]) / 3
        pv += typical * volume
        vol += volume
        if vol > 0:
            points.append({"time": bar["time"], "value": round(pv / vol, 2)})
    return points


def _view(bars: list[dict], span: str) -> list[dict]:
    n = SESSIONS[span]
    return bars[-n:] if len(bars) > n else bars


def _events(model) -> list:
    out = [{**e, 'engine': 'swing'} for e in (model.get('swing') or {}).get('events', [])]
    out += [{**e, 'engine': 'rider'} for e in (model.get('rider') or {}).get('events', [])]
    return sorted(out, key=lambda e: e['date'])


def _daily_payload(bars: list[dict], geom: dict, span: str, events=(), signal_calls=None, gap_levels=None) -> dict:
    view = _view(bars, span)
    start = len(bars) - len(view)
    drawing = make_drawing(bars, geom, start, extend=0)   # lines stop at the last bar: no extrapolation
    return {
        "range": span,
        "mode": "daily",
        "markers": [{"time":e["date"], "side":e["side"], "reason":e["reason"], "engine":e.get("engine","swing")} for e in events if e["date"] >= view[0]["date"]],
        "call_markers": {k: [c for c in v if c["time"] >= view[0]["date"]] for k, v in (signal_calls or {}).items()},
        "atr_band": atr_band(bars, view[0]["date"]),
        "gap_levels": gap_levels or [],
        "bars": [
            {
                "time": bar["date"],
                "open": round(bar["open"], 2),
                "high": round(bar["high"], 2),
                "low": round(bar["low"], 2),
                "close": round(bar["close"], 2),
                "volume": bar["volume"],
            }
            for bar in view
        ],
        **drawing,
        "vwap": [],
    }


def _intraday_calls(bars: list[dict], signal_calls) -> dict:
    """Daily-bar calls placed on the last regular-session 5-minute bar of the day they fired."""
    from .sessions import calendar
    cal = calendar()
    days = {b["date"] for b in bars}
    close_bar = {}
    for day in days:
        if not cal.is_session(day):
            continue
        end = cal.session_close(day).timestamp()
        rows = [b["time"] for b in bars if b["date"] == day and b["time"] < end]
        if rows:
            close_bar[day] = max(rows)
    return {k: [{"time": close_bar[c["time"]], "side": c["side"]} for c in v if c["time"] in close_bar]
            for k, v in (signal_calls or {}).items()}


def _intra_payload(bars: list[dict], span: str, signal_calls=None) -> dict:
    return {
        "call_markers": _intraday_calls(bars, signal_calls),
        "range": span,
        "mode": "intraday",
        "bars": [
            {
                "time": bar["time"],
                "open": round(bar["open"], 2),
                "high": round(bar["high"], 2),
                "low": round(bar["low"], 2),
                "close": round(bar["close"], 2),
                "volume": bar["volume"],
            }
            for bar in bars
        ],
        "ema21": [],
        "sma50": [],
        "sma200": [],
        "regression": [],
        "support": [],
        "resistance": [],
        "vwap": _vwap(bars),
    }


def _share_note(treasury: dict, shares: float | None) -> str | None:
    per = treasury.get("coingecko_btc_per_share")
    if not per or not shares or not treasury.get("btc"):
        return None
    implied = treasury["btc"] / per
    if shares <= 0 or abs(implied - shares) / shares < 0.05:
        return None
    return (
        f"CoinGecko's bitcoin-per-share figure implies {implied/1e6:.1f}M shares, "
        f"against {shares/1e6:.1f}M on the CNBC quote. Parity uses the CNBC count."
    )


def _pack_quote(quotes: dict, fetched_at: float, symbol: str = "MSTR") -> dict:
    mstr = dict(quotes[symbol])
    mstr["fetched_at"] = fetched_at

    def leg(symbol: str):
        row = quotes.get(symbol)
        if not row:
            return None
        return {
            "last": row["last"],
            "change": row["change"],
            "change_pct": row["change_pct"],
        }

    mstr["legs"] = {
        "btc": leg("BTC.CM="),
        "qqq": leg("QQQ"),
        "vix": leg(".VIX"),
        "dxy": leg(".DXY"),
        "us10y": leg("US10Y"),
    }
    return mstr


def build_model(bars, btc, macro, mark, desk: str = "mstr", factor_name: str = "Bitcoin", score_factor: bool = True, stance: dict | None = None):
    signature = hashlib.sha256(json.dumps([bars, btc, macro, factor_name, score_factor, stance],
                                          sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    slot = _cache[desk]
    if slot.get('signature') == signature:
        return deepcopy(slot['model'])
    model = analyze(bars, btc or [], macro or {}, mark=mark, factor_name=factor_name, score_factor=score_factor)
    if stance is not None:
        model['stance'] = stance
    elif desk == 'tsla':
        dates = [b['date'] for b in bars]
        model['stance'] = build_tsla_stance(bars, _align(_Series((macro or {}).get('qqq',[])),dates),
                                           _align(_Series((macro or {}).get('us10y',[])),dates))
    model['swing'] = build_swing(bars, (macro or {}).get('qqq') or [])
    model['swing']['status'] = build_status(bars, model['swing']['metrics'].get('market_ok'))
    model['rider'] = build_rider(bars)
    model['signals'] = build_tape(bars, (macro or {}).get('qqq') or [])
    model['signal_calls'] = (model['signals'] or {}).pop('calls', {})
    try:
        model['swing_stance'] = build_swing_stance(bars, (macro or {}).get('qqq') or [])
    except Exception:
        log.warning("swing stance failed", exc_info=True)
        model['swing_stance'] = None
    if model.get('swing_stance'):
        model['signal_calls'] = {**model['signal_calls'], **{f"swing_{k}": v for k, v in model['swing_stance']['calls'].items()}}
    model['pricemap'] = (model['signals'] or {}).pop('pricemap', None)
    model['forecasts'] = build_forecasts(bars)
    model['seasonality'] = build_seasonality(bars, (macro or {}).get('qqq') or [])
    slot.update(bars=bars, geom=model['geom'], model=model, signature=signature)
    return deepcopy(model)


def _journal(desk, bars, model):
    """Append today's triggers to the journal. Never allowed to break a dashboard."""
    tape = model.get('signals')
    if not tape or tape.get('provisional'):
        return   # only official, completed bars are journaled
    try:
        by_date = {b['date']: [] for b in bars[-RECENT:]}
        for f in tape['recent_fires']:
            by_date.setdefault(f['date'], []).append((f['id'], f['side'].lower(), f['close'], f['atr14']))
        tape['journal'] = journal.record(desk, bars, by_date, tape['rule_version'], log_from=tape['as_of'])
        o = tape.get('oracle')
        if o:
            journal.record_oracle(desk, tape['as_of'], o['score'], o['label'], o['action'], o['rule_version'])
    except Exception:
        log.warning('journal write failed', exc_info=True)


async def _with_provisional(feed, symbol, daily, quality, warnings):
    """If the ONLY thing missing is the newest finished session, build it from 5-minute data."""
    expected = quality.get('expected_session')
    if not daily or not quality.get('stale') or quality.get('recent_missing') != [expected] or daily[-1]['date'] >= expected:
        return daily, quality
    try:
        bar = build_bar(await feed.intraday('5D', symbol), expected, daily)
    except Exception:
        log.warning('provisional bar failed', exc_info=True)
        return daily, quality
    if not bar:
        return daily, quality
    how = bar['volume_basis']
    quality = {**quality, 'stale': False, 'recent_missing': [], 'as_of': expected,
               'provisional': {'date': expected, 'volume_basis': how,
                               'volume_scale': None if bar['volume_scale'] is None else round(bar['volume_scale'], 3)}}
    volume_note = (f"volume rescaled by {bar['volume_scale']:.2f}x to match consolidated volume" if how == 'scaled'
                   else "volume could not be calibrated reliably, so it is assumed average and volume-gated signals stay quiet")
    warnings.append(f"Nasdaq has not posted the {expected} daily bar yet. KEEL is using a provisional bar built from 5-minute data "
                    f"({volume_note}); it is replaced automatically and never journaled.")
    return daily + [bar], quality


def _quality_gate(model, quality, feed, desk, warnings):
    desk = _as_desk(desk)
    note_key = "daily" if desk.kind == "mstr" else f"hist:{desk.symbol}:{desk.asset}"
    keys = ({"daily", "macro", "hist:QQQ:etf", "quotes"} if desk.kind == "mstr"
            else {note_key, "tsla-market", "hist:QQQ:etf", f"quotes:{desk.symbol}"})
    stale = sorted(keys.intersection(getattr(feed,'stale_keys',set())))
    quality['failed_refreshes'] = stale
    notes = getattr(feed, 'data_notes', {}).get(note_key) or {}
    quality['repaired_bars'] = [r['date'] for r in notes.get('repaired', [])][-10:]
    quality['dropped_bars'] = [r['date'] for r in notes.get('dropped', [])][-10:]
    quality['blocked'] = quality['stale'] or bool(stale) or bool(quality.get('recent_missing'))
    model['data_quality'] = quality
    if quality.get('provisional') and model.get('signals'):
        model['signals']['provisional'] = quality['provisional']
    if quality['blocked']:
        why = ('missing daily bar for ' + ', '.join(quality['recent_missing'][-3:])) if quality.get('recent_missing') else \
              ('failed refresh: ' + ', '.join(stale)) if stale else 'daily history is stale'
        warnings.append(f'Swing entries blocked: a required feed is stale, incomplete, or failed to refresh ({why}).')
        model['swing']['label'] = 'Data blocked'
        model['swing']['action_if_flat'] = 'Wait for complete, current data'
        model['swing']['plan'] = None
        if model.get('rider'):
            model['rider']['label'] = 'Data blocked'
            model['rider']['now'] = 'Wait for complete, current data.'
        if model.get('signals'):
            model['signals']['blocked'] = True
            model['signals']['blocked_reason'] = why
    if quality['excluded_unfinished']:
        warnings.append('The unfinished daily candle is excluded; swing signals use the last completed regular session.')


def _scale_yield(pairs: list[tuple[str, float]]) -> list[tuple[str, float]]:
    # The named US10Y adapter returns percentage points. Never infer units from
    # magnitude: genuine near-zero yields would otherwise be multiplied by 100.
    return pairs


PUBLIC_KEYS = ("targets", "regime", "beta", "levels", "returns", "paths", "trend", "swing", "rider", "signals",
               "reconciliation", "forecasts", "seasonality", "data_quality", "oracle", "event_impact", "stress", "pricemap",
               "scorecard", "swing_stance")


def _public_model(model: dict, quote: dict) -> dict:
    out = {k: model.get(k) for k in PUBLIC_KEYS}
    out["stance"] = model.get("stance")
    if out["beta"] is not None:
        out["beta"]["equity"] = quote.get("equity_beta")
    return out


async def _attach_context(feed, desk, model, daily, next_earnings, quarters, earnings, warnings):
    """Events (with measured reactions), stress ranges and the fortune teller's caution, backtest and live record."""
    cik = desk.cik
    if not cik and desk.kind == "generic":
        try:
            cik = await feed.cik_for(desk.symbol)
        except Exception:
            cik = None
    rows = []
    if cik:
        try:
            rows = (await feed.filings_for(cik))["rows"]
        except Exception:
            log.warning("filings for %s unavailable", desk.symbol, exc_info=True)
    ev = await asyncio.to_thread(EV.build_cached, desk, daily, rows, next_earnings, quarters, (earnings or {}).get("history"))
    model["event_impact"] = ev
    model["stress"] = EV.stress_ranges(model.get("forecasts") or [], daily, ev)
    tape = model.get("signals")
    if tape and tape.get("oracle"):
        o = dict(tape["oracle"])
        o["caution"] = ORC.caution(ev, ev.get("typical_daily"))
        evidence = load_evidence()
        o["evidence"] = (evidence or {}).get("oracle")
        o["record"] = journal.oracle_record(desk.id, daily)
        o["provisional"] = bool(tape.get("provisional"))
        o["blocked"] = bool(tape.get("blocked"))
        model["oracle"] = o
    try:
        model["scorecard"] = SC.build(model, desk.symbol)
    except Exception:
        log.warning("scorecard failed for %s", desk.symbol, exc_info=True)
        model["scorecard"] = None


async def _finish(feed, desk, model, daily, quality, warnings, next_earnings, quarters, earnings):
    """The tail every desk shares: quality gate, journal, reconciliation and event context."""
    _quality_gate(model, quality, feed, desk, warnings)
    if not quality["blocked"]:
        _journal(desk.id, daily, model)
    model["reconciliation"] = reconcile(model)
    await _attach_context(feed, desk, model, daily, next_earnings, quarters, earnings, warnings)


_inflight: dict[str, asyncio.Task] = {}


async def build_dashboard(feed: Feed, desk="mstr") -> dict:
    """Single-flight per desk: callers that arrive while a build is running share it instead of starting another."""
    desk = _as_desk(desk)
    task = _inflight.get(desk.id)
    if task is None or task.done():
        task = asyncio.ensure_future(_dashboard_mstr(feed, desk) if desk.kind == "mstr" else _dashboard_nasdaq(feed, desk))
        _inflight[desk.id] = task
        task.add_done_callback(lambda t, k=desk.id: _inflight.pop(k, None) if _inflight.get(k) is t else None)
    return deepcopy(await asyncio.shield(task))


async def _dashboard_mstr(feed: Feed, desk: Desk) -> dict:
    warnings: list[str] = []
    fetched_at = time.time()
    quotes = await feed.quotes()
    daily, btc, macro, analyst, earnings, treasury = await _gather_rest(feed, warnings)
    next_earnings = await _soft("Next earnings date", feed.earnings_date("MSTR"), warnings, None)
    daily, quality = completed_bars(daily or [])
    daily, quality = await _with_provisional(feed, "MSTR", daily, quality, warnings)
    quote = _pack_quote(quotes, fetched_at)
    mark = quote["mark"] or quote["last"]
    btc_leg = (quote.get("legs") or {}).get("btc")
    btc_px = btc_leg["last"] if btc_leg else (btc[-1][1] if btc else None)
    shares = quote.get("shares")
    if not shares and quote.get("market_cap") and quote.get("last"):
        shares = quote["market_cap"] / quote["last"]

    model = None
    chart = None
    if daily:
        try:
            model = await asyncio.to_thread(build_model, daily, btc, macro, mark)
            await _finish(feed, desk, model, daily, quality, warnings, next_earnings, None, earnings)
            chart = _daily_payload(daily, model["geom"], "1Y", _events(model), model.get("signal_calls"), (model.get("pricemap") or {}).get("chart_gaps"))
        except Exception as exc:
            log.warning("model failed", exc_info=True)
            warnings.append(f"The model didn't run ({exc.__class__.__name__}).")
    else:
        warnings.append("Daily history didn't load, so there is no chart and no model.")

    treasury_out = None
    parity = None
    mnav = None
    if treasury and treasury.get("btc") and shares and btc_px:
        parity = treasury["btc"] * btc_px / shares
        mnav = mark / parity if parity else None
        treasury_out = {
            "btc": treasury["btc"],
            "cost_usd": treasury.get("cost_usd"),
            "avg_cost": treasury.get("avg_cost"),
            "usd_reserve": treasury.get("usd_reserve"),
            "usd_cash": treasury.get("usd_cash"),
            "as_of": treasury.get("as_of"),
            "period_btc": treasury.get("period_btc"),
            "period_avg": treasury.get("period_avg"),
            "period_cost_usd": treasury.get("period_cost_usd"),
            "shares": shares,
            "source": treasury.get("source"),
            "filing_url": treasury.get("filing_url"),
            "coingecko_mnav": treasury.get("coingecko_mnav"),
            "share_count_note": _share_note(treasury, shares),
            "supply_pct": treasury["btc"] / 21_000_000,
        }
    elif treasury is None:
        warnings.append("Bitcoin holdings didn't parse from the latest 8-K or CoinGecko.")
    if treasury_out and treasury_out.get("source") == "CoinGecko":
        warnings.append("Holdings are from CoinGecko. The latest 8-K didn't parse, so the dollar reserve isn't shown.")

    story = {"m1": [], "q1": []}
    public_model = None
    if model:
        regime = model["regime"]
        for key in ("m1", "q1"):
            story[key] = write_story(mark, parity, mnav, model["targets"][key], regime, analyst)
        public_model = _public_model(model, quote)

    try:
        news = await feed.news(treasury if isinstance(treasury, dict) else None)
    except Exception as exc:
        log.warning("news failed", exc_info=True)
        warnings.append(f"News didn't load ({exc.__class__.__name__}).")
        news = []

    return {
        "updated_at": _now(),
        "warnings": warnings,
        "quote": quote,
        "treasury": treasury_out,
        "model": public_model,
        "street": analyst,
        "earnings": earnings,
        "story": story,
        "news": news,
        "sentiment": tape_sentiment(news, "mstr"),
        "events": {"earnings": next_earnings},
        "chart": chart,
        "desk": desk.id,
        "desk_meta": desk.public(),
        "factor": None,
        "assumptions": ASSUMPTIONS,
        "btc_fallback": btc_px if not btc_leg else None,
    }


async def _dashboard_nasdaq(feed: Feed, desk: Desk) -> dict:
    """TSLA and every generic desk: the stock against the Nasdaq 100 and rates, with Tesla extras only for TSLA."""
    warnings: list[str] = []
    fetched_at = time.time()
    sym = desk.symbol
    quotes = await feed.quotes_for(sym)
    daily, market, analyst, earnings = await _gather_nasdaq(feed, desk, warnings)
    next_earnings = await _soft("Next earnings date", feed.earnings_date(sym), warnings, None)
    quarters = await _soft("Tesla quarterly data", feed.tesla_quarters(), warnings, None) if desk.kind == "tsla" else None
    daily, quality = completed_bars(daily or [])
    daily, quality = await _with_provisional(feed, sym, daily, quality, warnings)
    quote = _pack_quote(quotes, fetched_at, sym)
    mark = quote["mark"] or quote["last"]
    qqq_pairs = (market or {}).get("qqq") or []
    macro = {
        "qqq": qqq_pairs,
        "vix": (market or {}).get("vix") or [],
        "dxy": (market or {}).get("dxy") or [],
        "us10y": _scale_yield((market or {}).get("us10y") or []),
    }
    model = None
    chart = None
    factor = None
    if daily:
        try:
            dates = [bar["date"] for bar in daily]
            closes = [bar["close"] for bar in daily]
            qqq = _align(_Series(qqq_pairs), dates)
            yld = _align(_Series([(day, value) for day, value in macro["us10y"] if value and value > 0]), dates)
            model = await asyncio.to_thread(build_model,
                daily, qqq_pairs, macro, mark,
                desk=desk.id, factor_name="Nasdaq", score_factor=False,
            )
            await _finish(feed, desk, model, daily, quality, warnings, next_earnings, quarters, earnings)
            factor = market_link(closes, qqq, yld)
            chart = _daily_payload(daily, model["geom"], "1Y", _events(model), model.get("signal_calls"), (model.get("pricemap") or {}).get("chart_gaps"))
        except Exception as exc:
            log.warning("%s model failed", sym, exc_info=True)
            warnings.append(f"The model didn't run ({exc.__class__.__name__}).")
    else:
        warnings.append("Daily history didn't load, so there is no chart and no model.")

    story = {"m1": [], "q1": []}
    public_model = None
    if model:
        regime = model["regime"]
        for key in ("m1", "q1"):
            story[key] = write_story(mark, None, None, model["targets"][key], regime, analyst)
        public_model = _public_model(model, quote)

    try:
        news = await feed.news_for(desk)
    except Exception as exc:
        log.warning("%s news failed", sym, exc_info=True)
        warnings.append(f"News didn't load ({exc.__class__.__name__}).")
        news = []
    pattern = topic_pattern(sym, desk.name) if desk.kind == "generic" else None

    return {
        "updated_at": _now(),
        "warnings": warnings,
        "desk": desk.id,
        "desk_meta": desk.public(),
        "quote": quote,
        "treasury": None,
        "factor": factor,
        "model": public_model,
        "street": analyst,
        "earnings": earnings,
        "story": story,
        "news": news,
        "sentiment": tape_sentiment(news, desk.id, pattern=pattern),
        "events": {"earnings": next_earnings},
        "quarters": quarters,
        "chart": chart,
        "assumptions": TSLA_ASSUMPTIONS if desk.kind == "tsla" else GENERIC_ASSUMPTIONS,
        "btc_fallback": None,
    }


async def _gather_nasdaq(feed: Feed, desk: Desk, warnings: list[str]):
    results = await asyncio.gather(
        _soft("Daily history", feed.history(desk.symbol, desk.asset), warnings, None),
        _soft("Nasdaq and rates", feed.tsla_market(), warnings, None),
        _soft("Analyst targets", feed.analyst_for(desk.symbol), warnings, None),
        _soft("Earnings", feed.earnings_for(desk.symbol), warnings, None),
    )
    return results


async def _gather_rest(feed: Feed, warnings: list[str]):
    import asyncio
    results = await asyncio.gather(
        _soft("Daily history", feed.daily(), warnings, None),
        _soft("Bitcoin history", feed.btc(), warnings, None),
        _soft("Macro history", feed.macro(), warnings, {}),
        _soft("Analyst targets", feed.analyst(), warnings, None),
        _soft("Earnings", feed.earnings(), warnings, None),
        _soft("Treasury", feed.treasury(), warnings, None),
    )
    return results


async def build_chart(feed: Feed, span: str, desk="mstr") -> dict:
    if span not in RANGES:
        raise ValueError(span)
    desk = _as_desk(desk)
    if span in {"1D", "5D"}:
        bars = await feed.intraday(span, desk.symbol)
        return _intra_payload(bars, span, ((_cache[desk.id].get("model") or {}).get("signal_calls")))
    slot = _cache[desk.id]
    if not slot["bars"] or not slot["geom"]:
        await build_dashboard(feed, desk)
    slot = _cache[desk.id]
    if not slot["bars"] or not slot["geom"]:
        raise RuntimeError("daily history is not available")
    return _daily_payload(slot["bars"], slot["geom"], span, _events(slot.get("model") or {}), (slot.get("model") or {}).get("signal_calls"), ((slot.get("model") or {}).get("pricemap") or {}).get("chart_gaps"))


def pack_quote_event(quotes: dict, symbol: str = "MSTR") -> dict:
    quote = _pack_quote(quotes, time.time(), symbol)
    return {
        "mark": quote["mark"],
        "last": quote["last"],
        "change": quote["change"],
        "change_pct": quote["change_pct"],
        "session": quote["session"],
        "as_of": quote["as_of"],
        "volume": quote["volume"],
        "extended": quote["extended"],
        "open": quote["open"],
        "high": quote["high"],
        "low": quote["low"],
        "fetched_at": quote["fetched_at"],
        "legs": quote["legs"],
        "name": quote["name"],
        "shares": quote.get("shares"),
        "market_cap": quote.get("market_cap"),
        "equity_beta": quote.get("equity_beta"),
        "prev_close": quote.get("prev_close"),
    }

"""Assemble the desk: quotes, history, the model, and the tape."""

from __future__ import annotations

import asyncio
import logging
import time
import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone

from .engine import _Series, _align, analyze, make_drawing, write_story
from .parse import tape_sentiment
from .sources import Feed
from .tsla import build_tsla_stance, market_link
from .swing import build_swing
from .status import build_status
from .rider import build_rider
from .tape import build_tape, reconcile, RECENT
from . import journal
from .forecast import build_forecasts
from .seasonal import build_seasonality
from .sessions import completed_bars
from .provisional import build_bar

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

_cache: dict = {
    "mstr": {"bars": None, "geom": None, "model": None},
    "tsla": {"bars": None, "geom": None, "model": None},
}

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


def _daily_payload(bars: list[dict], geom: dict, span: str, events=(), signal_calls=None) -> dict:
    view = _view(bars, span)
    start = len(bars) - len(view)
    drawing = make_drawing(bars, geom, start, extend=0)   # lines stop at the last bar: no extrapolation
    return {
        "range": span,
        "mode": "daily",
        "markers": [{"time":e["date"], "side":e["side"], "reason":e["reason"], "engine":e.get("engine","swing")} for e in events if e["date"] >= view[0]["date"]],
        "call_markers": {k: [c for c in v if c["time"] >= view[0]["date"]] for k, v in (signal_calls or {}).items()},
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
    keys = {'daily','macro','hist:QQQ:etf','quotes'} if desk == 'mstr' else {'hist:TSLA:stocks','tsla-market','hist:QQQ:etf','quotes:TSLA'}
    stale = sorted(keys.intersection(getattr(feed,'stale_keys',set())))
    quality['failed_refreshes'] = stale
    notes = getattr(feed, 'data_notes', {}).get('daily' if desk == 'mstr' else 'hist:TSLA:stocks') or {}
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


async def build_dashboard(feed: Feed, desk: str = "mstr") -> dict:
    if desk == "tsla":
        return await _dashboard_tsla(feed)
    return await _dashboard_mstr(feed)


async def _dashboard_mstr(feed: Feed) -> dict:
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
            _quality_gate(model, quality, feed, "mstr", warnings)
            if not quality['blocked']:
                _journal("mstr", daily, model)
            model['reconciliation'] = reconcile(model)
            chart = _daily_payload(daily, model["geom"], "1Y", _events(model), model.get("signal_calls"))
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
        public_model = {
            "targets": model["targets"],
            "regime": regime,
            "beta": model["beta"],
            "levels": model["levels"],
            "returns": model["returns"],
            "paths": model["paths"],
            "trend": model["trend"],
            "stance": model["stance"],
            "swing": model["swing"],
            "rider": model.get("rider"),
            "signals": model.get("signals"),
            "reconciliation": model.get("reconciliation"),
            "forecasts": model["forecasts"],
            "seasonality": model.get("seasonality"),
            "data_quality": model["data_quality"],
        }
        public_model["beta"]["equity"] = quote.get("equity_beta")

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
        "desk": "mstr",
        "factor": None,
        "assumptions": ASSUMPTIONS,
        "btc_fallback": btc_px if not btc_leg else None,
    }


async def _dashboard_tsla(feed: Feed) -> dict:
    warnings: list[str] = []
    fetched_at = time.time()
    quotes = await feed.quotes_for("TSLA")
    daily, market, analyst, earnings = await _gather_tsla(feed, warnings)
    next_earnings = await _soft("Next earnings date", feed.earnings_date("TSLA"), warnings, None)
    quarters = await _soft("Tesla quarterly data", feed.tesla_quarters(), warnings, None)
    daily, quality = completed_bars(daily or [])
    daily, quality = await _with_provisional(feed, "TSLA", daily, quality, warnings)
    quote = _pack_quote(quotes, fetched_at, "TSLA")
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
                desk="tsla", factor_name="Nasdaq", score_factor=False,
            )
            _quality_gate(model, quality, feed, "tsla", warnings)
            if not quality['blocked']:
                _journal("tsla", daily, model)
            model['reconciliation'] = reconcile(model)
            factor = market_link(closes, qqq, yld)
            chart = _daily_payload(daily, model["geom"], "1Y", _events(model), model.get("signal_calls"))
        except Exception as exc:
            log.warning("tsla model failed", exc_info=True)
            warnings.append(f"The model didn't run ({exc.__class__.__name__}).")
    else:
        warnings.append("Daily history didn't load, so there is no chart and no model.")

    story = {"m1": [], "q1": []}
    public_model = None
    if model:
        regime = model["regime"]
        for key in ("m1", "q1"):
            story[key] = write_story(mark, None, None, model["targets"][key], regime, analyst)
        public_model = {
            "targets": model["targets"],
            "regime": regime,
            "beta": model["beta"],
            "levels": model["levels"],
            "returns": model["returns"],
            "paths": model["paths"],
            "trend": model["trend"],
            "stance": model["stance"],
            "swing": model["swing"],
            "rider": model.get("rider"),
            "signals": model.get("signals"),
            "reconciliation": model.get("reconciliation"),
            "forecasts": model["forecasts"],
            "seasonality": model.get("seasonality"),
            "data_quality": model["data_quality"],
        }
        public_model["beta"]["equity"] = quote.get("equity_beta")

    try:
        news = await feed.news_for("tsla")
    except Exception as exc:
        log.warning("tsla news failed", exc_info=True)
        warnings.append(f"News didn't load ({exc.__class__.__name__}).")
        news = []

    return {
        "updated_at": _now(),
        "warnings": warnings,
        "desk": "tsla",
        "quote": quote,
        "treasury": None,
        "factor": factor,
        "model": public_model,
        "street": analyst,
        "earnings": earnings,
        "story": story,
        "news": news,
        "sentiment": tape_sentiment(news, "tsla"),
        "events": {"earnings": next_earnings},
        "quarters": quarters,
        "chart": chart,
        "assumptions": TSLA_ASSUMPTIONS,
        "btc_fallback": None,
    }


async def _gather_tsla(feed: Feed, warnings: list[str]):
    import asyncio
    results = await asyncio.gather(
        _soft("Daily history", feed.history("TSLA"), warnings, None),
        _soft("Nasdaq and rates", feed.tsla_market(), warnings, None),
        _soft("Analyst targets", feed.analyst_for("TSLA"), warnings, None),
        _soft("Earnings", feed.earnings_for("TSLA"), warnings, None),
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


async def build_chart(feed: Feed, span: str, desk: str = "mstr") -> dict:
    if span not in RANGES:
        raise ValueError(span)
    if desk not in _cache:
        raise ValueError(desk)
    if span in {"1D", "5D"}:
        bars = await feed.intraday(span, "TSLA" if desk == "tsla" else "MSTR")
        return _intra_payload(bars, span, ((_cache[desk].get("model") or {}).get("signal_calls")))
    slot = _cache[desk]
    if not slot["bars"] or not slot["geom"]:
        await build_dashboard(feed, desk)
    slot = _cache[desk]
    if not slot["bars"] or not slot["geom"]:
        raise RuntimeError("daily history is not available")
    return _daily_payload(slot["bars"], slot["geom"], span, _events(slot.get("model") or {}), (slot.get("model") or {}).get("signal_calls"))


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

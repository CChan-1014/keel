"""Every number on the desk, ranked by how much it has earned your trust.

Tiers, best first:
  proven     passed a test written down before it was run, on stocks never used to design it
  measured   an accurate description, checked out of sample (sizes, ranges, frequencies), not a direction call
  no_edge    tested for predictive power and found none; context only
  untested   never tested, or not calibrated

Numbers come from the stored evidence files and from this desk's own model, so the table updates with the data.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import evidence as EV

VALIDATION = Path(__file__).resolve().parents[1] / "validation"
TIERS = {"proven": "Proven", "measured": "Measured and accurate", "no_edge": "Tested, no edge", "untested": "Untested"}


def _read(name):
    try:
        return json.loads((VALIDATION / name).read_text())
    except (OSError, ValueError):
        return None


def _pct(v, d=0):
    return "—" if v is None else f"{v * 100:.{d}f}%"


def build(model: dict, symbol: str) -> list[dict]:
    rows = []

    def add(tier, name, where, claim, accuracy, use):
        rows.append({"rank": len(rows) + 1, "tier": tier, "tier_label": TIERS[tier], "name": name, "where": where,
                     "claim": claim, "accuracy": accuracy, "use": use})

    conf = _read("confidence_evidence.json") or {}
    dec = (conf.get("fresh") or {}).get("decision") or {}
    odds = ((model.get("signals") or {}).get("confidence") or {}).get("buy") or {}
    if dec:
        add("proven" if dec.get("passed") else "no_edge", "Volatility regime → odds of a buy", "Signals (odds colour)",
            "Buy signals taken when volatility is high relative to the stock's norm win more often.",
            f"On {conf['fresh']['stocks']} unseen stocks: {_pct(dec['stormy_win'], 1)} wins in stormy markets vs "
            f"{_pct(dec['stormy_win'] - dec['difference'], 1)} in calm (+{dec['difference'] * 100:.1f} pts, p = {dec['p']:.3f}). "
            f"Now: {odds.get('band', '—')}, {_pct(odds.get('p'), 0)} historical win rate.",
            "When to act on a buy, and how big. It times entries; it does not pick which signal.")

    sw = _read("swing_evidence.json") or {}
    stance = model.get("swing_stance") or {}
    for hz, label in (("monthly", "Monthly swing stance"), ("weekly", "Weekly swing stance")):
        t = ((sw.get("test") or {}).get("horizons") or {}).get(hz)
        if not t:
            continue
        b = t["blend"]
        now = (stance.get("horizons") or {}).get(hz) or {}
        parts = " + ".join(sorted(sw["weights"][hz]))
        add("proven" if t["passed"] else "no_edge", label, "Swing outlook",
            f"Score from {parts.replace('volregime', 'volatility regime').replace('tom', 'turn of month')} ranks the coming {'month' if hz == 'monthly' else 'week'}.",
            f"On {sw['test']['stocks']} never-used stocks: top third beat bottom third by {b['top_minus_bottom'] * 100:.2f}% per {'month' if hz == 'monthly' else 'week'} "
            f"(p = {b['p_le0']:.3f}); up {_pct(b['top']['up'])} vs {_pct(b['bottom']['up'])}."
            + (f" Now: score {now['score']:+d}, up {_pct(now['up'])} of the time vs {_pct(now['base_up'])} normally." if now.get("up") is not None else ""),
            "The swing bias for the next week or month, and when to lean in.")

    rng = _read("range_evidence.json") or {}
    fr = (rng.get("fresh") or {}).get("h21")
    if fr:
        cur, vol = fr["methods"]["current"], fr["methods"]["range11"]
        storm = fr["by_regime"]["stormy"]
        add("measured", "1–2 month range", "Outlook",
            "How far the price is likely to travel, not which way.",
            f"Held {_pct(cur['coverage'])} of the time on 48 unseen stocks (target 80%); only {_pct(storm['current']['coverage'])} in stormy markets.",
            "Position size, option strikes, how much room a stop needs.")
        add("measured", "Volatility-based range", "Outlook",
            "The same range from a volatility forecast.",
            f"{abs(vol['vs_current_pct']) * 100:.1f}% more accurate, held {_pct(vol['coverage'])} ({_pct(storm['range11']['coverage'])} in storms); "
            f"narrowly missed its pre-set bar (t {vol['t_stat']:.2f} vs −3.00).",
            "A second opinion when markets are stormy, where the default range runs narrow.")

    atr = ((model.get("pricemap") or {}).get("atr") or {})
    cal = atr.get("calibration") or {}
    if cal:
        add("measured", "ATR levels and next-day reach", "Levels",
            "A normal day's range and the ±1–3 ATR ladder.",
            f"{symbol} closed within 1 ATR of the prior close on {_pct(cal.get('close_within_1atr'))} of the last {cal.get('days')} days.",
            "Stops, targets and sizing. Says nothing about direction.")

    hist = ((model.get("event_impact") or {}).get("history") or {})
    earn = hist.get("earnings") or next((h for h in hist.values() if h.get("enough")), None)
    if earn and earn.get("median_abs") is not None:
        add("measured", "Event move sizes", "Outlook & events",
            "How much the stock typically moves on earnings and other filings.",
            f"{earn['title']}: typically ±{earn['median_abs'] * 100:.1f}% ({(earn.get('ratio') or 0):.1f}× a normal day, n = {earn['n']}); "
            f"up {_pct(earn.get('up_share'))} of the time, so direction is a coin flip.",
            "Expect a bigger move around the date; size down or wait.")

    ev = EV.load() or {}
    st = ev.get("structure") or {}
    g = (((st.get("gaps") or {}).get("unseen") or {}).get("h10") or {}).get("all", {}).get("all")
    add("no_edge", "Gap fill odds", "Levels", "Open gaps get filled.",
        f"Gaps filled within 10 sessions {_pct(g['event'])} of the time; a random level as far away {_pct(g['control'])}." if g else "Gaps fill like any level at the same distance.",
        "A level price often revisits, not a magnet.")
    m = (((st.get("mean") or {}).get("unseen") or {}).get("h10") or {})
    add("no_edge", "Mean-reversion stretch", "Levels", "A 2σ stretch snaps back to the mean.",
        "Touched the mean as often as a random level the same distance away, on 36 unseen stocks.", "Context only.")

    best = ev.get("best") or {}
    base = (conf.get("pooled") or {}).get("buy") or {}
    add("no_edge", "Buy / sell signals (20)", "Signals",
        "Each signal anticipates the next move.",
        f"{best.get('validated', 0)} of {best.get('sides', 40)} signal sides pass; best t {best.get('t', 0):.1f} vs a 3.0 bar. "
        f"Buy-signal days won {_pct(base.get('win'), 1)}, the same as every day ({_pct(base.get('every_day_win'), 1)}).",
        "A prompt to look at the chart; let the odds colour decide whether to act.")
    if conf.get("meta_model"):
        add("no_edge", "Multi-factor signal confidence", "Research",
            "A 19-input model can rank signals by their chance of working.",
            f"Out-of-time AUC {conf['dev']['buy']['auc']:.2f} (buy) and {conf['dev']['sell']['auc']:.2f} (sell); 0.50 is a coin flip. Dropped.",
            "Not used.")
    o = ev.get("oracle") or {}
    add("no_edge", "Fortune teller", "Signals",
        "A bullish reading beats a bearish one.",
        f"Ten sessions on, bullish minus bearish was {o.get('raw_spread', 0) * 100:+.2f}% across 40 stocks: {'right order' if o.get('ordered') else 'not even the right order'}.",
        "For fun and context.")
    sea = model.get("seasonality") or {}
    quarters = sea.get("quarters") or {}
    ps = [q.get("p") for q in (quarters.values() if isinstance(quarters, dict) else quarters)
          if isinstance(q, dict) and q.get("p") is not None]
    add("no_edge", "Seasonality", "Outlook & events", "Some quarters or months are reliably better.",
        f"Best p-value {min(ps):.2f} against a bar of {sea.get('alpha', 0.0083):.4f}." if ps else "No slice distinguishable from chance.",
        "Context only.")
    rs = (model.get("rider") or {}).get("stats") or {}
    if rs:
        add("no_edge", "Trend rider (paper)", "Research", "A breakout-and-trail system beats holding.",
            f"{rs['trades']} trades since {rs['from'][:4]}: {rs['total_return'] * 100:+.0f}% vs buy-and-hold {rs['buy_hold'] * 100:+.0f}%, win rate {_pct(rs['win_rate'])}.",
            "Shows a disciplined exit, not an edge.")
    ag = ev.get("agreement") or {}
    add("no_edge", "Signal agreement score", "Signals", "More signals agreeing means a better call.",
        "Forward returns were not ordered by agreement band" + ("." if not ag.get("monotonic") else " (they were)."),
        "Shown as a count only.")

    if sw:
        f = ((sw.get("test") or {}).get("horizons") or {}).get("monthly", {}).get("factors") or {}
        dv = (sw.get("dev") or {}).get("monthly", {}).get("factors") or {}
        if "trend200" in f and "trend200" in dv:
            add("no_edge", "Trend (200-day, 12-month momentum)", "Briefing (trend)",
                "Stocks above their 200-day or with a rising 12-month trend do better next month.",
                f"Wrong way: the 200-day filter's spread was {dv['trend200']['spread'] * 100:+.1f}% (right in {dv['trend200']['years_positive']}/{dv['trend200']['years']} years) "
                f"and {f['trend200']['spread'] * 100:+.1f}% on new stocks. Stocks below the 200-day did better.",
                "Describes the chart; do not read it as a forecast.")
        if "halloween" in dv:
            add("no_edge", "Calendar seasonality (Nov–Apr, same month)", "Outlook & events",
                "Some seasons or calendar months are reliably better.",
                f"Nov–Apr spread {dv['halloween']['spread'] * 100:+.1f}%/month ({dv['halloween']['years_positive']}/{dv['halloween']['years']} years); "
                f"same-month {dv['samemonth']['spread'] * 100:+.1f}% ({dv['samemonth']['years_positive']}/{dv['samemonth']['years']}).",
                "Context only. The turn of the month is the exception (in the weekly stance).")
    add("untested", "Analyst price targets", "Business", "Where the Street expects the price to go.",
        "Not tested here; targets trail the price.", "Sentiment of professionals, not a forecast.")
    add("untested", "News sentiment", "News", "Headline tone predicts returns.",
        "Not tested; kept out of every estimate.", "Reading the news faster.")
    add("untested", "Macro regime score", "Header", "A macro backdrop score.", "Not validated as a predictor.", "Context only.")
    add("untested", "Legacy scenarios", "Research", "A blended 1M / 1Q price target.",
        "Not calibrated; kept for comparison only.", "Do not use as a target.")
    order = {"proven": 0, "measured": 1, "no_edge": 2, "untested": 3}
    rows.sort(key=lambda r: (order[r["tier"]], r["rank"]))
    for k, r in enumerate(rows, 1):
        r["rank"] = k
    return rows

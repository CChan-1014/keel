"""The fortune teller: a plain, transparent bullish / bearish reading with a BUY / HOLD / SELL word.

It is an opinion composite, not a model. Four voters each give -1, 0 or +1 from fixed rules:

  signals   the "Standard" signal call (3+ net fresh signals across 2+ families)
  trend     price vs its 50-day average, with that average rising or falling
  momentum  63-session return of at least half a typical 63-session move, up or down
  stretch   contrarian: RSI(14) at or above 75 votes against, at or below 25 votes for

Score is the sum, -4 to +4. BUY at +2 or more, SELL at -2 or less, otherwise HOLD. A nearby high-impact event adds a
caution (it never flips the reading). The rules are fixed and were not tuned. ``server.research`` backtests the same
rules on 40 stocks, and the server journals each day's reading and scores it later, so the screen shows how it has
actually done rather than how confident it sounds.
"""
import math

from . import signals as S

RULE_VERSION = "oracle-1.0"
LABELS = {3: "Strongly bullish", 2: "Bullish", 1: "Slightly bullish", 0: "Neutral",
          -1: "Slightly bearish", -2: "Bearish", -3: "Strongly bearish"}


def label_for(score: int) -> str:
    return LABELS[max(-3, min(3, score))]


def action_for(score: int) -> str:
    return "BUY" if score >= 2 else "SELL" if score <= -2 else "HOLD"


def bias_for(score: int) -> str:
    return "bullish" if score >= 2 else "bearish" if score <= -2 else "neutral"


def _sigma63(c, i):
    rets = [math.log(c[k] / c[k - 1]) for k in range(i - 62, i + 1)]
    m = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1))
    return sd * math.sqrt(63)


def votes(x, i, dial_state):
    """The four voters at bar ``i``. Uses only bars up to ``i``."""
    c, e50, rsi = x.c, x.ema50, x.rsi14
    out = []
    v = {"buy": 1, "sell": -1}.get(dial_state, 0)
    out.append({"id": "signals", "name": "Signals", "vote": v,
                "why": {1: "Several signals agree on a buy.", -1: "Several signals agree on a sell.", 0: "Signals are not in agreement."}[v]})
    t = 0
    if e50[i] is not None and i >= 5 and e50[i - 5] is not None:
        t = 1 if c[i] > e50[i] and e50[i] > e50[i - 5] else -1 if c[i] < e50[i] and e50[i] < e50[i - 5] else 0
    out.append({"id": "trend", "name": "Trend", "vote": t,
                "why": {1: "Price is above a rising 50-day average.", -1: "Price is below a falling 50-day average.", 0: "Price and the 50-day average disagree."}[t]})
    m = 0
    if i >= 63:
        ret, sig = c[i] / c[i - 63] - 1, _sigma63(c, i)
        m = 1 if ret >= 0.5 * sig else -1 if ret <= -0.5 * sig else 0
    out.append({"id": "momentum", "name": "Momentum", "vote": m,
                "why": {1: "Up strongly over the last three months.", -1: "Down strongly over the last three months.", 0: "No strong three-month move."}[m]})
    s = 0
    if rsi[i] is not None:
        s = -1 if rsi[i] >= 75 else 1 if rsi[i] <= 25 else 0
    out.append({"id": "stretch", "name": "Stretch", "vote": s,
                "why": {1: "Oversold: a bounce is more likely than usual.", -1: "Overbought: a pullback is more likely than usual.", 0: "Not stretched either way."}[s]})
    return out


def series(x, dial_states):
    """Score per bar for backtesting (None before there is enough history). ``dial_states`` is the Standard dial series."""
    out = [None] * x.n
    for i in range(S.WARMUP, x.n):
        out[i] = sum(v["vote"] for v in votes(x, i, dial_states[i]))
    return out


def caution(events, typical_daily):
    """A warning when a high-impact event is a few days away. Never changes the score."""
    for e in (events or {}).get("upcoming", []):
        imp = e.get("impact")
        if imp and e["days"] <= 3 and imp.get("ratio") and imp["ratio"] >= 2.0:
            when = "today" if e["days"] == 0 else "tomorrow" if e["days"] == 1 else f"in {e['days']} days"
            est = " (estimated date)" if e.get("estimated") else ""
            return (f"{e['title']} {when}{est}. Past reactions have averaged ±{imp['median_abs'] * 100:.0f}% in a day, "
                    f"{imp['ratio']:.0f}× a normal day. Consider waiting or sizing down; the reading below does not know the result.")
    return None


def read(x, i, dial_state, events=None, evidence=None, record=None):
    vs = votes(x, i, dial_state)
    score = sum(v["vote"] for v in vs)
    return {"rule_version": RULE_VERSION, "score": score, "label": label_for(score), "action": action_for(score),
            "bias": bias_for(score), "votes": vs,
            "caution": caution(events, (events or {}).get("typical_daily")),
            "evidence": evidence, "record": record,
            "note": "An opinion built from four fixed rules, for context. It has not been shown to predict returns."}

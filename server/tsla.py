"""Tesla desk. Same band outline as the MSTR desk, with Nasdaq and rates in place of bitcoin.

A read votes only when both extremes have 80 finished sessions and a 2-point
median gap on the next 21 sessions, the later-history buy side beats standing
aside, the later-history sell side lags it, and the read is not an 80% copy of
a read already voting. Directions come from this stock's finished months.
"""

from __future__ import annotations

import math

from .engine import STANCE_HORIZON, STANCE_MIN_GAP, STANCE_MIN_N, STANCE_NEED, _beta_fit, _call_label, _ols, _slope_series, quantile

H = STANCE_HORIZON
RULES = (
    ("qqq21", "up", "down", "Nasdaq month"),
    ("rates", "up", "down", "10-year month"),
    ("resid", "hot", "cold", "Versus Nasdaq"),
    ("trend", "up", "down", "63-session trend"),
    ("vol", "hot", "calm", "Realized volatility"),
    ("draw", "near", "deep", "Year high"),
)


def _pct(value: float) -> str:
    return f"{value * 100:+.1f}%"


def _pstdev(xs: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mu = sum(xs) / n
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / (n - 1))


def _rsi(closes: list[float], n: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        change = closes[i] - closes[i - 1]
        gains += max(change, 0.0)
        losses += max(-change, 0.0)
    avg_g, avg_l = gains / n, losses / n
    out[n] = (50.0 if avg_g == 0 else 100.0) if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(n + 1, len(closes)):
        change = closes[i] - closes[i - 1]
        avg_g = (avg_g * (n - 1) + max(change, 0.0)) / n
        avg_l = (avg_l * (n - 1) + max(-change, 0.0)) / n
        out[i] = (50.0 if avg_g == 0 else 100.0) if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def _states(bars: list[dict], qqq: list[float | None], yld: list[float | None]) -> list[dict]:
    closes = [bar["close"] for bar in bars]
    opens = [bar["open"] for bar in bars]
    slope = _slope_series(closes, 63)
    rsi = _rsi(closes)
    rows = []
    for i, close in enumerate(closes):
        state: dict = {"qqq21": None, "rates": None, "resid": None, "trend": None, "vol": None, "draw": None}
        if i >= 21 and qqq[i] not in (None, 0) and qqq[i - 21] not in (None, 0):
            move = qqq[i] / qqq[i - 21] - 1
            state["qqq_value"] = move
            state["qqq21"] = "up" if move >= 0.06 else "down" if move <= -0.06 else "mid"
        if i >= 21 and yld[i] is not None and yld[i - 21] is not None:
            change = yld[i] - yld[i - 21]
            state["rates_value"] = change
            state["rates"] = "up" if change >= 0.30 else "down" if change <= -0.30 else "mid"
        if i >= 63 and closes[i - 21] > 0 and qqq[i] not in (None, 0) and qqq[i - 21] not in (None, 0):
            xs, ys = [], []
            for k in range(i - 62, i + 1):
                if qqq[k] in (None, 0) or qqq[k - 1] in (None, 0) or closes[k - 1] <= 0:
                    continue
                xs.append(qqq[k] / qqq[k - 1] - 1)
                ys.append(closes[k] / closes[k - 1] - 1)
            fit = _ols(xs, ys)
            if fit is not None:
                residual = (close / closes[i - 21] - 1) - fit["beta"] * (qqq[i] / qqq[i - 21] - 1)
                state["resid_value"] = residual
                state["resid"] = "hot" if residual >= 0.15 else "cold" if residual <= -0.15 else "mid"
        if slope[i] is not None:
            state["slope"] = slope[i]
            state["trend"] = "up" if slope[i] > 0 else "down" if slope[i] < 0 else "flat"
        if i >= 20 and all(closes[k - 1] > 0 for k in range(i - 19, i + 1)):
            rets = [math.log(closes[k] / closes[k - 1]) for k in range(i - 19, i + 1)]
            sigma = _pstdev(rets)
            if sigma is not None:
                ann = sigma * math.sqrt(252)
                state["vol_value"] = ann
                state["vol"] = "hot" if ann >= 0.80 else "calm" if ann <= 0.40 else "mid"
        if i >= 251:
            peak = max(closes[i - 251: i + 1])
            draw = close / peak - 1
            state["draw_value"] = draw
            state["draw"] = "near" if draw >= -0.05 else "deep" if draw <= -0.30 else "mid"
        state["rsi_value"] = rsi[i]
        rows.append(state)
    return rows


def _tables(pairs: list[tuple[dict, float]]) -> dict:
    out = {}
    for rule, left, right, _name in RULES:
        left_rets = [fwd for state, fwd in pairs if state[rule] == left]
        right_rets = [fwd for state, fwd in pairs if state[rule] == right]
        ml = None if not left_rets else quantile(left_rets, 0.5)
        mr = None if not right_rets else quantile(right_rets, 0.5)
        out[rule] = {
            "left": left,
            "right": right,
            "n_left": len(left_rets),
            "n_right": len(right_rets),
            "m_left": ml,
            "m_right": mr,
            "gap": None if ml is None or mr is None else ml - mr,
        }
    return out


def _votes(tables: dict) -> dict:
    out = {}
    for rule, table in tables.items():
        if table["n_left"] < STANCE_MIN_N or table["n_right"] < STANCE_MIN_N or table["gap"] is None:
            out[rule] = None
            continue
        if abs(table["gap"]) < STANCE_MIN_GAP:
            out[rule] = None
            continue
        if table["gap"] > 0:
            out[rule] = {table["left"]: 1, table["right"]: -1}
        else:
            out[rule] = {table["left"]: -1, table["right"]: 1}
    return out


def _own_buckets(samples: list[tuple[int, dict, float]], rule: str) -> dict[int, list[float]]:
    buckets: dict[int, list[float]] = {1: [], -1: [], 0: []}
    learned = None
    learned_at = -10**9
    for idx, (i, state, fwd) in enumerate(samples):
        if idx < 500:
            continue
        if learned is None or idx - learned_at >= H:
            usable = [(past, past_fwd) for j, past, past_fwd in samples[:idx] if j + H <= i]
            learned = _votes(_tables(usable)).get(rule)
            learned_at = idx
        vote = 0 if learned is None or state.get(rule) is None else learned.get(state[rule], 0)
        buckets[vote].append(fwd)
    return buckets


def _all_own_buckets(samples):
    buckets = {rule: {1: [], -1: [], 0: []} for rule, *_ in RULES}
    learned, learned_at = None, -10**9
    for idx, (i, state, fwd) in enumerate(samples):
        if idx < 500:
            continue
        if learned is None or idx-learned_at >= H:
            usable = [(past,ret) for j,past,ret in samples[:idx] if j+H <= i]
            learned = _votes(_tables(usable))
            learned_at = idx
        for rule, *_ in RULES:
            mapping = learned[rule]
            vote = 0 if mapping is None or state.get(rule) is None else mapping.get(state[rule],0)
            buckets[rule][vote].append(fwd)
    return buckets


def _keeps_edge(buckets: dict[int, list[float]]) -> bool:
    buy, sell, quiet = buckets[1], buckets[-1], buckets[0]
    if len(buy) < 30 or len(sell) < 30 or len(quiet) < 30:
        return False
    return quantile(buy, 0.5) > quantile(quiet, 0.5) and quantile(sell, 0.5) < quantile(quiet, 0.5)


def _same_vote(samples, left_map, right_map, left_rule, right_rule) -> float | None:
    both = same = 0
    for _i, state, _fwd in samples:
        va = 0 if left_map is None else left_map.get(state[left_rule], 0)
        vb = 0 if right_map is None else right_map.get(state[right_rule], 0)
        if not va or not vb:
            continue
        both += 1
        same += va == vb
    if both < 80:
        return None
    return same / both


def _now(rule: str, state: dict) -> str:
    if rule == "qqq21":
        value = state.get("qqq_value")
        if value is None:
            return "The Nasdaq month is unavailable"
        if state["qqq21"] == "up":
            return f"The Nasdaq 100 is {value * 100:+.1f}% over 21 sessions, past +6%"
        if state["qqq21"] == "down":
            return f"The Nasdaq 100 is {value * 100:+.1f}% over 21 sessions, past -6%"
        return f"The Nasdaq 100 is {value * 100:+.1f}% over 21 sessions, inside ±6%"
    if rule == "rates":
        value = state.get("rates_value")
        if value is None:
            return "The 10-year month is unavailable"
        if state["rates"] == "up":
            return f"The 10-year yield is {value:+.2f} points over 21 sessions, past +0.30"
        if state["rates"] == "down":
            return f"The 10-year yield is {value:+.2f} points over 21 sessions, past -0.30"
        return f"The 10-year yield is {value:+.2f} points over 21 sessions, inside ±0.30"
    if rule == "resid":
        value = state.get("resid_value")
        if value is None:
            return "The Nasdaq residual is unavailable"
        if state["resid"] == "hot":
            return f"Tesla is {value * 100:+.1f} points ahead of its Nasdaq beta this month"
        if state["resid"] == "cold":
            return f"Tesla is {value * 100:+.1f} points behind its Nasdaq beta this month"
        return f"Tesla is {value * 100:+.1f} points versus its Nasdaq beta, inside ±15"
    if rule == "trend":
        if state.get("slope") is None:
            return "The 63-session trend is unavailable"
        word = "rising" if state["slope"] > 0 else "falling"
        return f"The 63-session trend is {word}"
    if rule == "vol":
        value = state.get("vol_value")
        if value is None:
            return "Realized volatility is unavailable"
        if state["vol"] == "hot":
            return f"20-session volatility is {value * 100:.0f}%, above 80%"
        if state["vol"] == "calm":
            return f"20-session volatility is {value * 100:.0f}%, below 40%"
        return f"20-session volatility is {value * 100:.0f}%, between 40% and 80%"
    value = state.get("draw_value")
    if value is None:
        return "The year-high distance is unavailable"
    if state["draw"] == "near":
        return f"The close is {abs(value) * 100:.1f}% under the 252-session high, inside 5%"
    if state["draw"] == "deep":
        return f"The close is {abs(value) * 100:.1f}% under the 252-session high, past 30%"
    return f"The close is {abs(value) * 100:.1f}% under the 252-session high"


def _history(rule: str, table: dict) -> str:
    phrases = {
        ("qqq21", "up"): "Nasdaq months of +6% or more",
        ("qqq21", "down"): "Nasdaq months of -6% or more",
        ("rates", "up"): "Months the 10-year rose 0.30 points or more",
        ("rates", "down"): "Months the 10-year fell 0.30 points or more",
        ("resid", "hot"): "Months Tesla led its Nasdaq beta by 15 points or more",
        ("resid", "cold"): "Months Tesla lagged its Nasdaq beta by 15 points or more",
        ("trend", "up"): "Rising 63-session trends",
        ("trend", "down"): "Falling 63-session trends",
        ("vol", "hot"): "Months with volatility above 80%",
        ("vol", "calm"): "Months with volatility below 40%",
        ("draw", "near"): "Months within 5% of the 252-session high",
        ("draw", "deep"): "Months 30% or more under that high",
    }
    if table["m_left"] is None or table["m_right"] is None:
        return "There is not enough finished history on both sides yet."
    better = table["left"] if table["m_left"] >= table["m_right"] else table["right"]
    worse = table["right"] if better == table["left"] else table["left"]
    better_m = table["m_left"] if better == table["left"] else table["m_right"]
    worse_m = table["m_right"] if better == table["left"] else table["m_left"]
    better_n = table["n_left"] if better == table["left"] else table["n_right"]
    worse_n = table["n_right"] if better == table["left"] else table["n_left"]
    return (
        f"{phrases[(rule, better)]} were followed by {_pct(better_m)} over {better_n} sessions. "
        f"{phrases[(rule, worse)]} were followed by {_pct(worse_m)} over {worse_n}."
    )


def _why_quiet(table: dict, keeps: bool, duplicate: bool) -> str:
    if table["m_left"] is None or table["m_right"] is None:
        return " That sample is still short, so this one does not vote."
    if min(table["n_left"], table["n_right"]) < STANCE_MIN_N:
        return " That sample is still short, so this one does not vote."
    if table["gap"] is None or abs(table["gap"]) < STANCE_MIN_GAP:
        return " The gap is under 2 points, so this one does not vote."
    if duplicate:
        return " It matches a read already voting, so it does not get a second vote."
    if not keeps:
        return " On later months that gap did not beat standing aside, so this one does not vote."
    return ""


def build_tsla_stance(bars: list[dict], qqq: list[float | None], yld: list[float | None]) -> dict:
    closes = [bar["close"] for bar in bars]
    states = _states(bars, qqq, yld)
    samples = []
    for i in range(len(closes) - H):
        if closes[i] <= 0 or states[i]["trend"] is None:
            continue
        samples.append((i, states[i], closes[i + H] / closes[i] - 1))
    tables = _tables([(state, fwd) for _i, state, fwd in samples])
    full_votes = _votes(tables)
    buckets = _all_own_buckets(samples)
    allowed: dict[str, dict | None] = {}
    kept: list[tuple[str, dict]] = []
    duplicate = set()
    for rule, _left, _right, _name in RULES:
        mapping = full_votes[rule]
        if mapping is None or not _keeps_edge(buckets[rule]):
            allowed[rule] = None
            continue
        copied = False
        for earlier, earlier_map in kept:
            share = _same_vote(samples, mapping, earlier_map, rule, earlier)
            if share is not None and share >= 0.80:
                copied = True
                break
        if copied:
            duplicate.add(rule)
            allowed[rule] = None
        else:
            allowed[rule] = mapping
            kept.append((rule, mapping))

    today = states[-1] if states else {}
    rows = []
    net = 0
    for rule, _left, _right, name in RULES:
        mapping = allowed[rule]
        state_name = today.get(rule)
        vote = 0 if mapping is None or state_name is None else mapping.get(state_name, 0)
        net += vote
        rows.append({
            "id": rule,
            "name": name,
            "vote": vote,
            "vote_label": "Buy" if vote > 0 else "Sell" if vote < 0 else "No vote",
            "detail": _now(rule, today) + ". " + _history(rule, tables[rule]) + _why_quiet(
                tables[rule], _keeps_edge(buckets[rule]), rule in duplicate,
            ),
        })
    label = _call_label(net)
    buys = [row["name"] for row in rows if row["vote"] > 0]
    sells = [row["name"] for row in rows if row["vote"] < 0]

    def join(names: list[str]) -> str:
        if not names:
            return "none"
        if len(names) == 1:
            return names[0]
        return ", ".join(names[:-1]) + " and " + names[-1]

    record_rows = {"Buy": [], "Sell": [], "Stand aside": []}
    learned = None
    learned_at = -10**9
    for idx, (i, state, fwd) in enumerate(samples):
        if idx < 500:
            continue
        if learned is None or idx - learned_at >= H:
            usable = [(past, past_fwd) for j, past, past_fwd in samples[:idx] if j + H <= i]
            fresh = _votes(_tables(usable))
            learned = {rule: fresh[rule] if allowed[rule] is not None else None for rule, *_rest in RULES}
            learned_at = idx
        total = 0
        for rule, _left, _right, _name in RULES:
            mapping = learned[rule]
            if mapping is not None and state.get(rule) is not None:
                total += mapping.get(state[rule], 0)
        record_rows[_call_label(total)].append(fwd)

    aside_m = quantile(record_rows["Stand aside"], 0.5) if record_rows["Stand aside"] else None
    blocked_buy = (
        label == "Buy" and record_rows["Buy"] and (
            quantile(record_rows["Buy"], 0.5) < 0
            or (aside_m is not None and quantile(record_rows["Buy"], 0.5) < aside_m)
        )
    )
    blocked_sell = (
        label == "Sell" and record_rows["Sell"] and aside_m is not None
        and quantile(record_rows["Sell"], 0.5) > aside_m
    )
    if blocked_buy or blocked_sell:
        label = "Stand aside"
        summary = (
            f"Buy votes: {join(buys)}. Sell votes: {join(sells)}. "
            "That call did not beat standing aside on the checked history, so the call is stand aside."
        )
    elif not any(allowed.values()):
        summary = (
            "Buy votes: none. Sell votes: none. "
            "None of the Tesla reads kept an edge on later months, so the call is stand aside."
        )
    else:
        summary = (
            f"Buy votes: {join(buys)}. Sell votes: {join(sells)}. "
            f"A buy or a sell needs {STANCE_NEED} votes on the same side, so the call is {label.lower()}."
        )

    def bucket(name: str, rets: list[float]) -> str:
        if not rets:
            return f"no {name.lower()} call on the checked sessions"
        up = sum(1 for value in rets if value > 0) / len(rets)
        return (
            f"{name} on {len(rets)} checked sessions, median next month {_pct(quantile(rets, 0.5))}, "
            f"{up * 100:.0f}% finished higher"
        )

    record = (
        "Exploratory monthly context only. Rule admission and duplicate filtering use the full sample, "
        "so the old combined historical record is not out-of-sample and is no longer presented as performance. "
        "Use the separate causal swing paper-trade ledger for execution results."
    )
    return {
        "label": label,
        "net": net,
        "need": STANCE_NEED,
        "summary": summary,
        "rows": rows,
        "record": record,
    }


def market_link(closes: list[float], qqq: list[float | None], yld: list[float | None]) -> dict:
    """Betas the factor card shows. The yield link is reported even when it is weak."""

    def yield_fit(n: int) -> dict | None:
        xs, ys = [], []
        start = max(1, len(closes) - n)
        for i in range(start, len(closes)):
            if yld[i] is None or yld[i - 1] is None or closes[i - 1] <= 0:
                continue
            xs.append(yld[i] - yld[i - 1])
            ys.append(closes[i] / closes[i - 1] - 1)
        return _ols(xs, ys)

    change = None
    if len(yld) >= 22 and yld[-1] is not None and yld[-22] is not None:
        change = yld[-1] - yld[-22]
    nasdaq63 = _beta_fit(closes, qqq, 63)
    nasdaq252 = _beta_fit(closes, qqq, 252)
    y63 = yield_fit(63)
    y252 = yield_fit(252)

    def pack(fit: dict | None) -> dict | None:
        if not fit:
            return None
        return {"beta": round(fit["beta"], 4), "corr": round(fit["corr"], 4), "n": fit["n"]}

    return {
        "name": "Nasdaq 100",
        "symbol": "QQQ",
        "nasdaq63": pack(nasdaq63),
        "nasdaq252": pack(nasdaq252),
        "yield63": pack(y63),
        "yield252": pack(y252),
        "yield_change_21": None if change is None else round(change, 4),
        "yield_last": None if not yld or yld[-1] is None else round(yld[-1], 4),
    }

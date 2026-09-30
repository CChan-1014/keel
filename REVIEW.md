# KEEL v4 review — 30 September 2026

I ran KEEL v3 end to end (tests, evaluation, production build, live server on both desks), measured why it produced so few signals, added a larger buy/sell signal set, and tested whether any of it predicts returns. The short version:

* **The signal drought was structural.** The swing engine stacks about seven gates and fires on about 1.8% of days (41 setup days in 2,261 for MSTR; 16 executed trades in nine years, 4.9% market exposure). It had no logic at all for ranges, oversold conditions or breakdowns.
* **v4 adds 18 daily signals (36 buy/sell triggers)**, about 115 buy and 150 sell triggers per ticker per year across the set. Every one is causal and prefix-invariant (tested).
* **None of them has a confirmed edge.** That is the main finding, and the product now says so on every screen where a signal appears. More indicators did not produce more predictive power; they produced more noise. Details below.

## What was wrong in v3

| # | Finding | Evidence | Status |
|---|---|---|---|
| 1 | Swing engine almost never signals | Gate funnel: 65% of days fail the EMA21>EMA50 stack, 67% fail ADX/DI, 27% fail the QQQ gate; 41 setups → 16 trades (MSTR), 46 → 14 (TSLA). Recent year: 1 and 0 trades. | Addressed with a wider signal library; the swing engine itself is unchanged and kept as one signal. |
| 2 | Three methods contradicted each other on the same screen | Live MSTR on 30 Sep: Swing engine *Wait*, Trend rider *Long*, legacy monthly vote *Sell*. | New reconciliation block lists every method's call and flags disagreement instead of hiding it. |
| 3 | Trend Rider was computed but never shown | `rider` was built in `build_model` but omitted from `public_model`, so the React panel guarded by `model?.rider` never rendered. Chart arrows appeared with no panel. | Fixed (`service.py`). |
| 4 | `reversal.py` was dead code | Not imported, not tested, not wired. | Removed. Its idea is now the `dip_rebound` signal, which the evidence flags as **wrong way** (below). |
| 5 | One bad provider bar can kill the model | Nasdaq returns bars with open above high on 2023-06-05 for at least 19 of the 74 symbols I downloaded. `validate_bars` raises, so the whole dashboard fails for any such symbol. MSTR and TSLA happened to be unaffected. | New `sanitize_bars`: widens a range to include open/close if the repair is ≤5% of price, otherwise drops the bar; every change is logged and surfaced in `data_quality`. Tested against the real case. |
| 6 | No forward record | History is recomputed from provider data each run; a provider revision silently rewrites past signals. The v3 audit listed this as open item 3. | New append-only SQLite journal (`server/journal.py`, `/api/journal`): each session is logged once, never backfilled, later disagreement is recorded as a *restatement*. |
| 7 | Docs drifted from code | README/AUDIT said 37 tests (45 existed), didn't mention rider/reversal, and said live providers were unverified. | Live feeds verified on both desks today (no warnings). README and this review updated. |
| 8 | Ops papercuts | `start.sh` reinstalled node modules every launch and died with an opaque bind error if the port was taken; SEC user-agent was a hard-coded placeholder contact. | `PORT=` override, port check, conditional `npm ci`; `KEEL_SEC_UA` env var. |

## How the new signals were tested

All numbers are in `validation/signal_evidence.json` and `validation/confirmation.json`, reproducible with `python -m server.research` and `python -m server.confirm` (about 90 and 45 seconds).

**Design.** Signals use textbook parameters and were not tuned. The measure is the forward return from the next open to the close 10 sessions later, minus that stock's own causal, expanding-window average (so a stock that simply rose is not credited). Overlapping events are dropped. Intervals come from a calendar-month block bootstrap because many stocks trigger on the same market-wide days. P-values across the 36 signal sides are Benjamini–Hochberg adjusted. A separate trade-level replay uses one generic plan (stop 2 ATR, target 4 ATR, trail after +1R, time exit, exit on the signal's own sell, 10 bp per side) and compares against a **random-entry null** that keeps the exits and randomizes entry dates.

**Exploratory run: 40 names (MSTR, TSLA, 30 single stocks, 8 ETFs), 2017–2026.**

* No signal side survived multiple-testing correction (smallest adjusted q = 0.81). 19 sides "no edge", 15 "promising, unconfirmed", 2 "wrong way" (dip-rebound buys and death-cross sells: they reliably preceded the opposite of what they imply).
* The equal-weight agreement score does not separate forward returns: Strong buy +0.12% edge (95% CI −0.67% to +0.84%), Strong sell +0.35%. Not monotone.
* A walk-forward gate that lets a signal vote in year Y only if earlier evidence supported it switched almost everything off, which is itself the answer.
* Trend and momentum buys looked modestly positive at trade level (mean +0.13R to +0.18R per trade against random-entry nulls of +0.05R to +0.13R).

**Pre-registered confirmation: 36 tickers never inspected** (`validation/PREREGISTERED.md` was written before they were downloaded; hypotheses and thresholds were not changed afterwards).

| Hypothesis | Result |
|---|---|
| H1 Trend family beats random entries | **Not confirmed.** +0.001R per trade, 95% CI −0.09 to +0.09, p = 0.48 |
| H2 Mean reversion beats random entries (expected to fail) | −0.006R, p = 0.59 |
| H3 Sell triggers precede below-baseline 10-day returns | **Not confirmed.** +0.15%, CI −0.35% to +0.71%, p = 0.32 |
| H4 Agreement score monotone across bands | **No** (spread −0.3%) |

Per signal on the unseen names, the KEEL swing setup was −0.001R per trade against a null of +0.041R; the Donchian, Supertrend and 52-week-high breakouts were at or below their nulls. Two of eleven individual comparisons had p ≤ 0.05 (RS leader 0.04, Bollinger re-entry 0.01). That is roughly what chance produces across eleven looks, Bollinger was in the family whose pooled test failed, and it showed nothing on the exploratory set, so both are candidates for forward tracking only.

**What this means.** The exploratory "trend works" result did not replicate. On this evidence, daily technical triggers on liquid US stocks are useful for *defining entries, stops and sizes consistently*, not for forecasting. The UI therefore labels each signal with its own evidence, shows the agreement score as a count with its measured failure attached, and never averages disagreeing methods into one call.

## Limits that still apply

* **Survivorship and regime.** Both universes are today's liquid names over a decade that included a long bull market. Bullish results are flattered, bearish ones penalized, and failures to replicate are therefore conservative.
* **Adjustment.** Nasdaq history is split-adjusted but carries no adjustment-vintage metadata; dividends are excluded.
* **Costs.** A flat 10 bp per side. No market-impact or borrow model. Short selling is not implemented: SELL means exit or avoid a long.
* **Daily bars.** No intraday fills, no synchronized BTC close for the MSTR factor model, no event calendar (earnings, deliveries, financing, macro releases).
* **Dependence.** Cross-sectional dependence is handled by month-block bootstrapping, not eliminated. Eighteen signals were examined; unadjusted p-values should not be quoted.

## Recommended next steps, in order

1. **Let the journal run.** It now accumulates a genuine forward record from 29 September 2026. After 6–12 months, the forward edge of each signal is the first evidence that cannot be overfit.
2. **Event calendar.** Earnings, Tesla deliveries, ATM/financing filings and macro releases as point-in-time blackouts; then test "hold through event" separately.
3. **Risk layer before alpha.** Portfolio-level volatility targeting, correlation-aware sizing across MSTR/TSLA/QQQ, drawdown brakes, and a slippage model scaled to gap size. These improve what you can control; none depends on prediction.
4. **Different information, not more indicators.** Cross-sectional ranking across a universe, earnings-surprise drift, and options-implied measures have independent literature support. Test each with the same pre-registration pattern before it reaches the UI.
5. **Short side** only after borrow availability and cost are modeled; MSTR and TSLA borrow can be scarce and gap risk is asymmetric.

## Files added or changed

`server/signals.py` (18 signals), `research.py`, `confirm.py`, `fetch_universe.py`, `evidence.py`, `tape.py`, `journal.py`, `test_signals.py`, `test_quality.py`, `indicators.py` (`sanitize_bars`), `service.py`, `sources.py`, `main.py`, `web/src/SignalsPanel.tsx` and related types/styles/chart markers, `start.sh`, `check.sh`, `validation/` outputs and downloaded universes. `server/reversal.py` removed. 67 tests pass; the TypeScript build is clean; both desks load on live data.

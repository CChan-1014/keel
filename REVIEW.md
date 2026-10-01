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


---

## Addendum — rigor upgrade and the signal desk (30 September 2026, evening)

**Research-grade changes** (all in `server/stats.py` and `server/research.py`; reproduce with `python -m server.research`):

* **Factor-adjusted alpha.** Forward returns are now also measured net of market (SPY), size (IWM−SPY) and growth (QQQ−SPY) exposure, using rolling 252-day betas known before the signal bar. Verdicts are judged on this alpha, not raw returns. SPY and IWM are excluded from alpha tests because they are the factors. A prefix-invariance test guards against look-ahead in the betas.
* **Trial ledger** (`validation/trial_ledger.json`): 168 counted statistical looks across three rounds. It feeds the deflated Sharpe.
* **Stricter bar for "Validated"**: factor-adjusted clustered t ≥ 3.0 (Harvey–Liu–Zhu), deflated Sharpe ≥ 0.95, Benjamini–Hochberg q < 0.10, and a positive edge in both holdouts.
* **Result: 0 of 36 signal sides validate.** Best alpha t-statistic 2.4; best deflated Sharpe 0.15. Only one side is reliably backwards: buying EMA50 crosses (t = −2.6).
* **Label rule changed after seeing results.** "Wrong way" now requires a clustered t ≤ −2 so the label agrees with the t shown beside it. Previously a bootstrap p-value could label RSI(2) buys "wrong way" at t = −0.9. This changed display labels only; no signal or trigger changed.
* **The pre-registered confirmation set is now consumed.** Its results were read, so it cannot serve again as a pristine holdout. New hypotheses (for example MSTR's bitcoin premium) need a fresh unseen set.

**Sensitivity dial** (`signals.py`: `DIAL`, rules fixed before evaluation). A signal is "fresh" for 3 sessions after it fires.

| Setting | Rule | Calls per stock per year (buy / sell) | 10-session edge vs baseline, buy / sell |
|---|---|---|---|
| Strict | KEEL swing setup or exit | 2.8 / 10.0 | +0.36% / +0.17% (CIs span zero) |
| Balanced | 3+ net fresh triggers from 2+ families | 6.0 / 11.7 | +0.17% / −0.09% (CIs span zero) |
| Active | any net surplus of fresh triggers | 27.5 / 33.9 | −0.08% / +0.18% (CIs span zero) |

More frequent calls are available, and the UI shows what they have historically cost: activity rises about tenfold from Strict to Active while the measured edge stays indistinguishable from zero. On MSTR and TSLA alone (names the earlier KEEL work looked at, so in-sample), Strict buys averaged +6.7% over baseline across only 38 events, with no interval computed; treat that as a hypothesis to watch in the journal, not a result.

**UI.** The Signal desk shows the selected setting's call with its drivers and measured cadence, fresh-trigger cards with stop, target and share size (2 ATR / 4 ATR plan, editable account and risk), a 60-session grid of every trigger with the three settings' calls as bars, filters by family and state, and the evidence behind each signal. While data is blocked, calls are suspended and the missing session is named.


---

## Addendum — Q3/Q4 view, 1–2 month outlook, seasonality (30 September 2026, night)

* **1–2 month outlook** (`forecast.py`, `OutlookPanels.tsx`). Adds a 42-session horizon and a 5-year calibration window for horizons of 42+ sessions so an empirical band can be built (it previously needed 20 non-overlapping outcomes and could not). Each window shows an 80% empirical range from past forecast errors, a ±1σ range at recent volatility, the measured coverage, and the scheduled events inside the window. The central estimate is "no change" because no directional edge was confirmed. This also fills in the 63-session band that v3 withheld.
* **Seasonality** (`seasonal.py`). Each calendar quarter and the "same dates in earlier years" windows (next 21 and 42 sessions) are compared with the average window over the whole history, so a stock that simply rose is not credited. Six slices are examined, so a pattern needs p < 0.0083 (Bonferroni) to be called distinguishable. Result for both desks: none is. TSLA Q3 and Q4 average about 5 points above an average quarter, at p ≈ 0.67 and 0.68 on 9 and 10 years. A unit test plants a real quarterly effect in synthetic data and confirms the check detects it, so the verdict is not just a test that cannot see anything.
* **Tesla quarterly trend** (`tesla_quarters.py`). GAAP revenue, margins and net income from SEC XBRL (Q4 derived as full year minus Q1–Q3); deliveries, production and storage from the delivery releases Tesla furnishes as 8-K exhibits. The delivery release also announces the earnings date, so the Q3 date is confirmed when it is published (expected 2 October). Until then the date shown is Nasdaq/Zacks's algorithmic estimate and is labelled as such. One 2024 release (Q1) does not parse, so Q1 2025 has no year-over-year delivery figure.
* **Not done:** the Street's Q3 delivery consensus (published on Tesla's investor site) is not fetched, and there is no price-reaction model for earnings or deliveries.


---

## Addendum — signal presentation, provisional bars and removal of projected lines (30 September 2026, late night)

* **Provisional daily bar** (`provisional.py`). Nasdaq's daily history can post the newest session hours after the close, which suspended swing, rider and signals even though the finished session was already in the 5-minute feed. Measured against official bars on both desks: high, low and close agree within about 0.2%, the first 5-minute open can differ from the official opening print by up to ~1%, and the feed's volume is 22–38% low. So the newest session is now built from regular-session 5-minute bars, flagged provisional, never journaled, and replaced automatically when the official bar posts. Volume is rescaled by the recent official/5-minute ratio only when that ratio is stable (coefficient of variation ≤ 15%: true for MSTR at about 1.7×, false for TSLA, whose ratio ranged 0.5–1.3 across sessions). Where it is not stable, volume is assumed average, which keeps volume-gated signals (breakouts, gaps, climaxes, 52-week highs) quiet for that day instead of guessing. Desks are only suspended now when data is genuinely stale or a feed has failed.
* **Projected lines removed.** Trend, regression and support/resistance lines previously extended 21 sessions into the future; the legacy "1M base/high/low" lines were drawn even on intraday charts; and a "historical median" path was projected forward. None of this beat "no change" in testing. Lines now stop at the last bar, and the legacy overlays and old paper-trade arrows sit behind an off-by-default "Old model overlays" toggle. An optional "1–2M range" layer draws the empirical ranges instead. A unit test guards against forward extrapolation; it caught a hard-coded +5/+10/+15 session extension in the regression line.
* **Signals on every chart.** BUY/SELL arrows for the selected frequency setting now appear on daily and intraday charts (on intraday charts at the close of the day they fired).
* **Signal panel rewritten for clarity.** Frequency settings renamed Selective / Standard / Frequent with their approximate yearly count; a plain-language verdict card; every signal explained in everyday words; a single dated signal list (replacing the grid of squares) with buy plans shown inline for recent buys; evidence and method disagreement moved under "How reliable are these signals?".
* **Operational fix.** uvicorn waited on open browser event streams during shutdown, so restarted servers lingered and several processes shared one port, serving a mix of old and new code. `start.sh` now sets `--timeout-graceful-shutdown 3`.

---

## Addendum — feed-cache cancellation bug (1 October 2026)

A bug in the original `Feed.cached` made the server permanently return HTTP 500 after an ordinary browser reload. Concurrent requests share one in-flight fetch; `await task` let one caller's cancellation (a closed tab, a reload, switching desks) cancel the fetch for everyone, and the clean-up only ran on ordinary exceptions, so the cancelled task stayed registered and every later request for that feed received `CancelledError` until the server restarted. In the browser this looked like repeated `ASGI callable returned without completing response` errors and a reconnect storm on the live stream.

Fixed by shielding the shared fetch from individual callers and always unregistering it in a `finally`. Four unit tests cover it (a cancelled caller does not cancel the shared fetch; a cancelled fetch does not poison the key; a failed refresh keeps the previous copy; a first-ever failure is not cached). Verified end to end: 150 requests opened and abruptly closed against a running server produced no errors, and the dashboards and live stream answered normally afterwards (0.03–0.17 s warm). 96 tests pass.


---

## Addendum — KEEL as a system (1 October 2026)

**What was added.** A desk registry (`desks.py`) so any ticker can be a desk; generic desks share one pipeline with TSLA (`service.py`); a Command Center, alert engine (`alerts.py`), alert center, toasts and notifications; an events module (`events.py`); and the fortune teller (`oracle.py`). 121 tests pass; the web app typechecks and builds.

**Measured event reactions** (close-to-close on the first session that could trade on the filing, from SEC 8-Ks):

| Stock | Event | Events | Typical move | vs a normal day | Up |
|---|---|---|---|---|---|
| TSLA | Earnings | 34 | ±9.1% | 5.1× | 41% |
| TSLA | Deliveries report | 34 | ±5.3% | 3.0× | 53% |
| MSTR | Earnings | 17 | ±4.2% | 1.2× | 35% |
| MSTR | Monday bitcoin-update 8-K | 106 | ±3.3% | 0.9× | 55% |

TSLA moves sharply on its own results and deliveries; MSTR's reaction to earnings and to its weekly bitcoin purchases is barely different from a normal day for a stock that volatile. Direction is not predictable from any of this: the share of up moves sits near half.

**Do events widen the one-month range? Not measurably.** Using each stock's own ordinary volatility (event days excluded, measured before each window), one-month windows containing TSLA earnings were 1.03× as wide as windows without (the model predicted 1.24×); deliveries 0.82× (predicted 1.11×); MSTR earnings 0.90× (predicted 1.05×). A first version of this check, using trailing volatility that included earlier earnings spikes, was biased and was corrected before drawing any conclusion. Because the widening is not supported, the outlook keeps the calibrated range as the default and shows the widened range only as an "event stress case" labelled a what-if.

**Fortune teller backtest (40 stocks, 2017–2026, 10 sessions, versus each stock's own average).** Bullish readings: −0.07% (95% CI −0.68% to +0.62%); neutral −0.22%; bearish +0.19% (the wrong direction). Bullish minus bearish: −0.26% raw, +0.14% net of market, size and growth exposure; the readings are not ordered. No edge. The reading is therefore presented as context, with this backtest and a live scorecard beside it. Trial ledger: 176 statistical looks.

**Other changes.** Trendlines more than 30% from today's price are no longer drawn (a TSLA "support" line sloped down to $160 against a $355 stock). `settings.save` now keeps the previous value when given an invalid one. Mutating endpoints refuse cross-origin requests.

**Limits.** Event classification relies on SEC item codes (MSTR's Monday bitcoin updates are inferred from 8-Ks filed on Mondays with items 7.01 or 8.01). SEC history covers roughly the last 8 years for these names. Earnings dates for upcoming quarters are Nasdaq/Zacks estimates until the company announces them. Macro events are limited to Fed decisions (from federalreserve.gov) plus events you add. Alerts run only while the server runs.


---

## Addendum — gaps, mean reversion and ATR levels (1 October 2026)

**The idea tested:** "when a stock gaps, the gap tends to get filled." Definitions were fixed first (`gaps.py`): a gap is an open at least 0.5 ATR from the previous close; it fills when price trades back to that close.

**Descriptive result, 40 stocks 2017–2026 (14,463 gaps):** 25% fill the same day; of those still open at the gap day's close, 62% fill within 10 sessions and 83% within 60 (median 4 days). It depends sharply on size: gaps of 0.5–1 ATR fill 66% within 10 sessions; 1–2 ATR 54%; **2+ ATR only 23%** (median 31 days, 15% never). Down gaps fill more reliably than up gaps (3% never fill versus 10%).

**But it is mostly geometry.** Price revisits any nearby level within days, so each gap was compared with random levels at the same distance in ATRs, taken on ordinary days of the same stock. 10-session fill rate versus the random-level control:

| Gap size | Gaps (40 stocks) | Random level | Gaps (36 unseen stocks) | Random level |
|---|---|---|---|---|
| 0.5–1 ATR | 66% | 66% | 66% | 66% |
| 1–2 ATR | 54% | 53% | 52% | 53% |
| 2+ ATR | 23% | 29% | 22% | 29% |

A gap is not a magnet, and large gaps are filled *less* often than a random level (down gaps of 2+ ATR: 22% versus 33% on the first set, 18% versus 30% on the second). The result replicated on stocks not used to design the study.

**Mean reversion.** After a first close 2σ from the 20-day mean, price touched the mean within 10 sessions 34% of the time after a drop and 27% after a spike, equal to the random-level control (34% and 27%); on the unseen stocks 36% and 29% against controls of 34% and 29%, within two points. A stretch is not a snap-back signal.

**New signals** (`gap_fill`: fade a gap still open at the close; `zscore`: 2σ stretch from the mean; rule version `signals-1.1`, now 20 signals). Over 10 sessions on the unseen stocks, no edge: gap fade buys +0.15% net of market (t 1.4), sells −0.04%; z-score buys −0.14%, sells +0.17% (t 2.2). As trades, the gap fade made +0.005R against +0.031R for random entries (p 0.97). Verdicts: 0 of 40 signal sides validated; best t-statistic 2.4 against the 3.0 bar. Trial ledger: 205 looks.

**What shipped.** A Price Map card (open gaps with fill level, distance in ATR, the measured odds and the control; a mean-reversion gauge with the same honesty; an ATR ladder of ±1–3 ATR, the ordinary next-day reach, trailing stops and the EMA21 ± 2 ATR band), chart layers for gap levels and the ATR ribbon, and an alert when a gap of at least one ATR is still open at the close. ATR is shown as an average daily *range*: the close stayed within 1 ATR of the previous close on about 88% of days for MSTR, and the full day's range on about 76%.

**On the reference chart you shared.** Its results table (94% win rate, 7.6×10¹⁰ % return, 637 round trips from one starting balance) cannot be real performance. That pattern comes from compounding the whole balance on every trade with no costs or slippage, and often from indicators that redraw past signals once the outcome is known. This system's backtests do the opposite on purpose: fixed rules, next-open fills, costs, random-entry controls and unseen stocks, and they report much smaller numbers.


---

## Addendum — v6: range accuracy, one-screen briefing, load-time fixes (1 October 2026)

**Accuracy: where it can honestly be gained.** Direction has shown no confirmed edge on this project (0 of 40 signal sides). The *size* of future moves is different: volatility clusters and reverts to its norm, and that is measurable. So this round tested whether a volatility forecast gives more accurate 1–2 month ranges than the shipped one (the 10th–90th percentile of the adaptive estimate's own past errors over 3–5 years). Scoring used the Gneiting–Raftery interval score for an 80% range, which rewards narrow ranges and penalizes misses ten-fold, plus coverage by volatility regime. Code: `server/volmodel.py`, `server/range_study.py`; evidence: `validation/range_evidence.json`; plan and result: `validation/PREREGISTERED_RANGES.md`.

* **Round 1, textbook settings** (EWMA λ 0.94, decay 0.985): on 36 held-out stocks at 21 sessions only 1.4% better (t −1.9 against a −3 bar). **Failed.** What it revealed: the shipped range covers only 62–68% in stormy markets, and the textbook model swings the other way (88–90% in storms, ~72% in calm). Volatility reverts faster than 0.985 implies.
* **Round 2, `range-1.1`** (decay 0.92, λ 0.97, 3-year norm, normal quantiles), chosen from a 40-configuration grid on the 76 previously used stocks and pre-registered *before* 48 never-used stocks were downloaded. On those 48 stocks at 21 sessions: interval score 5.3% lower than the shipped range, better on 37 of 48 stocks, coverage 84% / 82% / 88% in calm / normal / stormy markets against 82% / 75% / 71% for the shipped range. At 42 sessions it was 6.9% better (t −3.9, 40 of 48 stocks). **But it missed all three pre-set bars at 21 sessions by a hair**: t −2.99 (needed ≤ −3.00), coverage 83.4% (needed ≤ 83%), stormy coverage 88.1% (needed ≤ 88%). **Failed, and recorded as failed.** The shipped range stays the default; no third round will be run on these data.

**What shipped from it.** The outlook still leads with the shipped range, now drawn as a bar with today's price, and shows the volatility range beside it as a labelled alternative. Under both sits the *measured* coverage of each in today's volatility regime on the 48 unseen stocks: for example, when volatility is stormy the default range has held only 71% of the time. The desk header shows the regime (calm / normal / stormy, as a multiple of the stock's 3-year norm).

**UI.** The desk had about 13 cards in one sidebar, several giving different verdicts. Now:
* **Briefing strip** under the price: signals, fortune teller, trend, 1-month range and next event in one row, with one sentence saying whether the methods agree ("Leaning bearish", "Mixed: the methods disagree") and that none has a proven edge. It adds no new model; it summarizes the existing ones.
* **The side column** holds only the fortune teller and the signals.
* **Tabs** for everything else: Levels (price map, market and levels), Outlook & events, Business (Tesla quarters / MSTR treasury, Nasdaq link, Street and earnings), News, Research (trend rider, swing plan, what-if slider, legacy scenarios, monthly votes). The tab is remembered.
* Gap odds condensed to one line per gap; volatility no longer printed with a "+" sign; each section is isolated, so one bad field shows a note instead of blanking the page.

**Reliability fixes found while testing.**
* *Stale page after updates:* the page was served without cache headers, so browsers kept showing old versions. The page is now always revalidated; hashed bundles are cached for good.
* *Pages stuck on "Pulling the tape":* after a restart the overview request waited up to 45 s, and each tab holds open live streams; with the browser's ~6 connections per site, the desk's own data request queued behind them. The overview now returns within 3 s and fills cards as desks finish; a desk's live stream pauses while its tab is in the background ("Paused in background") and reconnects with fresh data when shown.
* *Duplicate work at start-up:* the engine, the overview and the desk page each built the same desk at once. Builds are now single-flight per desk. Cold TSLA page: 35+ s → about 6 s.
* *Forecast speed:* the forecast table refitted the same trend lines once per horizon at every bar. Prefix-sum fits give the same numbers (max difference 5×10⁻¹¹, no change in any model selection) about 5× faster.

Tests: 142 pass (`server/test_ranges.py` adds causality, regime, interval-score, rolling-fit, cache-header, single-flight and failed-decision checks).


---

## Addendum — signal confidence, odds colours and the metric scorecard (1 October 2026)

**The request:** optimize the buy/sell signals so that following them mostly wins, colour each signal by confidence, and rank every metric by significance and accuracy.

**First, what "mostly win" means.** Win rate is mostly set by the exit plan: a tight target with a wide stop wins often and loses big. So every signal day was scored with symmetric barriers. Enter at the next open; a BUY wins if price reaches +2 ATR before −2 ATR within 20 sessions (stop first if both are touched on one bar), otherwise the sign at the 20th close decides. A random entry wins about half the time, so only lift above that counts. Code: `server/confidence.py`, `server/confidence_study.py`; evidence: `validation/confidence_evidence.json`; plan and result: `validation/PREREGISTERED_CONFIDENCE.md`.

**What failed (development, 76 used stocks, walk-forward by year).**
* A 19-input logistic meta-model (agreement, trend, market, momentum, RSI, stretch, volume, volatility, signal families): out-of-time AUC **0.491 (buy), 0.498 (sell)**. Its most confident fifth won *less* often than its least confident fifth. Dropped.
* The signals themselves: BUY signal days won 54.6%, exactly the rate of every day (54.6%); SELL days 45.5% against 44.8%. They do not pick better days than a random entry.

**What passed.** One input was stable in 9 of 10 years: the volatility regime (forecast daily volatility ÷ the stock's 3-year norm). Long entries win more often when volatility is high, on signal days and on ordinary days alike. Pre-registered and tested once on the 48 never-used stocks:

| BUY signal days | Win rate | n |
|---|---|---|
| Stormy (≥ 1.25× norm) | **59.0%** (95% CI 54.7–63.3%) | 5,502 |
| Calm (< 0.8×) | 51.6% | 9,674 |
| Difference | **+7.4 pts** (CI +2.2 to +13.0), month-block p = 0.004 | |

From 2023 only: +7.7 pts, p = 0.016. **Passed.** Within each regime, signal days won about as often as every day (H3), so the edge is in *when* you act, not in which signal fired. SELL signals won most often in calm markets (48.6%) but under 50% in every regime: in this mostly rising period a sell was a reason to tighten a stop, not a bet on a fall.

**Caveats.** The fresh stocks cover the same calendar years as the development set, and the effect is partly market-wide (rebounds after the 2018, 2020, 2022 and 2025 sell-offs), so a long bear market like 2008 would test it harder than this sample can. Higher win rates in stormy regimes come with larger ATR-sized losses when they fail; size positions by ATR.

**What shipped.**
* **Odds colours.** Every signal (chart arrows, signal log, the verdict card, the briefing and the overview cards) carries its measured odds: the win rate of that side's signals in today's volatility band, pooled over all 124 stocks. Grades were fixed before the UI was built: High ≥ 58% (bright), Good 55–58%, Fair 52–55%, Low < 52% (grey). Arrow size grows with the grade. A low-odds signal no longer counts toward the briefing's lean.
* **Odds table** in the signals panel (win rate and average R by volatility band, both sides), with the test result beside it.
* **Scorecard tab** (first tab): every metric ranked in four tiers. *Proven*: the volatility-regime odds. *Measured and accurate*: the 1–2 month range, the volatility range, ATR reach and event move sizes. *Tested, no edge*: gap fills, mean-reversion stretch, the 20 signals, the multi-factor model, the fortune teller, seasonality, the trend rider and the agreement score. *Untested*: analyst targets, sentiment, the macro score and the legacy scenarios. Each row shows its claim, its measured accuracy with live numbers, and what to use it for.

**How to follow it.** Act on buy signals when their colour is Good or High (volatility at or above normal), size each position so a 2-ATR stop risks a fixed small share of the account, and treat grey (low-odds) arrows as information only. Expect roughly 55–61% wins on those trades over time, not "mostly win" on every one, and expect losing streaks.

Tests: 145 pass.


---

## Addendum — weekly and monthly swing stance; critique of the trend and seasonality views (1 October 2026)

**Critique of the previous round.** (1) Sell colours were graded on an absolute scale (did price fall 2 ATR first?). In a decade where stocks mostly rose, every sell scored under 52%, so all sells were grey. (2) The odds came from one slow input, the volatility band, so neighbouring signals shared a colour: honest but uninformative. (3) The "Standard" dial fires about 16 calls a year, most of them low-odds. (4) The briefing counted "price below its 50/200-day" as bearish, which this round shows has been the wrong way.

**Research: weekly and monthly swing factors** (`server/swing_factors.py`, `server/swing_study.py`, evidence `validation/swing_evidence.json`, plan `validation/PREREGISTERED_SWING.md`). Eight factors were taken from the literature with their published signs: 12-1 month time-series momentum, the 200-day trend, the market's 200-day trend, short-term reversal, the Nov–Apr season, the turn of the month, same-calendar-month seasonality and the volatility regime. Outcome: return from the next open over 5 or 21 sessions, minus the stock's own causal average.

Development (124 used stocks, 2017–2026). Monthly spreads: 200-day trend −113 bp (right in 0 of 10 years), 12-month momentum −85 bp (1/10), Nov–Apr −102 bp (3/10), same month +19 bp (4/7), **reversal +145 bp (10/10)**, **volatility regime +358 bp (7/10)**. Weekly: the **turn of the month** +38 bp (7/10), reversal +12 bp (7/10), volatility +57 bp (9/10). Trend and calendar seasonality did not predict the next week or month for single stocks in this period; trend pointed the wrong way. The inclusion rule (literature sign and at least 6 good years) and equal weights were coded before the test.

**Pre-registered test** on 62 stocks never downloaded before (64 listed; BK and MMC returned no data):

| Blend | Top third minus bottom third | 95% CI | p | Up-rate top / bottom |
|---|---|---|---|---|
| Monthly (reversal + volatility) | **+1.92% per month** | +0.53 to +3.32% | 0.0045 | 60% / 52% |
| Weekly (reversal + turn of month + volatility) | **+0.68% per week** | +0.13 to +1.22% | 0.0045 | 56% / 53% |

**Both passed.** On the new stocks the trend factors again pointed the wrong way (200-day: 0 of 10 years) and reversal held in 10 of 10.

**Caveats.** Same calendar years as the development data, so a long trending bear market is under-represented. The blend is largely "buy after a drop, especially when volatility is high", which wins often and loses hard in a crash that keeps going. Size by ATR. Excess returns are before costs; at weekly frequency a 0.1% round trip is a meaningful share of a 0.68% edge.

**What shipped.**
* **Swing Outlook card** (top of the side column): next week and next month, each graded by the measured up-rate at today's score against a normal period (≥ +5 pts strong bullish, ≥ +2 bullish, within ±2 neutral, ≤ −2 bearish, ≤ −5 strong bearish), a score meter, the votes that make it up, and a panel explaining why trend and seasonality are excluded.
* **Briefing** headline now comes only from the two tested stances. Daily signals, the fortune teller and the chart trend are listed as context, not votes.
* **Chart layer "Swing"** (cycles weekly → monthly → off): coloured dots where the weekly or monthly grade turns bullish or bearish, about 13–16 weekly calls a year per stock, alongside the daily arrows. The stance itself updates every week.
* **Sell colours:** low-odds sells are now dim red rather than grey, and the swing grades are relative to normal, so a bearish week or month is as visible as a bullish one.
* **Scorecard:** monthly and weekly stances are "Proven"; the 200-day/momentum trend and calendar seasonality are listed under "Tested, no edge" with their wrong-way numbers.

Tests: 148 pass.


---

## Addendum — Crypto desk and DCA timing research (1 October 2026)

**Scope.** A separate Crypto page (nav tab "Crypto") for SOL by default, plus BTC, ETH and 13 other coins. Data from keyless public endpoints: Binance spot and USD-M futures (daily candles, perp taker volume, 8-hour funding, daily premium index, ~30 days of open interest, long/short ratios and taker flow), and OKX (recent filled liquidations). Coinglass-style heatmaps are proprietary model estimates; KEEL builds its own estimate and labels it as such.

**Method critique, before any result was used.** Two metrics were discarded during development because they mechanically favour "buy after a drop": (1) signal-day price against the window's average price (the window holds the earlier, higher prices), and (2) forward return against the same quarter's average forward return (a mid-quarter dip drags down the earlier days' forward returns). The metric kept compares a signal day's forward return with that of non-signal days; 64 random-walk simulations score every rule within ±0.4%. Code: `server/crypto_data.py`, `server/crypto_study.py`; plan and result: `validation/PREREGISTERED_CRYPTO.md`.

**Results.** Rules were chosen on BTC and ETH, then tested once on SOL and 13 other coins (30-day forward return vs other days):

| Rule | Test coins | Verdict |
|---|---|---|
| Close above the 50-day | **+8.0%** (CI +3.6 to +12.6), p < 0.001 | **passed** (bull regimes +9.9%) |
| Close below the 20-day | −7.1% | worse entries |
| Negative funding | **−4.8%** | worse entries |
| Crash day on heavy volume (liquidation flush) | **−4.1%** | worse entries |
| Low funding | −2.1% (CI spans 0) | no clear effect |
| High funding | +11.8% | momentum, not "overheated" |
| SOL alone, above the 50-day | +14.4% (CI −7.5 to +38.3) | same direction, too few years |

In these data crypto trended: buying strength beat buying dips, and the popular "buy negative funding / buy the liquidation flush" entries were followed by worse returns. **But** a weekly DCA tilted 1.5×/0.5× by the 50-day finished a rolling year no better than the same tilt on random prices (−5.2% vs −4.8%), so the 30–90-day edge does not change a one-year DCA. The page therefore recommends a steady base DCA and uses the trend only to steer an optional extra from a reserve.

**What shipped.**
* **DCA conditions** with a grade (Good time to add / OK to add / Steady DCA only / Falling knife), the measured 30-day edge of today's state, and a bull-regime check (close above a rising 200-day), which states plainly when the user's bull-market view is not yet in the price trend.
* **This week's plan**: a base weekly amount always, plus an extra from a reserve on Good (50%) or OK (25%) days.
* **Evidence table**: every condition, whether it is active now, its 30- and 90-day edges with intervals, and a badge (pre-registered and passed / pre-registered / measured but not pre-registered).
* **Funding**: current 8-hour rate, annualised, percentile against the past year, 90-day bar chart.
* **Positioning** (live, untested): open interest with 24h/7d change, long/short account and top-trader ratios, 24h taker buy share, perp vs index.
* **Estimated liquidation map**: positions opened as hourly open interest rose (split by taker flow, spread over 5–100× leverage), removed once price traded through their liquidation price or as open interest fell; the largest long and short clusters with their distance.
* **Recent liquidations** (OKX sample): long vs short counts and the latest fills.

**Limits.** About six years of SOL data, two bull cycles. Positioning data cannot be backtested (30-day retention). The liquidation map is a model estimate of positions opened in the last ~3 weeks, not exchange data. Nothing here is investment advice.

Tests: 151 pass.

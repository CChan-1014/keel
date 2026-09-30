# Pre-registered confirmation test (written 2026-09-30, BEFORE any confirmation ticker was downloaded)

**Why.** `signal_evidence.json` was produced on 40 tickers that the developer looked at while building
the signal library. Any pattern noticed there is exploratory. The only clean evidence is a test on tickers
never inspected, with the hypothesis fixed in advance.

**Observation on the exploratory set (not evidence).** Trend / momentum BUY signals showed positive
trade-level expectancy above a random-entry null; mean-reversion signals did not; the equal-weight
agreement score showed no monotone relationship with forward returns.

**Confirmation universe.** 36 liquid US names and ETFs in `server/fetch_universe.py::CONFIRM`, none of
which appear in the exploratory universe. Same sanitizer, same code path, same generic plan
(stop 2 ATR, target 4 ATR, trail after +1R, time exit = signal `hold`, exit on its own SELL), 10 bp per side.

**Hypotheses (each a single pooled test; no per-signal cherry-picking):**

* **H1 (trend family).** For the seven pre-named signals `donchian, supertrend, ma_cross, rs_leader, high52,
  keel_swing, gap`, the average across signals of (mean R per trade − median random-entry-null mean R) is > 0.
  Null: 100 random-entry draws per signal with entries randomized and exits unchanged. Uncertainty:
  calendar-month block bootstrap over the pooled per-trade excess over each signal's null median. Decision: one-sided p < 0.05.
* **H2 (mean reversion).** For `rsi2, bollinger_rev, ibs, dip_rebound`, the same statistic is NOT greater than 0
  (i.e. we expect to fail to reject; reported for completeness).
* **H3 (sell triggers).** Pooled over all 18 signals, SELL triggers are followed (10 sessions, next-open to close)
  by returns below the ticker's causal baseline: mean edge > 0, month-block bootstrap one-sided p < 0.05.
* **H4 (agreement score).** The equal-weight agreement score's forward 10-session edge is monotone across the five
  bands. Expected to fail, as on the exploratory set.

**Reporting rule.** All four results are reported whatever they show. A hypothesis that fails is stated as failed;
the signal family is then presented without an evidence badge. No parameter is changed after seeing these results.

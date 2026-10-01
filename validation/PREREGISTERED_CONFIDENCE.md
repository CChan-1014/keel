# Pre-registered signal-confidence test (written 2026-10-01, BEFORE any signal was computed on the fresh stocks)

**Question.** Can KEEL tell which buy and sell signals are likely to work, so a signal can carry an honest
confidence colour?

**Outcome used everywhere (`server/confidence.py`).** A call day is a session on which at least one of the 20
signals fires on one side. Enter at the next open. A BUY wins if price reaches +2 ATR before −2 ATR within 20
sessions (stop assumed first if both on one bar); otherwise the sign at the 20th close decides. SELL mirrors it.
Symmetric barriers, so a random entry wins about half the time.

**Development findings (76 stocks already used; exploratory, not evidence).**
1. A 19-feature logistic meta-model, fitted walk-forward by year, had out-of-time AUC **0.491 (buy) and 0.498
   (sell)**; its top fifth of predictions won *less* often than its bottom fifth. **Failed; not tested further.**
2. BUY call days won 54.6%, the same as every day (54.6%); SELL call days 45.5% against 44.8%. The signals do not
   pick better days than a random entry.
3. One input was stable: the volatility regime (forecast daily volatility ÷ the stock's 3-year norm, the same
   measure the desk header shows). Long entries won more often when volatility was high, on signal days and on
   every day alike: 52.6% under 0.8×, 55.0% at 1.25–1.6×, 61.9% at 1.6× and above (buy call days). Stormy-minus-calm
   was positive in 7 of 10 years.

**Fresh sample.** The 48 tickers in `server/fetch_universe.py::FRESH`. They were used once, for the range study
(prices and volatility only); no signal, feature or outcome in this file has been computed on them.

**Primary hypothesis (H1).** On the fresh stocks, BUY call days with volatility regime ≥ 1.25 win more often than
BUY call days with regime < 0.8. Statistic: difference in win rate; uncertainty: calendar-month block bootstrap
(2,000 draws). **Pass: one-sided p < 0.05 and the stormy win rate's 95% interval lies above 50%.**

**Secondary, reported whatever they show.**
* H2: the same comparison for call days from 2023-01-01 only.
* H3: within each regime band, BUY call days minus every day (expected ≈ 0: signals add nothing to the regime).
* H4: SELL call days by regime (expected: sells win more often in calm regimes, but below 50% throughout).

**What ships either way.** Confidence colours show the measured win rate of that side's signals in today's
volatility band, pooled over every stock tested, beside the test result. If H1 fails, the colours are labelled
as descriptive and the briefing says the regime effect did not replicate. No band edge (0.8, 1.0, 1.25, 1.6)
or barrier is changed after the fresh results are seen.

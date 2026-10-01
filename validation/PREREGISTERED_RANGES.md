# Pre-registered range test (written 2026-10-01, BEFORE any fresh ticker was downloaded)

**Question.** Is a volatility-forecast range more accurate than the shipped 1–2 month range (10th–90th
percentile of the adaptive estimate's own past errors)?

**Round 1 (failed, kept on record).** `server/range_study.py` tested a textbook configuration
(EWMA λ 0.94, decay φ 0.985, 3-year long-run variance, the stock's own standardized-return quantiles).
On the 36 held-out stocks at 21 sessions its interval score was only 1.4% lower than the shipped range
(t = −1.9 across stocks; the bar was t ≤ −3). Decision: not shipped. What it showed: the shipped range
covers only 62–68% in stormy markets (target 80%); the textbook model over-covers there (88–90%) and
under-covers in calm ones (~72%), so volatility reverts to normal faster than φ 0.985 assumes.

**Round 2 selection (exploratory).** On all 76 previously used stocks (MSTR, TSLA, 38 universe, 36 confirm)
a grid of 40 configurations was compared: φ ∈ {0.985, 0.97, 0.95, 0.92, 0.88} × long-run window
{756, 1260} × λ {0.94, 0.97} × quantiles {normal, own empirical}. Chosen, from the middle of the flat best
region rather than its edge: **φ 0.92, long-run window 756, λ 0.97, normal quantiles** (`range-1.1`).
On those 76 stocks at 21 sessions it scored 0.4044 vs about 0.428 for the shipped range and covered
81% / 81% / 82% in calm / normal / stormy markets. Those numbers are in-sample and are not evidence.

**Fresh sample.** The 48 tickers in `server/fetch_universe.py::FRESH`, none of them used anywhere in this
project before, downloaded after this file was written. Same provider, sanitizer and origins rule
(every h-th session from bar 1260; every method must have a band).

**Primary hypothesis (one test).** At h = 21 sessions on the fresh stocks, `range-1.1`:
1. has a lower mean interval score (80% interval, log units) than the shipped range, with a t-statistic of
   the per-stock mean difference ≤ −3, **and**
2. covers between 77% and 83% of outcomes overall, **and**
3. covers between 72% and 88% in the stormy regime (forecast daily vol > 1.25× the stock's 3-year norm).

**Reported whatever they show:** h = 5, 10, 42; coverage by regime for every method; the number of stocks on
which each method wins.

**Decision.** All three conditions hold → the outlook uses `range-1.1` and labels it with this test's result.
Otherwise the shipped range stays, and this failure is recorded here and in REVIEW.md.
No parameter is changed after the fresh data is downloaded.

## Result (run 2026-10-01, `python -m server.range_study`, `validation/range_evidence.json`)

48 fresh stocks, 21 sessions, 2,701 origins.

| | shipped range | `range-1.1` | bar |
|---|---|---|---|
| Interval score (lower is better) | 0.3635 | 0.3448 (−5.3%) | lower, t ≤ −3 → **t = −2.99, missed** |
| Coverage of the 80% range | 76.5% | 83.4% | 77–83% → **missed by 0.4 pt** |
| Coverage, stormy regime | 71% | 88.1% | 72–88% → **missed by 0.1 pt** |
| Coverage, calm / normal regime | 82% / 75% | 84% / 82% | reported |
| Stocks on which it scores better | | 37 of 48 | reported |

**Decision: failed.** All three conditions missed narrowly, and the rule says a miss is a miss. The shipped
range stays the default. What the data does show, on stocks never used before: the shipped range is too
narrow when volatility is high (71% coverage instead of 80%), and `range-1.1` is slightly too wide
everywhere (83–88%). The outlook therefore keeps the shipped range, shows `range-1.1` as a labelled
alternative with these numbers beside it, and states the measured coverage of each in the current regime.
No third round will be run on these data; a new attempt would need another untouched sample.

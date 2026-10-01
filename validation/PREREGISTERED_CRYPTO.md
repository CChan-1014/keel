# Pre-registered crypto DCA-timing test (written 2026-10-01, BEFORE any rule was computed on the test coins)

**Question.** Which days are better for adding to a crypto DCA position, judged by what the price did next?

**Metric (`server/crypto_study.py`).** For each rule, the forward return from a signal day's close to the close
30 days later, minus the mean forward return of the non-signal days, in all regimes and in bull regimes
(close above a 200-day average that is higher than 30 days earlier, decided from past prices only).
Calendar-quarter block bootstrap. A random-walk simulation (64 runs) scores every rule within ±0.4%.
Two earlier metrics were discarded during development because they mechanically favour "buy after a drop"
rules (see the module docstring).

**Data.** Binance spot daily candles, perpetual taker volume, 8-hour funding and the daily premium index.
Development coins: BTC, ETH. Test coins: SOL, BNB, XRP, ADA, DOGE, AVAX, LINK, DOT, LTC, BCH, NEAR, ATOM, UNI, AAVE.
Open interest, long/short ratios and liquidation data exist only for about 30 days and are not tested.

**Development findings (BTC + ETH, two rounds; exploratory).** 30-day forward edge vs non-signal days:
close above the 50-day +6.9% (CI +2.0 to +11.8; bull regimes +6.7%); trend combo +5.6%; 20-day breakout +4.6%;
7-day momentum +2.5%; **close below the 20-day −5.3% (CI −8.5 to −1.7)**; 7-day dip −4.7%; perp below spot −4.8%;
RSI < 35 −1.6%; crash day (liquidation-cascade proxy) −4.6%; negative funding −0.9% (BTC +4.1%, ETH −6.5%);
low funding +0.0%; high funding +1.8%. In these data, crypto trended: buying strength beat buying dips.
Round 2 rules (high funding, above 50-day, breakout, trend combo) were added after round 1 was seen.

**Primary hypothesis (H1).** Pooled over the 14 test coins, days closing above their 50-day average have a higher
30-day forward return than days closing below it. One-sided quarter-block bootstrap p < 0.05.

**Secondary, each reported whatever it shows.**
* H1-SOL: the same for SOL alone (lower power; reported, not required).
* H2: H1 restricted to bull regimes.
* H3: days closing below the 20-day average have a *lower* 30-day forward return than other days.
* H4: negative funding, low funding and crash days (the popular "buy the liquidation flush" rules).
* A strategy check: weekly DCA tilted 1.5× when above the 50-day and 0.5× below, against plain weekly DCA, final
  value per dollar over every rolling 365-day window, per coin.

**What ships.** If H1 passes, the crypto page's DCA score uses the 50-day trend as its main input with the measured
edge beside it; if it fails, the page shows the trend as context and says the timing rule did not replicate. Funding,
open interest, long/short ratios and the liquidation map are shown as live market context with their tested (or
untested) status stated. No rule, window or threshold is changed after the test is run.

## Result (run 2026-10-01, `python -m server.crypto_study`, `validation/crypto_evidence.json`)

| Hypothesis (14 test coins, 30-day forward return vs other days) | Result |
|---|---|
| **H1** above the 50-day | **+8.0%** (CI +3.6 to +12.6), p < 0.001 → **passed** |
| H1-SOL | +14.4% (CI −7.5 to +38.3), p = 0.12: same direction, too few SOL years to confirm alone |
| H2 bull regimes | +9.9% (CI +2.7 to +17.9), p = 0.001 |
| H3 below the 20-day | −7.1% (CI −9.3 to −4.8): confirmed worse |
| H4 negative funding | **−4.8%** (CI −7.3 to −2.2): worse, not better |
| H4 low funding | −2.1% (CI −5.3 to +1.7) |
| H4 crash day (liquidation flush) | **−4.1%** (CI −6.9 to −1.0): worse |
| Other: high funding | +11.8% (momentum, not "overheated") |

**Strategy check.** A weekly DCA tilted 1.5× above the 50-day and 0.5× below finished a rolling year 5.2% behind
plain DCA on average, but the same tilt on random-walk prices also finishes 4.8% behind (the measurement has a
mechanical drag), so the tilt shows **no measurable long-horizon benefit**. Conclusion: the trend edge is real
over 30–90 days and does not change a one-year DCA outcome; steady DCA stays the base plan, and the popular
"buy the liquidation flush / negative funding" entries were followed by worse, not better, returns.

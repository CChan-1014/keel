# Pre-registered weekly / monthly swing test (written 2026-10-01, BEFORE the test stocks were downloaded)

**Question.** Can a weekly or monthly "swing stance" built from published trend, seasonality, reversal and
volatility factors predict which weeks and months will beat a stock's normal return?

**Factors and their literature signs (`server/swing_factors.py`), fixed before any KEEL data was examined:**
12-1 month time-series momentum, close above the 200-day, QQQ above its 200-day, short-term reversal,
November–April season, turn of the month (weekly only), same-calendar-month seasonality (Heston–Sadka),
volatility regime.

**Outcome.** Return from the next open to the close 5 (weekly) or 21 (monthly) sessions later, minus the stock's
own causal average for that horizon. Origins every 5th / 21st session.

**Development result (124 previously used stocks, 2017–2026; exploratory).** Each factor's spread (mean excess
return when it votes up minus when it votes down) and the years in which that spread had the literature's sign:

| Factor | Weekly | Monthly |
|---|---|---|
| 12-1 momentum | −15 bp, 3/10 years | −85 bp, 1/10 |
| 200-day trend | −23 bp, 1/10 | −113 bp, 0/10 |
| Market trend | −30 bp, 0/7 | −37 bp, 1/7 |
| Short-term reversal | +12 bp, 7/10 | **+145 bp, 10/10** |
| Nov–Apr season | −6 bp, 4/10 | −102 bp, 3/10 |
| Turn of the month | **+38 bp, 7/10** | — |
| Same month, past years | −0 bp, 3/7 | +19 bp, 4/7 |
| Volatility regime | **+57 bp, 9/10** | **+358 bp, 7/10** |

Trend and seasonal factors did not hold for single stocks at these horizons in this decade; momentum and the
200-day filter pointed the wrong way. Rule fixed in `swing_study.py` before the run: a factor enters the blend only
with the literature's sign and that sign in at least 6 years. Weights are equal (+1 each), nothing fitted.

**Blends under test:**
* Weekly score = reversal + turn of the month + volatility regime (−3 … +3).
* Monthly score = reversal + volatility regime (−2 … +2).

**Test stocks.** The 64 tickers in `server/fetch_universe.py::FRESH2`, checked to be absent from every earlier
KEEL data set, downloaded after this file was written.

**Hypotheses (each one-sided, calendar-month block bootstrap, 2,000 draws):**
* **H1 (primary, monthly).** Mean excess return of the top third of monthly scores minus the bottom third > 0, p < 0.05.
* **H2 (weekly).** The same for the weekly score, p < 0.05.

**Reported whatever they show:** share of up periods by score level; each factor's spread on the test stocks (in
particular whether the trend factors again point the wrong way).

**What ships.** If H1 passes, the desk shows a monthly stance (and weekly if H2 passes) coloured by the measured
up-rate and excess return of its score level, with the test result. If a hypothesis fails, that stance is shown
only as descriptive context and labelled as failed. No factor, sign or weight is changed after the download.

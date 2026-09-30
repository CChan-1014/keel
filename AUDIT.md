**KEEL accuracy and swing-trading audit — 30 September 2026**

I reviewed the supplied Python/FastAPI and React/TypeScript project, researched its indicator assumptions, implemented a revised research version, and evaluated daily equity history. KEEL is a useful market-context dashboard. Its original monthly voting system does not establish executable swing-trading profitability. The largest gains come from correcting timing and measurement, separating descriptive charts from forecasts, and measuring actual trade outcomes.

The revised version is a paper-research prototype. It contains no brokerage integration and places no orders. Its defaults are experimental settings, not personally recommended position sizes. I found no evidence justifying a claim that any configuration is the most accurate or reliably profitable.

**What was wrong, and what changed**

| Priority | Finding in the original project | Why it matters | Revised behavior |
|---|---|---|---|
| Critical | `parse_binance_klines` labeled a UTC daily candle by its opening date. | That candle finishes after the US equity close on the same date. A historical close-based stock signal could therefore use later Bitcoin information. | Use the actual candle close timestamp, reject unfinished candles, and key completed daily candles by availability date. This is a conservative, lagged factor. Truly synchronized equity-close BTC prices still require intraday data. [1] |
| Critical | Tesla's `build_tsla_stance` chose allowed rules and duplicate exclusions using the full sample, then reused that selection in its historical record. | Re-estimating vote direction on earlier data does not remove future information from rule selection. The combined record is not a clean out-of-sample test. | Withdraw the misleading combined performance record; retain the old votes only as clearly labeled exploratory monthly context. A separate causal trade ledger now provides execution results. [2,3] |
| Critical | “Buy/Sell” meant a comparison of subsequent 21-session returns. There were no positions, entries, stops, costs, or exits. | A weaker positive return could get a “Sell” vote, without proving a profitable short or an appropriate exit. Overlapping daily labels are not independent trades. | Separate “Buy setup,” “Exit / avoid,” and “Wait,” with explicit behavior if flat or already long. Long-only paper entries execute at the next open; sell means closing a simulated long, never opening a short. |
| High | `_best_line` counted later retests but explicitly prevented later price violations from vetoing a line. | A broken support or resistance line could be presented as valid after recovery. Daily near-line observations also inflated touch counts. | Require three distinct confirmed pivot touches, ATR-scaled tolerance, and no subsequent sustained/deep close violation. Latest-touch age now refers to an actual qualifying touch. |
| High | Bitcoin scenario volatility came from dispersion around fitted log-price levels, then was multiplied by square-root time. | Price-level residual dispersion is not daily return volatility. The calculation mixed different quantities. | Use variability of aligned log returns for the legacy factor scenario. Its blend still remains uncalibrated and is labeled accordingly. |
| High | A 252-session fitted line dominated the displayed trend; fit R² was treated as a forecast-quality clue. | A visually smooth historical fit can extrapolate poorly over a swing-trade horizon. | Show a 63-session current fit and causal EMA21 overlay. Add a separate 5/10/21-session forecast accuracy table, with 63 sessions retained as context. Forecast selection must compete against no change. [3,6] |
| High | A path assembled from historical pointwise medians was labeled “Most likely.” | A median is not generally the most probable path. Overlapping historical frequencies are not calibrated future probabilities. | Rename it “Historical median path.” Correct “reached resistance” to “finished at or above projected resistance.” Add empirical forecast-error bands and report observed coverage. |
| High | Daily bars were not screened for completion; failed feed refreshes silently reused cached values. | A changing daily candle can alter a signal; old inputs can appear freshly fetched. | Exclude the unfinished regular session, use a 15-minute settling buffer, track failed refreshes, detect recent missing sessions, and block new entries when required inputs are stale/incomplete. |
| High | Trading dates skipped weekends only. | Holiday projections and session freshness could be wrong. | Use the exchange calendar, including holidays, early closes, and DST. Tests include the July 2026 holiday and the January 2025 special closure. [7,8] |
| Medium | Yield-unit conversions depended on the magnitude of the observations. | A genuine near-zero yield could be multiplied by 100; changing history could change the interpretation of old values. | Explicit adapter contract: US10Y is in percentage points, e.g. 4.3. No magnitude-based inference. |
| Medium | Arithmetic-return beta was used in a log-return shock formula in the browser. | The fitted model and the displayed stress scenario were inconsistent. | Use the arithmetic sensitivity `price × (1 + beta × shock)`; reject nonpositive implied prices. This remains a fixed-beta stress illustration, not a horizon forecast. |
| Medium | Flat-price RSI returned 100; the MACD histogram initialization omitted its first eligible MACD value. | Edge cases and initial indicator timing were wrong. | Adopt neutral RSI=50 for completely flat input; correct MACD initialization. |
| Medium | Sentiment text asserted that a sentiment adjustment had worsened a backtest, but no corresponding validation artifact was supplied. | The interface made an unsupported empirical claim. | Replace it with descriptive wording; sentiment remains excluded from trade and forecast decisions. |
| Medium | Model calculations repeated despite unchanged daily inputs. | Expensive analysis competed with quote refreshes. | Cache by an input-content hash, run calculation work off the async request loop, and share Tesla rule-training work across its six reads. |

The original symmetric pivot detector already waited for five right-hand bars. That is appropriate for a current descriptive chart. It would become look-ahead if a future-confirmed pivot were used to trade on its original pivot date. The new execution engine does not use retrospectively redrawn lines to generate past trades.

**Research and disposition of the metrics**

The sources explain definitions and limitations. They do not establish that the particular thresholds below generate an edge on MSTR or TSLA.

| Metric | Assessment and intended use |
|---|---|
| RSI(14) | Momentum/context. Strong trends can remain above 70 or below 30; an extreme is not an automatic reversal. Removed the unsupported 15% band compression at RSI extremes. The pullback prototype uses a 40–70 range as a hypothesis to validate. [4] |
| MACD(12,26,9) | A lagging momentum read that can whipsaw in ranges. Retained for exploratory context, not another supposedly independent confidence vote. It overlaps substantially with moving-average/trend information. [5] |
| SMA50/SMA200; EMA21/EMA50 | Keep 50/200 for broader context. Use faster 21/50 EMAs for the swing setup and exit state. Faster response also means more noise; no universal best period was established. [6] |
| Log-price slope/R² | Describes direction and fit in a selected window. R² on price levels is not a probability of a successful trade. Evaluate future errors against a no-change forecast; do not select models just because their current chart looks clean. [3] |
| Pivot support/resistance | Useful descriptive structure, subject to confirmation delay and redraw. Revised tolerances scale with ATR. “Three touches” and break thresholds are engineering defaults, not statistically optimized constants. |
| ATR(14) | Added to reflect ranges and overnight gaps. It sizes stops and screens opening gaps; it does not predict direction. Uses Wilder smoothing. [9] |
| ADX(14), +DI/−DI | Added for trend strength, with directional movement confirming direction. The default ADX gate is 20; the 20–25 region is ambiguous in conventional interpretation. Treat this as a testable setting, not a validated optimum. [10] |
| Relative volume | The new measure is current completed-session volume divided by the previous 20 sessions' average, excluding the current bar. The old 20-day/60-day ratio remains broader context; its overlapping windows dilute single-day information. |
| Realized volatility; square-root-time move | Descriptive risk scales. They do not account fully for jumps, changing volatility, or fat tails. “One sigma” should not imply a known containment probability. |
| Historical returns and price drawdown | Retained as price-only context. A stock's drawdown is different from a strategy's account drawdown. New trade evidence includes account return, close-based drawdown, exposure, and open positions. |
| Beta, correlation, alpha | Sensitivity estimates, not directional forecasts. Same timestamps and consistent return definitions are essential. The old daily-alpha extrapolation remains in legacy scenarios only. A future upgrade should use synchronized data, report parameter uncertainty, and test factor forecasts against no factor. |
| Beta shock / matched-history shock | Retain as scenario exploration. The original nearest-history fallback can supply matches outside the requested shock band, and samples overlap. Neither calculation measures the probability of a particular BTC or QQQ outcome. |
| QQQ regime | Added as the same-session broad-market gate: QQQ above its EMA50. Download full daily history rather than relying on a short chart feed. Missing same-session data produces no new buy setup. |
| VIX | Broad S&P 500 option-implied volatility context, not MSTR/TSLA-specific risk and not inherently a buy/sell direction. [11] |
| DXY and 10-year yield | Contextual explanatory variables. The original sign/scaling assumptions and equally weighted macro score were not statistically calibrated. Coarse chart values should not be treated as independent daily observations. Exact-date alignment now avoids silently forward-filling them. |
| Macro-matched historical cone | The original ±0.35 score neighborhood and minimum 30 overlapping paths were arbitrary. Matching now also requires the same available component set; otherwise use the disclosed unconditional fallback. Further validation requires point-in-time, consistent factor history. |
| Gross BTC parity / gross multiple | Correct only for the stated gross calculation: holdings × BTC price / basic shares. It is not net equity value, an arbitrage floor, or Strategy's current net-BTC-per-fully-diluted-share mNAV. Debt, preferred claims, cash, dilution, and differing observation dates matter. [12] |
| Treasury cost basis / unrealized gain / BTC per share | Accounting/exposure context. Do not infer near-term price targets from these quantities. The narrow 8-K regex and changing share counts still need reconciliation against source filings; dividends, debt, and conversion assumptions must be explicit. |
| Analyst targets and reported EPS surprise | Context only, and correctly kept out of the original blend. Source date, target horizon, coverage count, revisions, and split basis should be retained. Reported earnings are not a forward earnings calendar. |
| Headline sentiment | A small word-list tone score cannot reliably understand negation, subject attribution, duplicated stories, or event timing. Keep it out of execution until a timestamped incremental-predictive-value test supports it. |
| Session VWAP | An intraday average based on bar typical prices and volume. Useful intraday context; it is not a multiday trend forecast or exact trade-level VWAP. Anchored VWAP could be tested later with a predeclared anchor rule. |

Strategy's current notes identify a material definition change on 23 July 2026: official mNAV is now stock price divided by net Bitcoin per fully diluted share, with specified senior claims and USD assets taken into account. The company says values calculated before and after the change are not comparable. Any future mNAV time series must store its methodology version; copying the earlier enterprise-value ratio across this break would be inaccurate. KEEL's gross multiple remains a separate, much simpler quantity. [12]

**Measured forecast results**

Input: 2,513 daily bars per symbol, 29 September 2016–29 September 2026, downloaded from Nasdaq's historical endpoint. MSTR, TSLA, and QQQ had no missing exchange sessions in that interval. OHLCV validation passed. Spot checks around MSTR's August 2024 split and Tesla's August 2022 split show continuous price scales; this is not a full corporate-action or historical-vintage audit. [13,14]

At every forecast origin the revised estimator chooses among four predeclared candidates: no change, a quarter of the 21-session log slope, a quarter of the 63-session slope, and half of the 63-session slope. Choices use only completed earlier outcomes; a drift candidate must reduce the earlier mean error by at least 2% relative to no change. This is a simple benchmark-aware research method, not proof that adaptive selection beats the baseline.

The comparison below uses the latest year's completed, non-overlapping outcome windows. Error is MAPE: mean absolute `(estimated price / actual future price − 1)`. “Original” is specifically the original 60% 63-session / 40% 252-session log-trend component. It is **not the full four-part original blend**, which could not be faithfully evaluated with the unavailable factor feeds.

| Stock | Horizon | Windows | Original trend MAPE | Revised MAPE | No-change MAPE |
|---|---:|---:|---:|---:|---:|
| MSTR | 5 sessions | 50 | 18.50% | 8.70% | 8.70% |
| MSTR | 10 sessions | 25 | 20.89% | 12.52% | 12.52% |
| MSTR | 21 sessions | 11 | 28.54% | 21.63% | 21.63% |
| MSTR | 63 sessions | 3 | 36.12% | 56.07% | 56.07% |
| TSLA | 5 sessions | 50 | 8.50% | 4.53% | 4.53% |
| TSLA | 10 sessions | 25 | 8.74% | 5.44% | 5.44% |
| TSLA | 21 sessions | 11 | 11.95% | 9.65% | 9.65% |
| TSLA | 63 sessions | 3 | 13.01% | 13.27% | 13.27% |

The revised policy selected no change at every evaluated origin in this table. It therefore shows **no demonstrated forecasting edge over no change and supplies no directional prediction**. Its shorter-horizon error is lower than the original extrapolated trend, while its quarter-horizon error is worse. Three quarterly observations cannot establish superiority in either direction. Reducing extrapolation error is different from improving trading profitability.

The nominal 80% empirical ranges contained 78%/72%/81.8% of MSTR outcomes at 5/10/21 sessions, and 94%/96%/90.9% for TSLA. These ranges are not consistently calibrated to 80%. Quarter ranges are withheld because the three-year calibration window cannot supply the required 20 non-overlapping quarterly outcomes. Historical dependence and changing regimes remain limitations.

**The new swing-trade prototype**

The default workflow is daily, long only. It is designed to make each assumption observable and testable:

1. Use only a completed regular-session candle. Confirm price above EMA21 above a rising EMA50, directional movement positive, ADX at least 20, and QQQ above its EMA50.
2. Look for one of two setups. A breakout closes above the preceding 20-session high by 0.1 ATR with at least 1.25× prior-20-session volume. A pullback recovers above the preceding day's high after a recent EMA21 touch, with RSI 40–70 and at least average volume.
3. Form the plan after the close. The initial stop uses the relevant structure with an ATR buffer and at least 1.5 ATR distance; skip a stop wider than 3 ATR. Target normally 2R, capped by nearby resistance for pullbacks. Require at least 1.5R after estimated costs.
4. Evaluate the actual next open. Cancel an opening gap outside ±0.5 ATR of the signal close or an entry whose net reward/risk has deteriorated below 1.5R. Do not assume a fill at yesterday's close.
5. Risk 0.5% of simulated account equity, capped at 25% allocation and whole shares, with no leverage. These are editable research defaults. A gap can still cause loss beyond planned risk.
6. Execute protective stops and targets against subsequent bars. A gap below the stop exits at the open with friction. If both barriers are touched and intraday order is unknown, assume the stop occurs first. Real stop execution can differ substantially from the stop price. [15]
7. After a +1R close, ratchet a 2 ATR trailing stop for the following session. Exit at the next open after two closes below EMA21, one below EMA50, or ten completed holding sessions. The time-exit fill may therefore appear on the eleventh daily bar. Wait three session indexes after an exit before considering re-entry.

The entry and exit rules are intentionally different. Selling a held position does not require finding two bearish indicator votes. Likewise, an RSI extreme alone does not force a sale.

**Paper-trade results and their limits**

The full replay begins after 252 warm-up bars, on 29 September 2017. The recent-year replay starts flat on 29 September 2025. Default friction is 10 basis points per side, representing an assumed combined cost, not an observed broker fill. Account returns mark any open position at the final close; win rates and R statistics use closed trades only.

| Measure | MSTR, full replay | TSLA, full replay |
|---|---:|---:|
| Closed trades | 16 | 14 |
| Winning trades | 56.3% | 71.4% |
| Approximate Wilson 95% win-rate interval | 33.2%–76.9% | 45.4%–88.3% |
| Mean net R per closed trade | +0.67R | +1.01R |
| Profit factor | 2.73 | 4.55 |
| Simulated account return, entire replay | +4.99% | +7.24% |
| Close-based account max drawdown | −1.46% | −1.42% |
| Fraction of sessions with exposure | 4.91% | 3.05% |
| Full-allocation price buy-and-hold, same interval | +1,105.95% | +1,445.08% |

These small samples are insufficient to establish a reliable edge. Even the Wilson intervals assume a simplified independent-trial model and can understate uncertainty when trades cluster. The strategy also substantially lags full-allocation buy-and-hold over the full period, while taking much less exposure. Small account drawdowns do not establish efficiency or superiority.

The recent year is particularly weak evidence: MSTR had one closed losing trade, plus an open position, with a −0.90% marked account return; TSLA had zero trades. This system is currently very selective. It should not be marketed as an active, proven swing-signal service. Fewer signals are only useful if forward results show that the filtering improves expected outcomes.

Cost stress tests at 5/10/25 bp per side produced full-period account returns of 5.22%/4.99%/4.79% for MSTR and 7.48%/7.24%/5.69% for TSLA. Trade counts can change because net reward/risk gates also respond to cost assumptions.

I did not run a large profit-maximizing parameter search. One initial setup design was changed after inspecting its very sparse signal counts: a breakout was screened by one-day expansion instead of distance from EMA21, and its structural stop was anchored to breakout support. Initial outputs are retained in `validation/*_initial.json`. Because development involved examining this historical dataset, all results should be treated as retrospective and exploratory, not an untouched prospective holdout. Repeatedly choosing configurations after reviewing results can overfit. [2]

**What still needs to be built, in order**

| Order | Remaining work | Acceptance evidence |
|---|---|---|
| 1 | A reliable timestamped market-data adapter, exact stock-close BTC sampling, explicit adjustment metadata, and quote-age checks based on source timestamps. Avoid mixing BTCUSDT with BTCUSD without documenting the basis. | Independent comparison of split dates, holidays, timestamps and OHLCV; source age visible; failed inputs block affected decisions. |
| 2 | A point-in-time event calendar: earnings, Tesla deliveries, financing/ATM announcements, and major scheduled macro releases. | Events are only visible from when the information was actually known. Test entry blackouts and holding-through-event policies separately. The current prototype only displays a manual event-check notice. |
| 3 | A persistent signal journal and an actual position-aware paper account. Current history is recomputed from provider data and can change if the provider revises old bars. | Record input hashes, rule version, exact decision time, entry intent, cancellation, fill, and exit. Restarting the server must not silently create a different live trade history. |
| 4 | Walk-forward evaluation of a small, predeclared set of setup variants, including a simpler baseline. All rule selection, feature selection and tuning belong inside earlier training windows. | Purge labels that cross training/test boundaries; use chronological outer tests, realistic execution, all attempted configurations, and block-based uncertainty estimates. Reserve a genuinely unseen future paper period. |
| 5 | More trading coverage only if justified by evidence. Test breakout and pullback separately; consider weekly context, volatility-scaled relative strength, and a separately designed range strategy. | Show net expectancy, sample size, false-breakout rate, MFE/MAE, turnover, exposure, drawdown and regime-level performance. Do not increase signal frequency by weakening risk controls until a backtest looks attractive. |
| 6 | MSTR capital-structure reconciliation and more robust filing extraction. | Reconcile holdings, basic/diluted shares, debt, preferred claims, cash and filing dates. Keep gross BTC parity distinct from net equity valuation and official mNAV. |
| 7 | Calibrated signal probabilities, only after enough independent outcomes exist. | Report Brier score, reliability by probability bucket, uncertainty and abstention. Never translate “4 indicators agree” into an 80% win probability. |

Short trading would require a separate engine and validation, including borrow availability, financing/borrow costs, dividends owed and asymmetric gap risk. The current “Exit / avoid” label is not a short recommendation.

**Verification, reproducibility and practical limits**

The supplied project passed its original 14 tests and production build before changes. The revised project passes 37 tests, including timestamp availability, holiday/early-close handling, non-finite data rejection, confirmed pivots, line invalidation, feature/forecast prefix invariance, next-open entries, gap losses, same-bar ambiguity, costs, stale-data gating and equivalent shared Tesla rule training. The React/TypeScript production build succeeds. Both dashboard payloads were assembled with the downloaded equity snapshots and serialized successfully.

A local timing check measured a Tesla model build at about 2.63 seconds and a repeated unchanged-input request at about 0.007 seconds. This is one local measurement, not a deployment benchmark.

Browser visual testing could not be completed: the environment had no browser executable and its attempted browser download failed. The interface is typechecked and built, but I have not verified its rendered desktop/mobile layout or chart-marker interactions in a browser.

Binance returned HTTP 451 and CNBC historical macro endpoints returned HTTP 403 during validation. I did not bypass those restrictions or fabricate missing factor histories. The included price and trade tests use Nasdaq equity history; BTC timing is covered by deterministic tests. Full live quote streaming and all external providers remain unverified end to end.

To reproduce the results after installing requirements:

```bash
python -m unittest discover -s server -t . -v
python -m server.evaluate --data-dir validation/data --output validation/results.json
npm ci --prefix web
npm run build --prefix web
./start.sh
```

`server.evaluate` also accepts `--csv YOUR_STOCK.csv --benchmark-csv QQQ.csv`. Use unique ascending dates and consistent daily `date,open,high,low,close,volume` columns. The evaluator verifies OHLCV but cannot infer an export's corporate-action adjustment policy. Input hashes, full ledgers, equity curves, cancellations, cost scenarios and forecast statistics are stored in `validation/results.json`.

**Sources consulted**

[1] Binance, [Spot market-data API: klines, timezone and close timestamp](https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/market).

[2] Bailey, Borwein, López de Prado and Zhu, [The Probability of Backtest Overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf).

[3] Hyndman and Athanasopoulos, [Forecasting: Principles and Practice — time-series cross-validation](https://otexts.com/fpp3/tscv.html).

[4] Fidelity, [Relative Strength Index](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI).

[5] Fidelity, [MACD](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/macd).

[6] Fidelity, [Exponential Moving Average](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/ema) and [Simple Moving Average](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/sma).

[7] Nasdaq Trader, [Trading calendar](https://nasdaqtrader.com/Trader.aspx?id=Calendar).

[8] Maintainer documentation, [exchange_calendars](https://github.com/gerrymanoim/exchange_calendars). The implementation pins version 4.13.2; future exchange changes still require maintenance.

[9] Fidelity, [Average True Range](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr).

[10] Fidelity, [ADX and trend strength](https://www.fidelity.com/viewpoints/active-investor/average-directional-index-ADX) and [Directional Movement Index](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/dmi).

[11] Cboe, [VIX products and definition](https://www.cboe.com/tradable-products/vix) and [VIX methodology](https://cdn.cboe.com/resources/indices/Volatility_Index_Methodology_Cboe_Volatility_Index.pdf).

[12] Strategy, [Metric definitions and notes](https://www.strategy.com/notes).

[13] Strategy, [July 2024 stock-split announcement](https://www.strategy.com/press/microstrategy-announces-10-for-1-stock-split_07-11-2024).

[14] Tesla, [August 2022 stock-split announcement](https://ir.tesla.com/press-release/tesla-announces-three-one-stock-split).

[15] US SEC Investor.gov, [Stop, stop-limit and trailing-stop orders](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-15).

Research consulted on 30 September 2026. Findings about KEEL itself come from the supplied source code and the included reproducible calculations, rather than from these external sources.

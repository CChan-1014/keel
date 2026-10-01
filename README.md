# KEEL — swing research revision

A local MSTR / TSLA desk with daily context, explicit paper swing plans, and benchmark-aware price-estimation checks. No orders are placed.

Read **REVIEW.md** first (v4: what was wrong, the 18-signal library, and the out-of-sample evidence), then **AUDIT.md** (v3: methodology, sources, limits). KEEL is a research and context tool. **No signal in it has a confirmed predictive edge**; the UI says so wherever signals appear.

## v4 at a glance

- `server/signals.py`: 18 causal buy/sell signal families (trend, momentum, mean reversion, volatility, price action), about 115 buy and 150 sell triggers per ticker per year. The Signal tape panel shows each one's live state, frequency and its own measured evidence.
- `python -m server.research` and `python -m server.confirm` reproduce the cross-universe event study, random-entry null, walk-forward gate and the pre-registered test on unseen tickers (`validation/PREREGISTERED.md`). `python -m server.fetch_universe [--confirm]` re-downloads the data.
- Sensitivity dial (Strict / Balanced / Active) sets how often the desk calls; `validation/signal_evidence.json` records each setting's frequency and measured edge. `server/stats.py` holds the deflated Sharpe, rolling factor betas and trial ledger (`validation/trial_ledger.json`).
- `seasonal.py`, `tesla_quarters.py`: quarter seasonality for both desks; Tesla's quarterly deliveries and financials from SEC filings; next-earnings dates for both desks. The 1–2 month outlook uses the forecast module's empirical ranges.
- `server/journal.py` keeps an append-only forward journal in `data/journal.sqlite` (`/api/journal`). Past sessions are never rewritten; provider restatements are recorded separately.
- `sanitize_bars` repairs or drops provider-glitch bars with an audit trail.
- `./check.sh` runs tests and the TypeScript build (`--research` also re-runs the studies). `PORT=8800 ./start.sh` changes the port. Set `KEEL_SEC_UA` to a real contact for SEC requests.

## Run

Requires Python 3.10+ and Node.js 18+ (a current maintained Node release is preferable).

```bash
./start.sh
```

Open http://127.0.0.1:8787. Public quote/history providers may restrict access. Missing data is not synthesized.

## Reproduce the supplied equity-history evaluation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s server -t . -v
python -m server.evaluate --data-dir validation/data --output validation/results.json
```

CSV alternative:

```bash
python -m server.evaluate --csv YOUR_STOCK.csv --benchmark-csv QQQ.csv --output results.json
```

CSV columns: `date,open,high,low,close,volume`; oldest first, unique dates, positive consistent OHLC, nonnegative volume, same adjustment basis. No broker credentials are needed for the offline evaluation.

## Changes

- A separate long-only swing engine with close-confirmed setups, next-open entries, gap cancellation, protective stops, profit targets, trailing/time/trend exits, position sizing, costs and a paper ledger.
- ATR/ADX, EMA21, current 63-session fit, distinct confirmed-pivot touches, and subsequent-break invalidation. Historical redrawn lines do not create trades.
- 5/10/21-session forecast checks against no change, with a 63-session context comparison. Only completed earlier outcomes can choose the model or construct empirical error bands.
- A signal card, price/stop/target plan, paper sizing calculator, chart fill markers, sample counts, measured error and paper evidence.
- Exchange-session dates, completed-bar filtering, stale refresh tracking and entry blocking, strict OHLCV validation, exact-date factor matching, availability-aware BTC candles, explicit yield units.
- Neutral flat RSI, corrected MACD initialization, arithmetic-beta shock consistency and corrected probability/validation wording.
- Input-content caching and shared Tesla rule training. The original monthly votes and scenario blend remain labeled as exploratory context.

`server/swing.py:Config` contains fixed research defaults. Changing a rule means changing the experiment: record the version and re-evaluate without repeatedly fitting the reported test period.

## Important limits

The 2016–2026 Nasdaq snapshots, 2017–2026 execution replay and latest-year forecast checks are retrospective. No fresh forward period has been observed. The revised estimator did not beat the no-change baseline in the reported short-horizon windows; it equaled it. It lost to the original trend at 63 sessions, with only three observations.

An event calendar, persistent live signal journal, synchronized stock-close BTC history, certified adjustment metadata, and source-timestamp quote-age monitoring are still needed. Live providers and browser rendering were not verified end to end in this environment. Only historical equity data and deterministic mechanics are verified here.

The snapshot JSON files in `validation/` are frozen historical dashboard payloads, not live quotes. `*_initial.json` preserves the first exploratory filter design. `results.json` contains the final reproducible analysis, including every trade, equity curve, cost sensitivity, forecast error and input hash.

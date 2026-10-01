# KEEL — swing research revision

A local MSTR / TSLA desk with daily context, explicit paper swing plans, and benchmark-aware price-estimation checks. No orders are placed.

Read **REVIEW.md** first (v4: what was wrong, the 18-signal library, and the out-of-sample evidence), then **AUDIT.md** (v3: methodology, sources, limits). KEEL is a research and context tool. **No signal in it has a confirmed predictive edge**; the UI says so wherever signals appear.

## Branches: who pushes where

| Branch | For |
|---|---|
| `clemen-edits` | Clemen Chan's changes |
| `ben-edits` | Ben Shi's changes |
| `main` | Shared baseline; changes only via a pull request both approve |

Push only to your own branch. Never push directly to `main` and never force-push. AI agents: follow **AGENTS.md** before any commit or push.

## v6: accuracy where it is measurable, and a one-screen desk

* **Signal odds** (`python -m server.confidence_study`, ~1 min): signals don't pick better days than a random entry, but the volatility regime does. Buys in stormy markets won 59% vs 52% in calm on 48 unseen stocks (pre-registered, p = 0.004). Every signal is coloured by these measured odds (bright = High ≥ 58%, grey = Low < 52%).
* **Weekly / monthly swing stance** (`python -m server.swing_study`, ~90 s): reversal + turn of the month + volatility, tested on 62 new stocks (monthly top-vs-bottom +1.9%/month, weekly +0.7%/week, both p = 0.005). Trend and calendar seasonality were tested too and did not hold for single stocks.
* **Crypto desk** (nav tab "Crypto", `python -m server.crypto_data` then `python -m server.crypto_study`): SOL-first DCA conditions, funding, open interest, long/short, an estimated liquidation map and OKX liquidations. Tested on 14 coins: buying above the 50-day beat buying below it over 30 days (+8%, p < 0.001); negative funding and liquidation-flush days were worse entries.
* **Scorecard tab:** every metric ranked by evidence: proven, measured, tested with no edge, untested.

* **Range accuracy study** (`python -m server.range_study`, ~15 s): the shipped 1–2 month range against a volatility forecast (`server/volmodel.py`), scored by interval score and coverage on 36 held-out and 48 never-used stocks. The volatility range was 5% more accurate and fixed the stormy-market blind spot (shipped range: 71% coverage instead of 80%), but missed its pre-registered bar by a hair, so it is shown as a labelled alternative, not the default. See `validation/PREREGISTERED_RANGES.md`.
* **Desk layout:** a briefing strip (signals, fortune teller, trend, range, next event, and whether they agree), the chart with only the fortune teller and signals beside it, and tabs for Levels, Outlook & events, Business, News and Research.
* **Load fixes:** no stale cached page after updates, no stuck "Pulling the tape" with several tabs open, single-flight desk builds (cold page ~6 s instead of 35+), forecast table ~5× faster.

## v5: a system, not a single desk

KEEL is now a small multi-ticker system. **MSTR** and **TSLA** keep their specialized panels; any other US stock or ETF can be added from the Overview and gets a generic desk (signals, outlook ranges, seasonality, events, news, fortune teller).

- **Command Center** (`/`): one card per ticker with price, sparkline, the signal call, the fortune teller's reading and event risk, plus an alert feed and the next events across desks. Click a card for its desk.
- **Alerts**: a background loop refreshes every desk (each minute around market hours, every five minutes otherwise) and raises an alert when a signal changes, the fortune teller flips, a scheduled event is days away, a stock makes an unusually large move, a new SEC filing lands, or data goes stale. Alerts appear in the bell, as toasts, as browser notifications (opt in) and, while the server runs, as macOS notifications (toggle in the Alert center). Settings: `data/settings.json`.
- **Events and financial impact** (`server/events.py`): SEC 8-Ks are classified into earnings, Tesla delivery releases, MSTR bitcoin updates and financing; the stock's measured reaction to each is shown next to upcoming events (earnings, deliveries, Fed decisions, and events you add). The widened range for event windows is shown only as a clearly labelled stress case, because history did not show event windows to be wider.
- **Price map** (`server/gaps.py`, `pricemap.py`, `structure_study.py`): opening gaps with their fill levels, how stretched price is from its 20-day mean, and an ATR ladder (1-3 ATR above and below, ordinary next-day reach, trailing stops, EMA21 ± 2 ATR band). Gap levels and the ATR ribbon are chart layers. Every odds figure is shown beside a control (a random level at the same distance): research found gaps and stretches are revisited about as often as any level that far away. `python -m server.structure_study` reproduces it.
- **Fortune teller** (`server/oracle.py`): four fixed voters give a bullish / bearish reading with a BUY / HOLD / SELL word. It is for context and fun; its backtest found no edge and its live record is journaled and scored, so the screen shows how it has actually done.
- **Your data** lives in `data/`: `watchlist.json` (extra tickers), `settings.json`, `events.json` (your own events), `alerts.sqlite`, `journal.sqlite`. Set `KEEL_DATA_DIR` to move it. None of it is committed.

## v4 at a glance

- `server/signals.py`: 20 causal buy/sell signal families (trend, momentum, mean reversion, volatility, price action), about 131 buy and 173 sell triggers per ticker per year. The Signal tape panel shows each one's live state, frequency and its own measured evidence.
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

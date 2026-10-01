import { useEffect, useMemo, useState } from "react";
import { SwingPanel, RiderPanel } from "./SwingPanel";
import { ChartPane } from "./ChartPane";
import { ago, analogue, betaPrice, cls, compactUsd, num, pct, prettyDay, px, sessionLabel } from "./format";
import { SignalsPanel } from "./SignalsPanel";
import { DIAL_LABEL, useStored } from "./dial";
import { OutlookCard, QuartersCard, SeasonalCard } from "./OutlookPanels";
import { FortuneTeller } from "./FortuneTeller";
import { EventsCard } from "./EventsCard";
import { PriceMapCard } from "./PriceMap";
import { Briefing } from "./Briefing";
import { Guard } from "./Guard";
import { Scorecard } from "./Scorecard";
import { SwingOutlook } from "./SwingOutlook";
import type { ChartPayload, Dashboard, DeskMeta, DialName, FactorCard, HorizonKey, Layers, Likely, NewsItem, Quote, RangeKey, Sentiment } from "./types";

const RANGES: RangeKey[] = ["1D", "5D", "1M", "6M", "1Y", "5Y", "10Y"];
const FILTERS = [
  ["all", "All"],
  ["treasury", "Treasury"],
  ["capital", "Capital"],
  ["earnings", "Earnings"],
  ["analyst", "Analyst"],
  ["macro", "Macro"],
  ["filing", "Filings"],
] as const;

const TABS = [
  ["scorecard", "Scorecard"],
  ["levels", "Levels"],
  ["outlook", "Outlook & events"],
  ["business", "Business"],
  ["news", "News"],
  ["research", "Research"],
] as const;
type TabId = (typeof TABS)[number][0];

const RETURNS: [string, string][] = [
  ["5", "1 week"],
  ["21", "1 month"],
  ["63", "1 quarter"],
  ["126", "6 months"],
  ["252", "1 year"],
  ["756", "3 years"],
  ["1260", "5 years"],
];

export function DeskPage({ deskMeta, dial, setDial }: { deskMeta: DeskMeta; dial: DialName; setDial: (d: DialName) => void }) {
  const desk = deskMeta.id;
  const [dash, setDash] = useState<Dashboard | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [live, setLive] = useState(false);
  const [range, setRange] = useState<RangeKey>("1Y");
  const [chart, setChart] = useState<ChartPayload | null>(null);
  const [chartError, setChartError] = useState<string | null>(null);
  const [horizon, setHorizon] = useState<HorizonKey>("m1");
  const [shock, setShock] = useState(0);
  const [shockSpan, setShockSpan] = useState<"h21" | "h63">("h21");
  const [filter, setFilter] = useState<(typeof FILTERS)[number][0]>("all");
  const [expanded, setExpanded] = useState(false);
  const [tab, setTab] = useStored<TabId>("keel.tab", "scorecard", TABS.map(([id]) => id));
  const [layers, setLayers] = useState<Layers>({ trend: true, ma: true, targets: false, parity: true, signals: true, range: false, atr: true, gaps: true, swing: "weekly" });

  // Browsers allow about six open connections per site. A hidden tab gives its live stream back and
  // reconnects (with a fresh dashboard) when it is shown again, so several KEEL tabs never starve each other.
  const [visible, setVisible] = useState(() => typeof document === "undefined" || document.visibilityState !== "hidden");
  useEffect(() => {
    const f = () => setVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", f);
    return () => document.removeEventListener("visibilitychange", f);
  }, []);

  const reload = () => {
    fetch(`/api/dashboard?desk=${desk}`).then((r) => (r.ok ? r.json() : Promise.reject())).then((d: Dashboard) => setDash(d)).catch(() => undefined);
  };

  useEffect(() => {
    let stream: EventSource | null = null;
    let stopped = false;
    (async () => {
      try {
        const response = await fetch(`/api/dashboard?desk=${desk}`);
        if (!response.ok) {
          const body = await response.json().catch(() => ({ detail: "The desk didn't load." }));
          throw new Error(body.detail || "The desk didn't load.");
        }
        const data = (await response.json()) as Dashboard;
        if (stopped) return;
        setDash(data);
        setQuote(data.quote);
        setError(null);
      } catch (err) {
        if (!stopped) setError(err instanceof Error ? err.message : "The desk didn't load.");
        return;
      }
      if (stopped || !visible) { setLive(false); return; }   // background tab: data loaded, no live stream
      stream = new EventSource(`/api/stream?desk=${desk}`);
      stream.onopen = () => setLive(true);
      stream.onerror = () => setLive(false);
      stream.addEventListener("quote", (event) => {
        const next = JSON.parse((event as MessageEvent).data) as Quote;
        setQuote((prev) => (!prev || next.fetched_at >= prev.fetched_at ? { ...prev, ...next } : prev));
        setProblem(null);
      });
      stream.addEventListener("dashboard", (event) => {
        const data = JSON.parse((event as MessageEvent).data) as Dashboard;
        setDash(data);
        setQuote((prev) => (!prev || data.quote.fetched_at >= prev.fetched_at ? data.quote : prev));
      });
      stream.addEventListener("news", (event) => {
        const data = JSON.parse((event as MessageEvent).data) as { news: NewsItem[] };
        setDash((prev) => (prev ? { ...prev, news: data.news } : prev));
      });
      stream.addEventListener("problem", (event) => {
        const data = JSON.parse((event as MessageEvent).data) as { message: string };
        setProblem(data.message);
      });
    })();
    return () => {
      stopped = true;
      stream?.close();
    };
  }, [desk, visible]);

  useEffect(() => {
    if (!quote) return;
    document.title = `${deskMeta.symbol} ${quote.mark.toFixed(2)} — KEEL`;
  }, [quote?.mark, desk]);

  useEffect(() => {
    if (range === "1Y" && dash?.chart?.range === "1Y") {
      setChart(dash.chart);
      setChartError(null);
      return;
    }
    if (!dash) return;
    let cancel = false;
    const load = async () => {
      try {
        const response = await fetch(`/api/chart?range=${range}&desk=${desk}`);
        if (!response.ok) throw new Error(`The ${range} chart didn't load.`);
        const data = (await response.json()) as ChartPayload;
        if (!cancel) {
          setChart(data);
          setChartError(null);
        }
      } catch (err) {
        if (!cancel) setChartError(err instanceof Error ? err.message : "The chart didn't load.");
      }
    };
    load();
    const timer = range === "1D" || range === "5D" ? window.setInterval(load, 20000) : undefined;
    return () => {
      cancel = true;
      if (timer) window.clearInterval(timer);
    };
  }, [range, dash?.updated_at, desk]);

  const nasdaq = deskMeta.kind !== "mstr";   // measured against the Nasdaq 100, not bitcoin
  const isTesla = deskMeta.kind === "tsla";
  const mark = quote?.mark ?? 0;
  const btcLast = quote?.legs?.btc?.last ?? dash?.btc_fallback ?? null;
  const treasury = dash?.treasury ?? null;
  const btcValue = treasury && btcLast ? treasury.btc * btcLast : null;
  const parity = btcValue && treasury ? btcValue / treasury.shares : null;
  const mnav = parity ? mark / parity : null;
  const pnl = btcValue != null && treasury?.cost_usd != null ? btcValue - treasury.cost_usd : null;
  const model = dash?.model ?? null;
  const ranges = (model?.forecasts ?? []).filter(f => (f.sessions === 21 || f.sessions === 42) && f.low != null && f.high != null).map(f => ({ label: f.sessions === 21 ? "1M" : "2M", low: f.low as number, high: f.high as number }));
  const target = model?.targets[horizon] ?? null;
  const upside = target && mark ? target.base / mark - 1 : null;
  const sigma = horizon === "m1" ? model?.levels.one_sigma_21 : model?.levels.one_sigma_63;

  const shockDecimal = shock / 100;
  const paths = model?.paths[shockSpan] ?? [];
  const history = useMemo(() => analogue(paths, shockDecimal), [paths, shockDecimal]);
  const beta = model?.beta.s63?.beta ?? null;
  const mapped = beta != null && mark ? betaPrice(mark, beta, shockDecimal) : null;
  const historyPrice = history && mark ? mark * (1 + history.med) : null;

  const filters = FILTERS.filter(([id]) => nasdaq ? id !== "treasury" : true);
  const news = useMemo(() => {
    const rows = dash?.news ?? [];
    return rows.filter((item) => {
      if (filter === "all") return true;
      if (filter === "filing") return item.kind === "filing";
      return item.tags.includes(filter);
    });
  }, [dash?.news, filter]);

  if (error) {
    return (
      <main className="boot">
        <p className="mark">KEEL</p>
        <h1>The tape didn't come up.</h1>
        <p>{error}</p>
        <button type="button" onClick={() => window.location.reload()}>
          Try again
        </button>
      </main>
    );
  }
  if (!dash || !quote) {
    return (
      <main className="boot">
        <p className="mark">KEEL</p>
        <h1>Pulling the tape.</h1>
        <p>
          {nasdaq
            ? "Nasdaq for the daily history, CNBC for the live quote, the SEC for filings, Google News for the headlines."
            : "Nasdaq for the daily history, CNBC for the live quote, the SEC for the bitcoin treasury, Google News for the headlines."}
        </p>
      </main>
    );
  }

  const extended = quote.session === "POST_MKT" || quote.session === "PRE_MKT";
  const shownChange = extended && quote.extended ? quote.extended.change_pct : quote.change_pct;
  const shownPoints = extended && quote.extended ? quote.extended.change : quote.change;

  const vr = (model?.forecasts ?? []).find((f) => f.sessions === 21)?.vol_range ?? null;

  return (
    <div className="page">
      <header className="topbar">
        <div className="quote-block">
          <div className="quote-name">
            <strong>{quote.name}</strong>
            <span>{deskMeta.symbol}</span>
          </div>
          <div className="quote-px">
            <b>{px(quote.mark)}</b>
            <em className={cls(shownChange)}>
              {shownPoints == null ? "—" : `${shownPoints > 0 ? "+" : ""}${num(shownPoints, 2)}`}
              <span>{pct(shownChange)}</span>
            </em>
          </div>
          <p className="quote-meta">
            {sessionLabel(quote.session)}
            {quote.as_of ? ` · ${quote.as_of}` : ""}
            {extended && (
              <>
                {" "}
                · session close {px(quote.last)} <span className={cls(quote.change_pct)}>{pct(quote.change_pct)}</span>
              </>
            )}
          </p>
        </div>
        <div className="topline">
          {nasdaq ? (
            <>
              <Stat k="QQQ" v={quote.legs.qqq ? px(quote.legs.qqq.last) : "—"} d={pct(quote.legs.qqq?.change_pct)} c={cls(quote.legs.qqq?.change_pct)} />
              <Stat
                k="Nasdaq beta"
                v={model?.beta.s63 ? model.beta.s63.beta.toFixed(2) : "—"}
                d={model?.beta.s63 ? `63 sessions, corr ${model.beta.s63.corr.toFixed(2)}` : "waiting on history"}
              />
            </>
          ) : (
            <>
              <Stat k="Bitcoin" v={btcLast ? px(btcLast, 0) : "—"} d={pct(quote.legs.btc?.change_pct)} c={cls(quote.legs.btc?.change_pct)} />
              <Stat k="Gross multiple" v={mnav == null ? "—" : `${mnav.toFixed(2)}×`} d={parity ? `parity ${px(parity)}` : "holdings pending"} />
            </>
          )}
          <Stat k="Macro" v={model?.regime.label ?? "—"} d={model?.regime.score == null ? "macro incomplete" : `score ${model.regime.score.toFixed(2)}`} />
          {(() => { const band = model?.signals?.confidence?.buy?.band; const ratio = model?.signals?.confidence?.buy?.ratio ?? vr?.vol_ratio;
            return <Stat k="Volatility" v={band ? band[0].toUpperCase() + band.slice(1) : vr?.regime ? vr.regime[0].toUpperCase() + vr.regime.slice(1) : "—"}
              d={ratio != null ? `${ratio.toFixed(2)}× its 3-year norm` : "waiting on history"} c={band === "stormy" || band === "extreme" ? "up" : undefined} />; })()}
          <p className={live ? "live on" : "live"}>
            <i />
            {live ? "Connected" : visible ? "Reconnecting" : "Paused in background"}
          </p>
        </div>
      </header>

      {(dash.warnings.length > 0 || problem) && (
        <div className="warnings">
          {problem && <p>{problem}</p>}
          {dash.warnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </div>
      )}

      {model && <Guard name="briefing"><Briefing model={model} dial={dial} mark={mark} symbol={deskMeta.symbol} /></Guard>}

      <div className="desk">
        <Guard name="chart"><section className="card chart-card">
          <div className="card-head">
            <div className="seg" role="group" aria-label="Chart range">
              {RANGES.map((item) => (
                <button key={item} type="button" aria-pressed={range === item} onClick={() => setRange(item)}>
                  {item}
                </button>
              ))}
            </div>
            <div className="layers">
              <Layer on={layers.trend} label="Trendlines" swatch="#e4b15a" disabled={chart?.mode === "intraday"} click={() => setLayers({ ...layers, trend: !layers.trend })} />
              <Layer on={layers.ma} label="Averages" swatch="#b7d18c" disabled={chart?.mode === "intraday"} click={() => setLayers({ ...layers, ma: !layers.ma })} />
              <Layer on={layers.signals} label="Daily signals" swatch="#c5e09a" click={() => setLayers({ ...layers, signals: !layers.signals })} />
              <Layer on={layers.swing !== "off"} label={layers.swing === "monthly" ? "Swing: monthly" : layers.swing === "weekly" ? "Swing: weekly" : "Swing calls"} swatch="#5fe07f"
                click={() => setLayers({ ...layers, swing: layers.swing === "off" ? "weekly" : layers.swing === "weekly" ? "monthly" : "off" })} />
              <Layer on={layers.atr} label="ATR bands" swatch="#8fd3ff" disabled={chart?.mode === "intraday"} click={() => setLayers({ ...layers, atr: !layers.atr })} />
              <Layer on={layers.gaps} label="Gaps" swatch="#e0a050" disabled={chart?.mode === "intraday"} click={() => setLayers({ ...layers, gaps: !layers.gaps })} />
              <Layer on={layers.range} label="1–2M range" swatch="#8fd3ff" disabled={chart?.mode === "intraday"} click={() => setLayers({ ...layers, range: !layers.range })} />
              <Layer on={layers.targets} label="Old model overlays" swatch="#7a7060" disabled={chart?.mode === "intraday"} click={() => setLayers({ ...layers, targets: !layers.targets })} />
              {!nasdaq && <Layer on={layers.parity} label="Parity" swatch="#b7d18c" click={() => setLayers({ ...layers, parity: !layers.parity })} />}
            </div>
          </div>
          {chart?.mode === "daily" && (
            <p className="chart-note">
              Support and resistance are drawn through confirmed past pivots and stop at today; they are not forecasts.
              {layers.signals ? ` Arrows are the “${DIAL_LABEL[dial]}” daily signals; brighter and bigger = better measured odds, dim = low odds.` : ""}
              {layers.swing !== "off" ? ` Dots mark ${layers.swing} swing calls (W/M): green bullish, red bearish, brighter = stronger.` : ""}
              {(chart.range === "5Y" || chart.range === "10Y") && " Log scale."}
            </p>
          )}
          {chart?.mode === "intraday" && <p className="chart-note">Session VWAP (dotted). {layers.signals ? `BUY / SELL arrows are daily signals (“${DIAL_LABEL[dial]}” setting), shown at the close of the day they fired. Choose “Frequent” in the signals panel for more arrows.` : ""}</p>}
          {chartError && <p className="chart-note warn">{chartError}</p>}
          <ChartPane payload={chart} horizon={horizon} target={target} parity={nasdaq ? null : parity} layers={layers} dial={dial} ranges={ranges} />
          <p className="chart-credit">
            <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">Charts by TradingView</a>
          </p>
        </section></Guard>

        <aside className="rail">
          {model?.swing_stance && <Guard name="swing outlook"><SwingOutlook s={model.swing_stance} /></Guard>}
          {model?.oracle && <Guard name="fortune teller"><FortuneTeller o={model.oracle} symbol={deskMeta.symbol} /></Guard>}
          {model?.signals && <Guard name="signals"><SignalsPanel tape={model.signals} recon={model.reconciliation} desk={desk} dial={dial} setDial={setDial} /></Guard>}
        </aside>
      </div>

      <div className="desk-tabs" role="tablist" aria-label="Desk sections">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>{label}</button>
        ))}
      </div>

      <Guard key={tab} name={TABS.find(([id]) => id === tab)?.[1] ?? "tab"}><div className="tab-body" role="tabpanel">
        {tab === "scorecard" && (model?.scorecard
          ? <Scorecard rows={model.scorecard} symbol={deskMeta.symbol} />
          : <section className="card"><p className="fine">The scorecard appears once the desk has loaded its history and events.</p></section>)}
        {tab === "levels" && <>
          {model?.pricemap && <PriceMapCard pm={model.pricemap} symbol={deskMeta.symbol} />}
          <section className="card context">
            <h2>Market and levels</h2>
            <div className="macro">
              {!nasdaq && <Macro label="Bitcoin" leg={quote.legs.btc} signal={signalText(model, "btc")} />}
              <Macro label="QQQ" leg={quote.legs.qqq} signal={signalText(model, "qqq")} />
              <Macro label="VIX" leg={quote.legs.vix} signal={signalText(model, "vix")} plain />
              <Macro label="Dollar" leg={quote.legs.dxy} signal={signalText(model, "dxy")} plain />
              <Macro label="10-year" leg={quote.legs.us10y} signal={signalText(model, "us10y")} yield />
            </div>
            {model && <p className="story-line">{model.regime.sentence}</p>}
            <div className="split">
              <div>
                <h3>History</h3>
                <dl className="facts">
                  {RETURNS.map(([key, label]) => (
                    <div key={key}>
                      <dt>{label}</dt>
                      <dd className={cls(model?.returns[key])}>{pct(model?.returns[key])}</dd>
                    </div>
                  ))}
                </dl>
              </div>
              <div>
                <h3>Levels</h3>
                <dl className="facts">
                  <Level label="50-session" price={model?.levels.sma50} mark={mark} />
                  <Level label="200-session" price={model?.levels.sma200} mark={mark} />
                  <Level label="252-session high" price={model?.levels.high252} mark={mark} when={model?.levels.high252_date} />
                  <Level label="252-session low" price={model?.levels.low252} mark={mark} when={model?.levels.low252_date} />
                  <Level label="Last swing high" price={model?.levels.swing_high} mark={mark} />
                  <Level label="Last swing low" price={model?.levels.swing_low} mark={mark} />
                </dl>
              </div>
            </div>
            <dl className="facts thirds">
              <div><dt>RSI 14</dt><dd>{model?.levels.rsi14 ?? "—"}</dd></div>
              <div><dt>Vol 20d</dt><dd>{model?.levels.vol20 == null ? "—" : `${Math.round(model.levels.vol20 * 100)}%`}</dd></div>
              <div><dt>Vol 60d</dt><dd>{model?.levels.vol60 == null ? "—" : `${Math.round(model.levels.vol60 * 100)}%`}</dd></div>
              <div><dt>Drawdown 1y</dt><dd className="down">{pct(model?.levels.dd252)}</dd></div>
              <div><dt>Drawdown 3y</dt><dd className="down">{pct(model?.levels.dd756)}</dd></div>
              <div><dt>Volume vs 60d</dt><dd>{model?.levels.volume_ratio == null ? "—" : `${model.levels.volume_ratio.toFixed(2)}×`}</dd></div>
              <div><dt>{nasdaq ? "QQQ beta 63d" : "Beta 63d"}</dt><dd>{model?.beta.s63 ? model.beta.s63.beta.toFixed(2) : "—"}</dd></div>
              <div><dt>{nasdaq ? "QQQ corr 63d" : "Corr 63d"}</dt><dd>{model?.beta.s63 ? model.beta.s63.corr.toFixed(2) : "—"}</dd></div>
              <div><dt>{nasdaq ? "QQQ beta 1y" : "Beta 1y"}</dt><dd>{model?.beta.s252 ? model.beta.s252.beta.toFixed(2) : "—"}</dd></div>
              <div><dt>Equity beta</dt><dd>{quote.equity_beta == null ? "—" : quote.equity_beta.toFixed(2)}</dd></div>
              <div><dt>Market cap</dt><dd>{compactUsd(quote.market_cap)}</dd></div>
              <div><dt>Volume</dt><dd>{quote.volume == null ? "—" : compactUsd(quote.volume).replace("$", "")}</dd></div>
            </dl>
            <details className="read">
              <summary>How to read the band</summary>
              <ul>
                {dash.assumptions.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </details>
          </section>
        </>}
        {tab === "outlook" && <>
          {model && <OutlookCard forecasts={model.forecasts ?? []} seasonality={model.seasonality} events={dash.events} quarters={dash.quarters} mark={mark} name={deskMeta.name} stress={model.stress} />}
          {model?.event_impact && <EventsCard ev={model.event_impact} symbol={deskMeta.symbol} deskId={desk} onChanged={reload} />}
          {model?.seasonality && <SeasonalCard s={model.seasonality} name={deskMeta.symbol} />}
        </>}
        {tab === "business" && <>
          {isTesla && dash.quarters && <QuartersCard q={dash.quarters} />}
          {nasdaq ? <FactorPanel factor={dash.factor} /> : (
          <section className="card">
            <div className="card-head">
              <h2>Treasury</h2>
              {treasury?.filing_url && (
                <a href={treasury.filing_url} target="_blank" rel="noreferrer">8-K</a>
              )}
            </div>
            {treasury ? (
              <>
                <p className="hero small">{num(treasury.btc)} <span>BTC</span></p>
                <p className="fine">
                  {treasury.as_of ? `As of ${prettyDay(treasury.as_of)}` : treasury.source} · {pct(treasury.supply_pct, 2)} of 21 million
                  {treasury.period_btc ? ` · last filing bought ${num(treasury.period_btc)} at ${px(treasury.period_avg, 0)}` : ""}
                </p>
                <div className="meter" aria-hidden>
                  <span style={{ width: `${Math.min(100, treasury.supply_pct * 100 * 8)}%` }} />
                </div>
                <dl className="facts">
                  <div><dt>Bitcoin value</dt><dd>{compactUsd(btcValue)}</dd></div>
                  <div><dt>Cost basis</dt><dd>{compactUsd(treasury.cost_usd)}</dd></div>
                  <div><dt>Unrealized</dt><dd className={cls(pnl)}>{compactUsd(pnl)}</dd></div>
                  <div><dt>Average cost</dt><dd>{px(treasury.avg_cost, 0)}</dd></div>
                  <div><dt>USD reserve</dt><dd>{compactUsd(treasury.usd_reserve)}</dd></div>
                  <div><dt>USD cash</dt><dd>{compactUsd(treasury.usd_cash)}</dd></div>
                  <div><dt>BTC per share</dt><dd>{treasury.shares ? (treasury.btc / treasury.shares).toFixed(5) : "—"}</dd></div>
                  <div><dt>Price in BTC</dt><dd>{btcLast ? (mark / btcLast).toFixed(5) : "—"}</dd></div>
                </dl>
                <p className="fine">Gross parity ignores debt and preferred stock and is not official mNAV. Basic shares: {num(treasury.shares / 1e6, 2)}M.</p>
                {treasury.share_count_note && <p className="fine">{treasury.share_count_note}</p>}
                {treasury.coingecko_mnav != null && (
                  <p className="fine">CoinGecko publishes its own mNAV at {treasury.coingecko_mnav.toFixed(2)}×.</p>
                )}
              </>
            ) : (
              <p className="fine">Holdings show up once an 8-K or CoinGecko answers.</p>
            )}
          </section>
          )}
          {(dash.street || dash.earnings) && (
            <section className="card">
              <div className="card-head"><h2>Street and earnings</h2></div>
              {dash.street && (
                <div className="street">
                  <div className="street-row">
                    <div>
                      <p className="k">Street mean</p>
                      <p className="street-px">{px(dash.street.mean)}</p>
                    </div>
                    <Spark rows={dash.street.history} />
                  </div>
                  <p className="fine">
                    Nasdaq prints {dash.street.buy ?? "—"} buy, {dash.street.hold ?? "—"} hold, {dash.street.sell ?? "—"} sell, from {px(dash.street.low)} to {px(dash.street.high)}.
                    {dash.street.history.length > 1 && (
                      <> Consensus was {px(dash.street.history[0].target)} on {prettyDay(dash.street.history[0].date)}.</>
                    )}
                  </p>
                </div>
              )}
              {dash.earnings && (
                <p className="fine" style={{ marginTop: 10 }}>
                  Reported EPS for {dash.earnings.fiscal} was {px(dash.earnings.eps)} versus a {px(dash.earnings.consensus)} consensus
                  {dash.earnings.surprise_pct != null ? ` (${pct(dash.earnings.surprise_pct, 0)})` : ""}, on {dash.earnings.reported}.
                  {!nasdaq && " Strategy's EPS swings with bitcoin accounting."}
                </p>
              )}
            </section>
          )}
        </>}
        {tab === "news" && (
          <section className="card news">
            <div className="card-head">
              <h2>Sentiment</h2>
              <span className={dash.sentiment.label === "Negative" ? "down" : dash.sentiment.label === "Positive" ? "up" : "faint"}>
                {dash.sentiment.label}
              </span>
            </div>
            <Spectrum sentiment={dash.sentiment} />
            <p className="fine">{dash.sentiment.note}</p>
            <div className="card-head">
              <h2>News</h2>
              <span className="faint">{news.length}</span>
            </div>
            <div className="chips" role="group" aria-label="News filter">
              {filters.map(([id, label]) => (
                <button key={id} type="button" aria-pressed={filter === id} onClick={() => { setFilter(id); setExpanded(false); }}>
                  {label}
                </button>
              ))}
            </div>
            <ul className="tape">
              {(expanded ? news : news.slice(0, 8)).map((item) => (
                <li key={item.id}>
                  <a href={item.url} target="_blank" rel="noreferrer">
                    <span className={`tone ${item.tone}`} aria-hidden />
                    <span className="tape-body">
                      <span className="tape-title">{item.title}</span>
                      <span className="tape-meta">
                        {item.source} · {ago(item.published)}
                        {item.tags.slice(0, 2).map((tag) => (
                          <em key={tag}>{tag}</em>
                        ))}
                      </span>
                    </span>
                  </a>
                </li>
              ))}
            </ul>
            {news.length === 0 && <p className="fine">Nothing in this filter.</p>}
            {news.length > 8 && (
              <button type="button" className="more" onClick={() => setExpanded((value) => !value)}>
                {expanded ? "Show fewer" : `Show all ${news.length}`}
              </button>
            )}
          </section>
        )}
        {tab === "research" && <>
          <section className="card research-intro">
            <h2>Research and legacy tools</h2>
            <p className="fine">Paper strategies, the old scenario model and exploratory scores. They are kept for transparency; none has a confirmed edge, and the legacy scenario prices are not calibrated forecasts.</p>
          </section>
          {model?.rider && <RiderPanel r={model.rider} />}
          {model?.swing && <SwingPanel swing={model.swing} forecasts={model.forecasts ?? []} />}
          <section className="card">
            <div className="card-head">
              <h2>{nasdaq ? "If the Nasdaq 100 moves" : "If bitcoin moves"}</h2>
              <div className="seg">
                <button type="button" aria-pressed={shockSpan === "h21"} onClick={() => setShockSpan("h21")}>21d</button>
                <button type="button" aria-pressed={shockSpan === "h63"} onClick={() => setShockSpan("h63")}>63d</button>
              </div>
            </div>
            <div className="shock-read">
              <b className={cls(shock)}>{shock > 0 ? "+" : ""}{shock}%</b>
              <span>{nasdaq ? "Nasdaq 100 from here" : "bitcoin from here"}</span>
            </div>
            <input
              className="slider"
              type="range"
              min={-40}
              max={40}
              step={1}
              value={shock}
              aria-label={nasdaq ? "Nasdaq 100 move assumption" : "Bitcoin move assumption"}
              onChange={(event) => setShock(Number(event.target.value))}
            />
            <div className="presets">
              {[-20, -10, 0, 10, 20, 40].map((value) => (
                <button key={value} type="button" aria-pressed={shock === value} onClick={() => setShock(value)}>
                  {value > 0 ? `+${value}` : value}
                </button>
              ))}
            </div>
            <div className="shock-grid">
              <div>
                <p className="k">History</p>
                <p className="shock-px">{historyPrice == null ? "—" : px(historyPrice)}</p>
                <p className="fine">
                  {history
                    ? `${history.tight ? "Matched" : "Nearest"} ${history.n} stretches · ${pct(history.p10)} to ${pct(history.p90)}`
                    : "Waiting on paired history."}
                </p>
              </div>
              <div>
                <p className="k">Beta {beta == null ? "" : beta.toFixed(2)}</p>
                <p className="shock-px">{mapped == null ? "—" : px(mapped)}</p>
                <p className="fine">Arithmetic-return shock through the 63-session beta, with zero alpha. This sensitivity map is not a horizon forecast; the beta is held fixed.</p>
              </div>
            </div>
          </section>
          <section className="card target-card">
            <div className="card-head">
              <h2>Legacy scenarios</h2>
              <div className="seg" role="group" aria-label="Horizon">
                <button type="button" aria-pressed={horizon === "m1"} onClick={() => setHorizon("m1")}>1M</button>
                <button type="button" aria-pressed={horizon === "q1"} onClick={() => setHorizon("q1")}>1Q</button>
              </div>
            </div>
            {target ? (
              <>
                <p className="hero">{px(target.base)}</p>
                <p className={`hero-sub ${cls(upside)}`}>
                  {pct(upside)} from the live mark · band {px(target.bear)} – {px(target.bull)}
                </p>
                {sigma != null && (
                  <p className="fine">A one-sigma move over these {target.sessions} sessions, at the last 20-session vol, is {pct(sigma, 0)}.</p>
                )}
                {target.likely && <LikelyBlock likely={target.likely} sessions={target.sessions} close={quote.last} />}
                <table className="parts">
                  <tbody>
                    {target.parts.map((part) => (
                      <tr key={part.name} title={part.detail}>
                        <th>{part.name}</th>
                        <td>{px(part.base)}</td>
                        <td className="faint">{Math.round(part.weight * 100)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {target.notes.length > 0 && (
                  <ul className="notes">
                    {target.notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                )}
                <div className="story">
                  {(dash.story[horizon] || []).map((line) => (
                    <p key={line}>{line}</p>
                  ))}
                </div>
              </>
            ) : (
              <p className="fine">The model needs the daily history before it can print a band.</p>
            )}
          </section>
          {model?.stance && (
            <details className="card stance-card">
              <summary>Exploratory monthly votes</summary>
              <div className="card-head">
                <h2>Monthly context</h2>
                <p className={`stance-pill ${stanceClass(model.stance.label)}`}>{model.stance.label}</p>
              </div>
              <p className="readout">{model.stance.summary}</p>
              <ul className="stance-rows">
                {model.stance.rows.map((row) => (
                  <li key={row.id}>
                    <div className="stance-top">
                      <span>{row.name}</span>
                      <em className={stanceClass(row.vote_label)}>{row.vote_label}</em>
                    </div>
                    <p className="fine">{row.detail}</p>
                  </li>
                ))}
              </ul>
              <p className="fine stance-record">{model.stance.record}</p>
            </details>
          )}
        </>}
      </div></Guard>
    </div>
  );
}

function Spectrum({ sentiment }: { sentiment: Sentiment }) {
  const scaled = sentiment.score == null ? null : Math.max(-1, Math.min(1, sentiment.score / 0.5));
  const left = scaled == null ? null : Math.min(98, Math.max(2, ((scaled + 1) / 2) * 100));
  return (
    <div>
      <div className="spectrum" role="img" aria-label={sentiment.score == null ? "No sentiment score" : `Sentiment ${sentiment.score.toFixed(2)}`}>
        <div className="spectrum-track" />
        {left != null && <div className="spectrum-mark" style={{ left: `${left}%` }} />}
      </div>
      <div className="spectrum-labels">
        <span>Negative</span>
        <span>Mixed</span>
        <span>Positive</span>
      </div>
    </div>
  );
}

function FactorPanel({ factor }: { factor: FactorCard | null }) {
  const link = factor?.yield252 ?? factor?.yield63 ?? null;
  const weak = link != null && Math.abs(link.corr) < 0.25;
  const bp = factor?.yield_change_21 == null ? null : factor.yield_change_21 * 100;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Nasdaq link</h2>
        <span className="faint">{factor?.symbol ?? "QQQ"}</span>
      </div>
      {factor ? (
        <>
          <dl className="facts">
            <div><dt>Beta, 63 sessions</dt><dd>{factor.nasdaq63 ? factor.nasdaq63.beta.toFixed(2) : "—"}</dd></div>
            <div><dt>Correlation, 63</dt><dd>{factor.nasdaq63 ? factor.nasdaq63.corr.toFixed(2) : "—"}</dd></div>
            <div><dt>Beta, 252 sessions</dt><dd>{factor.nasdaq252 ? factor.nasdaq252.beta.toFixed(2) : "—"}</dd></div>
            <div><dt>Correlation, 252</dt><dd>{factor.nasdaq252 ? factor.nasdaq252.corr.toFixed(2) : "—"}</dd></div>
            <div><dt>10-year</dt><dd>{factor.yield_last == null ? "—" : `${factor.yield_last.toFixed(2)}%`}</dd></div>
            <div>
              <dt>10-year, 21 sessions</dt>
              <dd className={bp == null ? "" : cls(bp)}>{bp == null ? "—" : `${bp > 0 ? "+" : ""}${bp.toFixed(0)} bp`}</dd>
            </div>
          </dl>
          <p className="fine">
            {link
              ? `A one-point move in the 10-year lined up with a ${pct(link.beta)} stock move over ${link.n} sessions, correlation ${link.corr.toFixed(2)}.`
              : "The 10-year day-to-day link is not measured on this tape, so the yield stays in the macro score."}
            {weak ? " That day-to-day link is weak, so the yield stays in the macro score." : ""}
          </p>
        </>
      ) : (
        <p className="fine">The Nasdaq link shows up once QQQ history loads.</p>
      )}
    </section>
  );
}

function share(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function LikelyBlock({ likely, sessions, close }: { likely: Likely; sessions: number; close: number | null }) {
  const resRet = likely.resistance != null && close ? likely.resistance / close - 1 : null;
  const hasChannel = likely.above_resistance != null && likely.inside != null && likely.below_support != null;
  return (
    <div className="likely">
      <p className="k">Historical median path</p>
      <p className="likely-px">
        <b className={cls(likely.return)}>{pct(likely.return)}</b>
        <span>to {px(likely.price)}</span>
      </p>
      <p className="fine">
        {share(likely.near)} of {likely.n} overlapping historical stretches finished within 10% of this price. This is not a calibrated forecast probability.
      </p>
      {likely.resistance != null && (
        <p className="likely-res">
          Resistance in {sessions} sessions is {px(likely.resistance)}
          {resRet != null && <span className={cls(resRet)}>{pct(resRet)}</span>}
        </p>
      )}
      {hasChannel && (
        <>
          <div className="odds-bar" aria-hidden>
            <i className="up" style={{ width: `${likely.above_resistance! * 100}%` }} />
            <i className="mid" style={{ width: `${likely.inside! * 100}%` }} />
            <i className="down" style={{ width: `${likely.below_support! * 100}%` }} />
          </div>
          <p className="fine">
            {share(likely.above_resistance!)} finished at or above that projected resistance
            {likely.support != null ? `, ${share(likely.inside!)} finished between ${px(likely.support)} and ${px(likely.resistance)}` : ""}
            {likely.support != null ? `, ${share(likely.below_support!)} finished under ${px(likely.support)}` : ""}.
          </p>
        </>
      )}
    </div>
  );
}

function stanceClass(label: string | undefined): string {
  if (label === "Buy" || label === "Buy setup") return "up";
  if (label === "Sell" || label === "Exit / avoid") return "down";
  return "aside";
}

function signalText(model: Dashboard["model"], id: string): string | null {
  return model?.regime.signals.find((signal) => signal.id === id)?.text ?? null;
}

function Stat({ k, v, d, c }: { k: string; v: string; d?: string; c?: string }) {
  return (
    <div className="stat">
      <p className="k">{k}</p>
      <p className="stat-v">{v}</p>
      {d && <p className={`fine ${c ?? ""}`}>{d}</p>}
    </div>
  );
}

function Layer({ on, label, swatch, click, disabled }: { on: boolean; label: string; swatch: string; click: () => void; disabled?: boolean }) {
  return (
    <button type="button" className="layer" aria-pressed={on} disabled={disabled} onClick={click}>
      <i style={{ background: swatch, opacity: on && !disabled ? 1 : 0.25 }} />
      {label}
    </button>
  );
}

function Macro({
  label,
  leg,
  signal,
  plain,
  yield: isYield,
}: {
  label: string;
  leg: { last: number; change: number | null; change_pct: number | null } | null;
  signal: string | null;
  plain?: boolean;
  yield?: boolean;
}) {
  let session = "—";
  let tone = "flat";
  if (leg) {
    if (isYield && leg.change != null) {
      const bp = leg.change * 100;
      session = `${bp > 0 ? "+" : ""}${bp.toFixed(1)} bp`;
      tone = cls(leg.change);
    } else if (plain && leg.change != null) {
      session = `${leg.change > 0 ? "+" : ""}${num(leg.change, 2)}`;
      tone = cls(leg.change);
    } else {
      session = pct(leg.change_pct);
      tone = cls(leg.change_pct);
    }
  }
  const last = !leg ? "—" : isYield ? `${leg.last.toFixed(3)}%` : plain ? num(leg.last, 2) : leg.last >= 1000 ? px(leg.last, 0) : px(leg.last);
  return (
    <div className="macro-cell">
      <p className="k">{label}</p>
      <p className="macro-px">{last}</p>
      <p className={`fine ${tone}`}>{session}</p>
      <p className="fine">{signal && signal !== "—" ? `21d ${signal}` : "21d —"}</p>
    </div>
  );
}

function Level({ label, price, mark, when }: { label: string; price?: number | null; mark: number; when?: string }) {
  const gap = price && mark ? mark / price - 1 : null;
  return (
    <div>
      <dt>
        {label}
        {when ? ` · ${prettyDay(when)}` : ""}
      </dt>
      <dd>
        {px(price)} <span className={cls(gap)}>{pct(gap)}</span>
      </dd>
    </div>
  );
}

function Spark({ rows }: { rows: { target: number }[] }) {
  if (rows.length < 2) return null;
  const values = rows.map((row) => row.target);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const w = 128;
  const h = 36;
  const d = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * w;
      const y = h - ((value - lo) / (hi - lo || 1)) * (h - 2) - 1;
      return `${index ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} width={w} height={h} aria-hidden>
      <path d={d} />
    </svg>
  );
}

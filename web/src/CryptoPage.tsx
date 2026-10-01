import { useEffect, useRef, useState } from "react";
import { ColorType, createChart, type IChartApi, type Time } from "lightweight-charts";
import { compactUsd, pct, px } from "./format";

type Condition = { id: string; label: string; group: string; status: "primary" | "confirmed" | "exploratory"; active: boolean;
  h30: number; h30_ci: [number, number]; h90: number; h90_ci: [number, number]; sol_h30: number | null; verdict: string };
type LiqBin = { price: number; long_usd: number; short_usd: number };
type Crypto = {
  symbol: string; as_of: string; price: number; close: number; change_24h: number | null; change_7d: number; change_30d: number;
  levels: { sma20: number; sma50: number; sma200: number; high_365: number; low_365: number; drawdown: number };
  regime: { bull: boolean; above_200: boolean; sma200_rising: boolean; note: string };
  dca: { grade: "good" | "fair" | "weak" | "avoid"; word: string; above_50: boolean; above_20: boolean; edge_now: number | null;
    conditions: Condition[]; passed: boolean; strategy: { real: number; null: number } | null; test_coins: number };
  funding: { now_8h: number | null; annualized: number | null; avg30_daily: number | null; percentile_1y: number | null; premium: number | null;
    series: { time: number; rate: number }[] };
  positioning: { oi_usd: number; oi_change_24h: number | null; oi_change_7d: number | null; oi_series: { time: number; usd: number }[];
    long_short_accounts: number | null; long_share_accounts: number | null; long_short_top_positions: number | null;
    ls_series: { time: number; ratio: number }[]; taker_buy_share_24h: number | null };
  liquidations: {
    map: null | { bins: LiqBin[]; hours: number; largest_long: { price: number; usd: number; distance: number } | null;
      largest_short: { price: number; usd: number; distance: number } | null; long_total: number; short_total: number; note: string };
    recent: { rows: { time: number; side: "long" | "short"; price: number; size: number }[]; count: number; longs: number; shorts: number; hours: number | null; note: string };
  };
  chart: { time: string; open: number; high: number; low: number; close: number }[];
  coins: string[];
};

const GRADE_COLOR = { good: "#5fe07f", fair: "#a8dc86", weak: "#c9b27a", avoid: "#ff5a3c" } as const;
const signed = (v: number | null | undefined, d = 1) => (v == null ? "—" : `${v >= 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(d)}%`);
const coinFromUrl = () => new URLSearchParams(window.location.search).get("coin")?.toUpperCase() || "SOL";

export function CryptoPage() {
  const [coin, setCoin] = useState(coinFromUrl);
  const [data, setData] = useState<Crypto | null>(null);
  const [error, setError] = useState("");
  const [budget, setBudget] = useState(100);

  useEffect(() => {
    let stop = false;
    const load = () => fetch(`/api/crypto?symbol=${coin}`).then(r => (r.ok ? r.json() : r.json().then(b => Promise.reject(new Error(b.detail)))))
      .then((d: Crypto) => { if (!stop) { setData(d); setError(""); } })
      .catch(e => { if (!stop) setError(e instanceof Error ? e.message : "The crypto feeds did not answer."); });
    load();
    const t = window.setInterval(load, 60000);
    const url = new URL(window.location.href);
    url.searchParams.set("coin", coin);
    window.history.replaceState({}, "", url);
    return () => { stop = true; window.clearInterval(t); };
  }, [coin]);

  if (error && !data) return <main className="boot"><h1>The crypto desk didn't load.</h1><p>{error}</p></main>;
  if (!data || data.symbol !== coin) return <main className="boot"><h1>Pulling {coin}.</h1><p>Binance spot and futures for price, funding, open interest and positioning; OKX for recent liquidations.</p></main>;
  const d = data;
  const g = GRADE_COLOR[d.dca.grade];
  return <div className="page crypto">
    <header className="topbar">
      <div className="quote-block">
        <div className="quote-name"><strong>{d.symbol}</strong><span>USDT perpetual · Binance</span></div>
        <div className="quote-px"><b>{px(d.price, d.price < 10 ? 4 : 2)}</b><em className={(d.change_24h ?? 0) >= 0 ? "up" : "down"}>{signed(d.change_24h, 2)} <span>today</span></em></div>
        <p className="quote-meta">7 days {signed(d.change_7d)} · 30 days {signed(d.change_30d)} · {signed(d.levels.drawdown)} from its 1-year high · daily data to {d.as_of}</p>
      </div>
      <div className="coin-pick" role="tablist" aria-label="Coin">
        {d.coins.map(c => <button key={c} type="button" role="tab" aria-selected={c === coin} onClick={() => setCoin(c)}>{c}</button>)}
      </div>
    </header>

    <section className="crypto-hero">
      <div className="dca-lead" style={{ borderLeftColor: g }}>
        <p className="k">DCA entry conditions · {d.symbol}</p>
        <p className="dca-word" style={{ color: g }}>{d.dca.word}</p>
        <p className="fine">{d.dca.above_50 ? "Above" : "Below"} its 50-day average ({px(d.levels.sma50)}) and {d.dca.above_20 ? "above" : "below"} its 20-day ({px(d.levels.sma20)}).
          {d.dca.edge_now != null ? ` Across ${d.dca.test_coins} coins tested in advance, days like this were followed by ${signed(d.dca.edge_now)} over 30 days versus other days.` : ""}</p>
        <p className="fine regime">{d.regime.bull ? "Bull regime confirmed" : "Bull regime not confirmed"}: price {d.regime.above_200 ? "above" : "below"} the 200-day ({px(d.levels.sma200)}), which is {d.regime.sma200_rising ? "rising" : "falling"}.
          {!d.regime.bull ? " Your bull-market view is not yet in the price trend." : ""}</p>
      </div>
      <Planner d={d} budget={budget} setBudget={setBudget} />
    </section>

    <div className="crypto-grid">
      <section className="card span2"><div className="card-head"><h2>Price, 20 / 50 / 200-day</h2><span className="fine">daily</span></div><CryptoChart d={d} /></section>
      <LiqMap d={d} />
      <Evidence d={d} />
      <Funding d={d} />
      <Positioning d={d} />
      <RecentLiqs d={d} />
    </div>
  </div>;
}

function Planner({ d, budget, setBudget }: { d: Crypto; budget: number; setBudget: (v: number) => void }) {
  const extra = d.dca.grade === "good" ? budget * 0.5 : d.dca.grade === "fair" ? budget * 0.25 : 0;
  return <div className="dca-plan card">
    <div className="card-head"><h2>This week's plan</h2></div>
    <label className="fine">Weekly DCA ($) <input type="number" min={0} step={10} value={budget} onChange={e => setBudget(Math.max(0, Number(e.target.value) || 0))} /></label>
    <p className="plan-line"><b>{compactUsd(budget)}</b> base buy, every week, no matter what.</p>
    <p className="plan-line"><b>{compactUsd(extra)}</b> extra from a reserve {extra ? `(conditions are ${d.dca.grade})` : "(none: conditions are weak)"}.</p>
    <p className="fine">Why steady first: tilting a weekly DCA toward trend days did not improve a full year's result once a random-walk control was applied ({signed(d.dca.strategy?.real)} vs {signed(d.dca.strategy?.null)} for chance). The trend edge is real over 30–90 days, so it only steers the optional extra.</p>
  </div>;
}

function Evidence({ d }: { d: Crypto }) {
  const label = { primary: "pre-registered, passed", confirmed: "pre-registered", exploratory: "measured, not pre-registered" } as const;
  return <section className="card span2">
    <div className="card-head"><h2>What actually preceded better entries</h2><span className="fine">{d.dca.test_coins} coins never used to choose the rules</span></div>
    <table className="parts cond-table"><thead><tr><th>Condition</th><th>Now</th><th>Next 30 days vs other days</th><th>Next 90 days</th><th>Verdict</th></tr></thead><tbody>
      {d.dca.conditions.map(c => <tr key={c.id} className={c.active ? "on" : ""}>
        <th>{c.label}<span className={`ev-badge ${c.status}`}>{label[c.status]}</span></th>
        <td>{c.active ? "●" : "·"}</td>
        <td className={c.h30 >= 0 ? "up" : "down"}>{signed(c.h30)} <span className="fine">({signed(c.h30_ci[0], 0)} to {signed(c.h30_ci[1], 0)})</span></td>
        <td className={c.h90 >= 0 ? "up" : "down"}>{signed(c.h90)}</td>
        <td className={c.verdict === "better entries" ? "up" : c.verdict === "worse entries" ? "down" : "faint"}>{c.verdict}</td>
      </tr>)}
    </tbody></table>
    <p className="fine">Forward return from the signal day's close, minus that of other days, pooled over SOL, BNB, XRP, ADA, DOGE, AVAX, LINK, DOT, LTC, BCH, NEAR, ATOM, UNI and AAVE (rules chosen on BTC and ETH only). In these data crypto trended: buying strength beat buying dips, and the popular "buy negative funding / buy the liquidation flush" entries were followed by <b>worse</b> 30-day returns. "Perp below spot" is flagged on most days, so treat its number with caution.</p>
  </section>;
}

function Funding({ d }: { d: Crypto }) {
  const f = d.funding;
  const s = f.series;
  const max = Math.max(...s.map(x => Math.abs(x.rate)), 1e-6);
  const neg = d.dca.conditions.find(c => c.id === "funding_neg");
  return <section className="card">
    <div className="card-head"><h2>Funding rate</h2><span className="ev-badge confirmed">tested</span></div>
    <div className="kv3">
      <div><p className="k">Now (8h)</p><p className={`big ${(f.now_8h ?? 0) >= 0 ? "up" : "down"}`}>{f.now_8h == null ? "—" : `${(f.now_8h * 100).toFixed(4)}%`}</p></div>
      <div><p className="k">Annualized</p><p className="big">{signed(f.annualized, 1)}</p></div>
      <div><p className="k">vs past year</p><p className="big">{f.percentile_1y == null ? "—" : `${Math.round(f.percentile_1y * 100)}th pct`}</p></div>
    </div>
    <svg className="bars" viewBox={`0 0 ${s.length} 60`} preserveAspectRatio="none" role="img" aria-label="Funding, last 90 days">
      <line x1="0" x2={s.length} y1="30" y2="30" className="zero" />
      {s.map((x, k) => <rect key={k} x={k} width={0.9} y={x.rate >= 0 ? 30 - (x.rate / max) * 28 : 30} height={Math.abs(x.rate / max) * 28} className={x.rate >= 0 ? "pos" : "neg"} />)}
    </svg>
    <p className="fine">Last 90 days, every 8 hours. Positive = longs pay shorts. {neg ? `Negative-funding days were followed by ${signed(neg.h30)} over 30 days versus other days: a crowded short has not been a reliable buy signal.` : ""}</p>
  </section>;
}

function Spark({ values, cls }: { values: number[]; cls?: string }) {
  if (values.length < 2) return null;
  const lo = Math.min(...values), hi = Math.max(...values);
  const pts = values.map((v, k) => `${(k / (values.length - 1)) * 100},${30 - ((v - lo) / (hi - lo || 1)) * 28}`).join(" ");
  return <svg className={`mini ${cls ?? ""}`} viewBox="0 0 100 32" preserveAspectRatio="none" aria-hidden><polyline points={pts} /></svg>;
}

function Positioning({ d }: { d: Crypto }) {
  const p = d.positioning;
  return <section className="card">
    <div className="card-head"><h2>Positioning</h2><span className="ev-badge untested">live, untested</span></div>
    <div className="pos-row"><div><p className="k">Open interest</p><p className="big">{compactUsd(p.oi_usd)}</p><p className="fine">24h {signed(p.oi_change_24h)} · 7d {signed(p.oi_change_7d)}</p></div>
      <Spark values={p.oi_series.map(x => x.usd)} /></div>
    <div className="pos-row"><div><p className="k">Long / short (accounts)</p><p className="big">{p.long_short_accounts?.toFixed(2) ?? "—"}</p>
      <p className="fine">{p.long_share_accounts != null ? `${Math.round(p.long_share_accounts * 100)}% of accounts long` : ""} · top traders {p.long_short_top_positions?.toFixed(2) ?? "—"}</p></div>
      <Spark values={p.ls_series.map(x => x.ratio)} /></div>
    <dl className="facts"><div><dt>Taker buy share, 24h</dt><dd>{p.taker_buy_share_24h == null ? "—" : `${Math.round(p.taker_buy_share_24h * 100)}%`}</dd></div>
      <div><dt>Perp vs index</dt><dd>{d.funding.premium == null ? "—" : signed(d.funding.premium, 3)}</dd></div></dl>
    <p className="fine">Binance keeps only about 30 days of these, so they cannot be backtested here. Read them as who is leaning which way, not as timing signals.</p>
  </section>;
}

function LiqMap({ d }: { d: Crypto }) {
  const m = d.liquidations.map;
  if (!m) return <section className="card"><div className="card-head"><h2>Liquidation map</h2></div><p className="fine">Not enough open-interest history yet.</p></section>;
  const max = Math.max(...m.bins.map(b => Math.max(b.long_usd, b.short_usd)), 1);
  const bins = [...m.bins].reverse();
  const h = 260, row = h / bins.length;
  const priceY = bins.findIndex(b => b.price < d.price) * row;
  return <section className="card liq-card">
    <div className="card-head"><h2>Liquidation map</h2><span className="ev-badge untested">estimate</span></div>
    <svg viewBox={`0 0 300 ${h}`} className="liq" role="img" aria-label="Estimated liquidation levels by price">
      {bins.map((b, k) => <g key={k}>
        {b.short_usd > 0 && <rect x={150} y={k * row} width={(b.short_usd / max) * 140} height={row * 0.85} className="liq-short" />}
        {b.long_usd > 0 && <rect x={150 - (b.long_usd / max) * 140} y={k * row} width={(b.long_usd / max) * 140} height={row * 0.85} className="liq-long" />}
        {k % 6 === 0 && <text x={2} y={k * row + row} className="liq-lbl">{px(b.price, b.price < 10 ? 3 : 0)}</text>}
      </g>)}
      <line x1={0} x2={300} y1={priceY} y2={priceY} className="liq-now" />
      <text x={298} y={priceY - 3} textAnchor="end" className="liq-lbl now">now {px(d.price, d.price < 10 ? 3 : 2)}</text>
    </svg>
    <div className="liq-keys"><span><i className="liq-long" />Long liquidations (below price)</span><span><i className="liq-short" />Short liquidations (above)</span></div>
    <p className="fine">{m.largest_long ? `Biggest long cluster ${px(m.largest_long.price)} (${signed(m.largest_long.distance)}). ` : ""}{m.largest_short ? `Biggest short cluster ${px(m.largest_short.price)} (${signed(m.largest_short.distance)}). ` : ""}
      Price often runs toward large clusters because liquidations there add fuel, but this is an estimate: {m.note}</p>
  </section>;
}

function RecentLiqs({ d }: { d: Crypto }) {
  const r = d.liquidations.recent;
  return <section className="card">
    <div className="card-head"><h2>Recent liquidations</h2><span className="fine">OKX</span></div>
    <p className="big">{r.longs} long · {r.shorts} short</p>
    <p className="fine">Last {r.count} filled liquidations{r.hours != null ? ` over about ${r.hours.toFixed(1)} hours` : ""}. {r.longs > r.shorts * 2 ? "Longs are being flushed." : r.shorts > r.longs * 2 ? "Shorts are being squeezed." : "Balanced."}</p>
    <ul className="liq-list">{r.rows.slice(0, 8).map((x, k) => <li key={k} className={x.side === "long" ? "down" : "up"}>
      <span>{new Date(x.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span><b>{x.side}</b><span>{px(x.price, x.price < 10 ? 4 : 2)}</span><span className="fine">{x.size} ct</span></li>)}</ul>
    <p className="fine">{r.note} Crash days with heavy liquidations were followed by worse, not better, 30-day returns in the test.</p>
  </section>;
}

function CryptoChart({ d }: { d: Crypto }) {
  const el = useRef<HTMLDivElement | null>(null);
  const chart = useRef<IChartApi | null>(null);
  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      height: 300, layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#b7ad9c" },
      grid: { vertLines: { color: "rgba(228,196,150,0.06)" }, horzLines: { color: "rgba(228,196,150,0.06)" } },
      rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false }, handleScroll: { mouseWheel: false }, handleScale: { mouseWheel: false },
    });
    chart.current = c;
    const ro = new ResizeObserver(() => c.applyOptions({ width: el.current?.clientWidth ?? 600 }));
    ro.observe(el.current);
    return () => { ro.disconnect(); c.remove(); chart.current = null; };
  }, []);
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const candles = c.addCandlestickSeries({ upColor: "#b7d18c", downColor: "#ef7d64", wickUpColor: "#b7d18c", wickDownColor: "#ef7d64", borderVisible: false });
    candles.setData(d.chart.map(b => ({ ...b, time: b.time as Time })));
    const closes = d.chart.map(b => b.close);
    const line = (n: number, color: string) => {
      const s = c.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
      s.setData(d.chart.map((b, k) => (k >= n - 1 ? { time: b.time as Time, value: closes.slice(k - n + 1, k + 1).reduce((a, x) => a + x, 0) / n } : null)).filter(Boolean) as { time: Time; value: number }[]);
      return s;
    };
    const s20 = line(20, "#8fd3ff"), s50 = line(50, "#e4b15a"), s200 = line(200, "#b7a6ff");
    c.timeScale().setVisibleLogicalRange({ from: Math.max(0, d.chart.length - 240), to: d.chart.length });
    return () => { [candles, s20, s50, s200].forEach(s => c.removeSeries(s)); };
  }, [d.symbol, d.as_of]);
  return <><div ref={el} className="crypto-chart" /><p className="fine"><span style={{ color: "#8fd3ff" }}>20-day</span> · <span style={{ color: "#e4b15a" }}>50-day</span> · <span style={{ color: "#b7a6ff" }}>200-day</span></p></>;
}

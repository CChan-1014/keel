import { compactUsd, num, pct, px } from './format';
import type { NextEarnings, QuarterRow, SeasonStats, Seasonality, StressRange, SwingForecast, TeslaQuarters } from './types';

const day = (iso: string | null | undefined) => {
  if (!iso) return '—';
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
};
const pts = (v: number | null | undefined) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(1)} pts`);
const arrow = (v: number | null | undefined) => (v == null ? '' : v >= 0 ? '▲' : '▼');
const tone = (v: number | null | undefined) => (v == null ? '' : v >= 0 ? 'up' : 'down');

function RangeBar({ f, mark }: { f: SwingForecast; mark: number }) {
  const vr = f.vol_range;
  const lows = [f.low, vr?.low, mark].filter((v): v is number => v != null);
  const highs = [f.high, vr?.high, mark].filter((v): v is number => v != null);
  if (f.low == null || f.high == null || !mark) return null;
  const lo = Math.min(...lows) * 0.98, hi = Math.max(...highs) * 1.02;
  const at = (v: number) => `${((v - lo) / (hi - lo)) * 100}%`;
  const span = (a: number, b: number) => ({ left: at(a), width: `${((b - a) / (hi - lo)) * 100}%` });
  return <div className="rbar" role="img" aria-label={`Range ${px(f.low, 0)} to ${px(f.high, 0)}${vr ? `, volatility range ${px(vr.low, 0)} to ${px(vr.high, 0)}` : ''}, price ${px(mark, 0)}`}>
    <div className="rbar-track" />
    <div className="rbar-seg main" style={span(f.low, f.high)} />
    {vr && <div className="rbar-seg alt" style={span(vr.low, vr.high)} />}
    <div className="rbar-now" style={{ left: at(mark) }} />
  </div>;
}

const share = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`);

function Window({ f, mark, label, stress }: { f: SwingForecast | undefined; mark: number; label: string; stress?: StressRange }) {
  if (!f) return <div className="win"><b>{label}</b><p className="fine">Not enough history.</p></div>;
  const rel = (v: number | null) => (v == null || !mark ? '' : ` (${pct(v / mark - 1, 0)})`);
  const vr = f.vol_range, t = vr?.tested;
  return <div className="win">
    <div className="win-head"><b>{label}</b><span className="fine">to {day(f.target_date)}</span></div>
    {f.low != null && f.high != null
      ? <p className="range">{px(f.low, 0)} – {px(f.high, 0)}<small>{rel(f.low)} / {rel(f.high)}</small></p>
      : <p className="fine">Empirical range withheld: too little history.</p>}
    <RangeBar f={f} mark={mark} />
    {vr && <div className="rbar-legend"><span><i style={{ background: 'rgba(143,211,255,.6)' }} />error-based (default)</span><span><i style={{ background: 'rgba(228,177,90,.7)' }} />volatility-based {px(vr.low, 0)} – {px(vr.high, 0)}</span><span>white line = today</span></div>}
    <p className="fine">80% empirical range from past forecast errors{f.measured_coverage != null ? `; it held ${(f.measured_coverage * 100).toFixed(0)}% of the time over ${f.coverage_n} recent windows` : ''}.</p>
    {t && vr?.regime && t.regime_shipped_coverage != null && <p className="fine vol-note">
      Volatility now: <b>{vr.regime}</b> ({vr.vol_ratio?.toFixed(2)}× its norm). In {vr.regime} markets on {t.stocks} stocks never used to build KEEL, the default range held <b>{share(t.regime_shipped_coverage)}</b> and the volatility range <b>{share(t.regime_coverage)}</b> (target 80%).
      At this horizon the volatility range scored {Math.round(t.improvement * 100)}% better, winning on {t.stocks_better} of {t.stocks} stocks. {t.passed ? 'It passed its pre-set test.' : `It is not the default because it missed its pre-set 1-month test by a hair${t.decision_t != null && t.decision_coverage != null ? ` (t ${t.decision_t.toFixed(2)} vs −3.00 needed; coverage ${(t.decision_coverage * 100).toFixed(1)}% vs 83% max)` : ''}.`}
    </p>}
    {f.one_sigma_low != null && f.one_sigma_high != null && <p className="fine">Typical ±1σ move at recent volatility: {px(f.one_sigma_low, 0)} – {px(f.one_sigma_high, 0)}.</p>}
    <p className="fine">Central estimate: {px(f.price, 0)} ({f.selected.toLowerCase()}).</p>
    {stress && stress.low != null && stress.high != null && <p className="fine stress">
      Event stress case: {px(stress.low, 0)} – {px(stress.high, 0)} if {stress.events.map(e => e.title).join(" and ")} {stress.events.length > 1 ? "each move" : "moves"} the stock as {stress.events.length > 1 ? "they" : "it"} typically {stress.events.length > 1 ? "have" : "has"}. A what-if, not a forecast.
    </p>}
  </div>;
}

function Chance({ s, what }: { s: SeasonStats | undefined; what: string }) {
  if (!s || s.n < 3 || s.edge == null) return null;
  return <p className="fine">{what}: averaged {pct(s.mean, 1)} vs {pct(s.baseline, 1)} for an average window (n = {s.n}, p = {s.p?.toFixed(2)}). {s.distinguishable ? 'Unusually different.' : 'Not distinguishable from chance.'}</p>;
}

export function OutlookCard({ forecasts, seasonality, events, quarters, mark, name, stress }: {
  forecasts: SwingForecast[]; seasonality?: Seasonality | null; events?: { earnings: NextEarnings }; quarters?: TeslaQuarters | null; mark: number; name: string; stress?: Record<string, StressRange> | null;
}) {
  const one = forecasts.find(f => f.sessions === 21), two = forecasts.find(f => f.sessions === 42);
  const horizon = two?.target_date ?? one?.target_date ?? null;
  const inside = (d: string | null | undefined) => !!d && !!horizon && d <= horizon;
  const items: { date: string; label: string; note?: string }[] = [];
  const e = events?.earnings;
  if (e && inside(e.date)) items.push({ date: e.date, label: `${name} earnings`, note: `${e.estimated ? 'estimated' : 'scheduled'}${e.consensus_eps != null ? ` · consensus EPS ${e.consensus_eps}` : ''}` });
  for (const u of quarters?.upcoming ?? []) {
    if (u.deliveries_expected && inside(u.deliveries_expected) && u.ended) items.push({ date: u.deliveries_expected, label: `${u.quarter.replace('Q', ' Q')} deliveries report`, note: 'Tesla usually reports on the 2nd day after quarter end' });
  }
  items.sort((a, b) => a.date.localeCompare(b.date));
  return <section className="card outlook-card">
    <div className="card-head"><h2>1–2 month outlook</h2><span className="stance-pill aside"><small>ranges, not direction</small></span></div>
    <div className="wins">
      <Window f={one} mark={mark} label="1 month" stress={stress?.["21"]} />
      <Window f={two} mark={mark} label="2 months" stress={stress?.["42"]} />
    </div>
    {items.length > 0 && <>
      <h3>Scheduled events inside this window</h3>
      <ul className="events">{items.map(i => <li key={i.label}><b>{day(i.date)}</b><span>{i.label}</span>{i.note && <em className="fine">{i.note}</em>}</li>)}</ul>
    </>}
    {seasonality && <>
      <h3>What the same dates did in earlier years</h3>
      <Chance s={seasonality.forward['1m']} what="Next 21 sessions" />
      <Chance s={seasonality.forward['2m']} what="Next 42 sessions" />
    </>}
    <p className="fine">No directional edge has been confirmed for this desk, so the ranges are centred on today's price and describe how far it has typically moved, not where it will go. Earnings can move a stock outside the range by itself.</p>
  </section>;
}

export function SeasonalCard({ s, name }: { s: Seasonality; name: string }) {
  const qs = (['Q1', 'Q2', 'Q3', 'Q4'] as const).map(k => ({ k, v: s.quarters[k] }));
  const best = Math.min(...qs.map(x => x.v.p ?? 1));
  const maxAbs = Math.max(0.01, ...qs.flatMap(x => (x.v.years ?? []).map(y => Math.abs(y.return))));
  return <section className="card seasonal-card">
    <div className="card-head"><h2>Quarter seasonality · {name}</h2><span className="stance-pill aside"><small>context only</small></span></div>
    <p className="readout">{best < s.alpha ? 'One quarter differs from the average.' : 'No quarter is distinguishable from chance.'} <span className="fine">Best p-value {best.toFixed(2)}; with {s.slices_examined} slices checked, a pattern needs p &lt; {s.alpha.toFixed(4)}.</span></p>
    <table className="parts"><thead><tr><th>Quarter</th><th>Avg</th><th>vs avg qtr</th><th>Up years</th><th>p</th></tr></thead><tbody>
      {qs.map(({ k, v }) => <tr key={k} className={k === 'Q3' || k === 'Q4' ? 'hl' : ''}>
        <th>{k} <span className="fine">n={v.n}</span></th>
        <td>{pct(v.mean, 1)}</td><td className={tone(v.edge)}>{pct(v.edge, 1)}</td><td>{v.hit == null ? '—' : `${Math.round(v.hit * 100)}%`}</td><td>{v.p?.toFixed(2) ?? '—'}</td>
      </tr>)}
    </tbody></table>
    {(['Q3', 'Q4'] as const).map(k => <div key={k} className="yearbars">
      <span className="fine">{k} by year</span>
      <div className="bars">{(s.quarters[k].years ?? []).map(y => <span key={y.year} className="col" title={`${y.year}: ${pct(y.return, 1)}${y.bench != null ? ` (QQQ ${pct(y.bench, 1)})` : ''}`}>
        <i className={y.return >= 0 ? 'pos' : 'neg'} style={{ height: `${Math.max(2, Math.abs(y.return) / maxAbs * 20)}px` }} />
        <b>{String(y.year).slice(2)}</b>
      </span>)}</div>
    </div>)}
    <p className="fine">Average quarter over the whole history: {pct(s.average_quarter, 1)}. “vs avg qtr” removes the stock's overall drift. {s.note}</p>
  </section>;
}

function Cell({ v, f }: { v: number | null | undefined; f: (n: number) => string }) {
  return <td>{v == null ? '—' : f(v)}</td>;
}

export function QuartersCard({ q }: { q: TeslaQuarters }) {
  const rows = q.quarters.slice(-8);
  const last = rows[rows.length - 1], prev = rows[rows.length - 2];
  const line = (r: QuarterRow | undefined, p: QuarterRow | undefined) => {
    if (!r) return null;
    const bits: string[] = [];
    if (r.revenue_yoy != null) bits.push(`revenue ${pct(r.revenue_yoy, 1)} YoY`);
    if (r.deliveries_yoy != null) bits.push(`deliveries ${pct(r.deliveries_yoy, 1)} YoY`);
    if (r.gross_margin != null) bits.push(`gross margin ${(r.gross_margin * 100).toFixed(1)}%${p?.gross_margin != null ? ` (${pts(r.gross_margin - p.gross_margin)} vs prior quarter)` : ''}`);
    if (r.operating_margin != null) bits.push(`operating margin ${(r.operating_margin * 100).toFixed(1)}%${p?.operating_margin != null ? ` (${pts(r.operating_margin - p.operating_margin)})` : ''}`);
    return `${r.quarter.replace('Q', ' Q')}: ${bits.join(' · ')}.`;
  };
  return <section className="card quarters-card">
    <div className="card-head"><h2>Tesla quarterly trend</h2><span className="stance-pill aside"><small>from SEC filings</small></span></div>
    <p className="readout">{line(last, prev)}</p>
    <h3>Next two reports and the year-ago bar they face</h3>
    <ul className="upcoming">{q.upcoming.map(u => <li key={u.quarter}>
      <b>{u.quarter.replace('Q', ' Q')}</b>
      <span className="fine">
        {u.deliveries_expected ? `Deliveries ~${day(u.deliveries_expected)}` : 'Deliveries reported'} ·{' '}
        {u.earnings_date ? `earnings ${u.earnings_confirmed ? '' : '~'}${day(u.earnings_date)}${u.earnings_confirmed ? '' : ' (estimated)'}` : 'earnings date announced with the deliveries release'}
        {u.earnings_consensus_eps != null ? ` · consensus EPS ${u.earnings_consensus_eps}` : ''}
      </span>
      <span className="fine">Year-ago: {u.prior_year.deliveries != null ? `${num(u.prior_year.deliveries)} deliveries` : '—'}, {u.prior_year.revenue != null ? `${compactUsd(u.prior_year.revenue)} revenue` : '—'}, {u.prior_year.operating_margin != null ? `${(u.prior_year.operating_margin * 100).toFixed(1)}% operating margin` : '—'}</span>
    </li>)}</ul>
    <div className="scroll-x"><table className="parts qtable"><thead><tr><th />{rows.map(r => <th key={r.quarter} className={r.quarter.endsWith('Q3') || r.quarter.endsWith('Q4') ? 'hl' : ''}>{r.quarter.slice(2, 4)}&nbsp;{r.quarter.slice(4)}</th>)}</tr></thead><tbody>
      <tr><th>Deliveries</th>{rows.map(r => <Cell key={r.quarter} v={r.deliveries} f={n => `${(n / 1000).toFixed(0)}k`} />)}</tr>
      <tr><th>&nbsp;&nbsp;YoY</th>{rows.map(r => <td key={r.quarter} className={tone(r.deliveries_yoy)}>{r.deliveries_yoy == null ? '—' : `${arrow(r.deliveries_yoy)} ${pct(r.deliveries_yoy, 0)}`}</td>)}</tr>
      <tr><th>Production</th>{rows.map(r => <Cell key={r.quarter} v={r.production} f={n => `${(n / 1000).toFixed(0)}k`} />)}</tr>
      <tr><th>Storage GWh</th>{rows.map(r => <Cell key={r.quarter} v={r.storage_gwh} f={n => n.toFixed(1)} />)}</tr>
      <tr><th>Revenue</th>{rows.map(r => <Cell key={r.quarter} v={r.revenue} f={n => compactUsd(n)} />)}</tr>
      <tr><th>&nbsp;&nbsp;YoY</th>{rows.map(r => <td key={r.quarter} className={tone(r.revenue_yoy)}>{r.revenue_yoy == null ? '—' : `${arrow(r.revenue_yoy)} ${pct(r.revenue_yoy, 0)}`}</td>)}</tr>
      <tr><th>Gross margin</th>{rows.map(r => <Cell key={r.quarter} v={r.gross_margin} f={n => `${(n * 100).toFixed(1)}%`} />)}</tr>
      <tr><th>Op. margin</th>{rows.map(r => <Cell key={r.quarter} v={r.operating_margin} f={n => `${(n * 100).toFixed(1)}%`} />)}</tr>
      <tr><th>Net income</th>{rows.map(r => <Cell key={r.quarter} v={r.net_income} f={n => compactUsd(n)} />)}</tr>
    </tbody></table></div>
    <p className="fine">GAAP figures from Tesla's 10-Q/10-K filings (Q4 derived as full year minus Q1–Q3) and its delivery releases furnished to the SEC. Highlighted columns are Q3 and Q4. This is business context, not a forecast; the stock's reaction to results is not modeled, and the Street's non-GAAP EPS can differ from the GAAP figures here.</p>
  </section>;
}

import { useState } from 'react';
import { pct, px } from './format';
import type { JournalView, Reconciliation, SignalRow, SignalTape } from './types';

const FAMILIES = ['Trend', 'Momentum', 'Mean reversion', 'Volatility', 'Price action'];
const dir = (d: number) => (d > 0 ? 'up' : d < 0 ? 'down' : 'aside');

function edgeText(row: SignalRow) {
  const ev = row.evidence;
  if (!ev) return '—';
  const side = row.state === 'sell' ? ev.sell : ev.buy;
  if (side.edge == null) return '—';
  const ci = side.ci95 ? ` (${pct(side.ci95[0], 1)} to ${pct(side.ci95[1], 1)})` : '';
  return `${pct(side.edge, 2)}${ci}`;
}

function Row({ row }: { row: SignalRow }) {
  const ev = row.evidence;
  const side = ev ? (row.state === 'sell' ? ev.sell : ev.buy) : null;
  const verdict = side?.verdict ?? 'No evidence';
  const bad = verdict === 'Wrong way';
  return <li className="sig-row" title={`BUY: ${row.buy_rule}\nSELL: ${row.sell_rule}`}>
    <div className="sig-name">
      <span>{row.name}</span>
      <em className="fine">{row.buys_1y} buy · {row.sells_1y} sell in a year</em>
    </div>
    <div className={`sig-state ${dir(row.state === 'buy' ? 1 : row.state === 'sell' ? -1 : 0)}`}>
      {row.state === 'none' ? '—' : `${row.state.toUpperCase()}${row.fired_today ? ' · today' : row.age != null ? ` · ${row.age}d` : ''}`}
    </div>
    <div className="sig-ev">
      <span className="fine">{row.state === 'sell' ? 'sell' : 'buy'} edge {edgeText(row)}</span>
      <em className={`verdict ${bad ? 'down' : 'faint'}`}>{verdict}</em>
      {ev?.confirm && <span className="fine">unseen names: {ev.confirm.mean_r >= 0 ? '+' : ''}{ev.confirm.mean_r.toFixed(2)}R/trade vs {ev.confirm.null_median >= 0 ? '+' : ''}{ev.confirm.null_median.toFixed(2)}R random entries</span>}
    </div>
  </li>;
}

function Journal({ desk }: { desk: string }) {
  const [view, setView] = useState<JournalView | null>(null);
  const [err, setErr] = useState('');
  const load = () => {
    if (view) return;
    fetch(`/api/journal?desk=${desk}`).then(r => r.ok ? r.json() : Promise.reject(new Error('journal unavailable')))
      .then(setView).catch(e => setErr(String(e.message ?? e)));
  };
  return <details onToggle={e => (e.currentTarget as HTMLDetailsElement).open && load()}>
    <summary>Signal journal (forward record)</summary>
    {err && <p className="fine">{err}</p>}
    {view && <>
      <p className="fine">{view.sessions_logged} sessions journaled{view.first ? ` since ${view.first}` : ''}; {view.restatements} provider restatements detected. {view.note}</p>
      <table className="parts"><thead><tr><th>Logged</th><th>1d</th><th>5d</th><th>10d</th></tr></thead><tbody>
        {view.fires.slice(0, 12).map(f => <tr key={`${f.as_of}${f.signal_id}${f.side}`}>
          <th>{f.as_of} {f.side.toUpperCase()} {f.signal_id}</th>
          {['1', '5', '10'].map(h => <td key={h}>{f.forward[h] == null ? '…' : pct(f.forward[h], 1)}</td>)}
        </tr>)}
      </tbody></table>
      {view.fires.length === 0 && <p className="fine">Nothing journaled yet. Entries are written once per completed session while the server runs, and are never rewritten.</p>}
    </>}
  </details>;
}

export function SignalsPanel({ tape, recon, desk }: { tape: SignalTape; recon?: Reconciliation | null; desk: string }) {
  const [capital, setCapital] = useState(100000);
  const [risk, setRisk] = useState(0.5);
  const ev = tape.evidence;
  const p = tape.generic_plan;
  const riskPerShare = p.reference - p.stop;
  const shares = riskPerShare > 0 ? Math.max(0, Math.floor(Math.min(capital * risk / 100 / riskPerShare, capital * 0.25 / p.reference))) : 0;
  return <section className="card swing-card signals-card">
    <div className="card-head">
      <h2>Signal tape</h2>
      <span className="stance-pill aside">{tape.active_buys}▲ {tape.active_sells}▼</span>
    </div>
    <p className="fine">{tape.total} daily signals · completed close {tape.as_of} · rules {tape.rule_version}{tape.blocked ? ' · DATA BLOCKED' : ''}</p>

    {recon?.disagree && <div className="dissent">
      <b>Methods disagree</b>
      <ul>{recon.calls.map(c => <li key={c.source}><span>{c.source}</span><em className={dir(c.direction)}>{c.call}</em></li>)}</ul>
      <p className="fine">{recon.note}</p>
    </div>}

    {ev ? <div className={`evidence-banner ${ev.confirmed ? 'ok' : 'warn'}`}>
      <b>{ev.confirmed ? 'Trend family confirmed out of sample' : 'No confirmed predictive edge'}</b>
      {ev.confirmation && <p className="fine">
        A test fixed in advance on {ev.confirmation.tickers} unseen tickers: trend buys beat random entries by {ev.confirmation.trend.estimate >= 0 ? '+' : ''}{ev.confirmation.trend.estimate.toFixed(2)}R per trade
        (95% CI {ev.confirmation.trend.ci95[0].toFixed(2)} to {ev.confirmation.trend.ci95[1].toFixed(2)}, p {ev.confirmation.trend.p.toFixed(2)}).
        Sell triggers preceded {pct(ev.confirmation.sell.estimate, 2)} below-baseline 10-day returns (p {ev.confirmation.sell.p.toFixed(2)}).
        The agreement score was {ev.confirmation.agreement_monotone ? '' : 'not '}monotone across bands. Use these as context and trade management, not as forecasts.
      </p>}
      {ev.stale && <p className="fine down">Evidence was produced with another rule version. Re-run the research.</p>}
    </div> : <div className="evidence-banner warn"><b>No evidence file</b><p className="fine">Run python -m server.research. Until then these signals carry no track record.</p></div>}

    <p className="readout">
      Agreement {tape.agreement.score >= 0 ? '+' : '−'}{Math.abs(tape.agreement.score).toFixed(1)} of ±5 ({tape.agreement.label}).
      <span className="fine"> Descriptive only: the score's bands did not separate forward returns{ev ? ` (Strong buy ${pct(ev.agreement.bands['Strong buy'], 2)} vs Strong sell ${pct(ev.agreement.bands['Strong sell'], 2)} edge)` : ''}.</span>
    </p>

    {FAMILIES.map(f => {
      const rows = tape.rows.filter(r => r.family === f);
      return rows.length > 0 && <div key={f} className="sig-family">
        <h3>{f}</h3>
        <ul className="sig-list">{rows.map(r => <Row key={r.id} row={r} />)}</ul>
      </div>;
    })}

    <details>
      <summary>Recent triggers · {tape.recent_fires.length} in 10 sessions</summary>
      <table className="parts"><tbody>
        {tape.recent_fires.map(f => <tr key={`${f.date}${f.id}${f.side}`}>
          <th>{f.date} · {f.name}</th><td className={f.side === 'BUY' ? 'up' : 'down'}>{f.side} @ {px(f.close)}</td>
        </tr>)}
      </tbody></table>
    </details>

    <details>
      <summary>Generic plan and size for any buy trigger</summary>
      <dl className="swing-grid">
        <div><dt>Reference</dt><dd>{px(p.reference)}</dd></div>
        <div><dt>Stop (2 ATR)</dt><dd>{px(p.stop)} <span className="fine">(−{(p.risk_pct * 100).toFixed(1)}%)</span></dd></div>
        <div><dt>Target (4 ATR)</dt><dd>{px(p.target)}</dd></div>
        <div><dt>ATR 14</dt><dd>{px(p.atr14)}</dd></div>
      </dl>
      <label>Paper account ($) <input type="number" min="0" step="1000" value={capital} onChange={e => setCapital(Math.max(0, Number(e.target.value) || 0))} /></label>
      <label>Risk per trade (%) <input type="number" min="0.05" max="5" step="0.05" value={risk} onChange={e => setRisk(Math.min(5, Math.max(0.05, Number(e.target.value) || 0.5)))} /></label>
      <p className="fine">About {shares} shares at the reference price (25% allocation cap, no leverage). {p.rule} A gap through the stop can lose more than planned.</p>
    </details>

    <Journal desk={desk} />
    <p className="fine">{tape.note} Hover a row for the exact rule. Edge = 10-session return from the next open versus that stock's own earlier average, pooled over {ev?.universe ?? '—'} names 2017–2026 (exploratory, month-block bootstrap interval).</p>
  </section>;
}

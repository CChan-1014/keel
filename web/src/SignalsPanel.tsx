import { useMemo, useState } from 'react';
import { DIAL_LABEL, DIAL_ORDER } from './dial';
import { pct, px } from './format';
import type { DialName, JournalView, Reconciliation, SignalRow, SignalTape } from './types';

const FAMILIES = ['Trend', 'Momentum', 'Mean reversion', 'Volatility', 'Price action'];
const DIAL_HELP: Record<DialName, string> = {
  strict: 'Only the KEEL swing engine. Rare and picky.',
  balanced: 'Several signals from different families agree.',
  active: 'Any signal fires. Lots of alerts.',
};
const cls = (s: string) => (s === 'buy' ? 'up' : s === 'sell' ? 'down' : 'aside');
const signed = (v: number, d = 2) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(d)}`;
const when = (n: number) => (n === 0 ? 'today' : n === 1 ? 'yesterday' : `${n} sessions ago`);
const dayName = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });

type Side = NonNullable<SignalRow['evidence']>['buy'];

function Verdict({ side }: { side: Side }) {
  const v = side.verdict ?? 'No evidence';
  const tone = v === 'Validated' ? 'up' : v === 'Wrong way' ? 'down' : 'faint';
  const label = v === 'No edge' ? 'no edge found' : v === 'Unconfirmed' ? 'unproven' : v === 'Wrong way' ? 'tends to be wrong' : v.toLowerCase();
  return <em className={`verdict ${tone}`} title="Judged on 10-session returns net of market, size and growth exposure. Validated needs t ≥ 3, deflated Sharpe ≥ 0.95, a corrected p-value under 0.10, and both holdouts positive.">{label}{side.t != null ? ` (t ${side.t.toFixed(1)}, needs 3.0)` : ''}</em>;
}

function Picker({ tape, dial, setDial }: { tape: SignalTape; dial: DialName; setDial: (d: DialName) => void }) {
  const ev = tape.dial[dial].evidence;
  const perYear = ev ? Math.round(ev.buy.calls_per_year + ev.sell.calls_per_year) : null;
  return <div className="picker">
    <p className="k">How many signals do you want?</p>
    <div className="seg dial-seg" role="group" aria-label="Signal frequency">
      {DIAL_ORDER.map(k => <button key={k} type="button" aria-pressed={dial === k} onClick={() => setDial(k)}>{DIAL_LABEL[k]}</button>)}
    </div>
    <p className="fine">{DIAL_HELP[dial]}{perYear != null ? ` About ${perYear} a year per stock.` : ''}</p>
  </div>;
}

function VerdictCard({ tape, dial, rowById }: { tape: SignalTape; dial: DialName; rowById: Map<string, SignalRow> }) {
  const d = tape.dial[dial];
  const last = d.last_call;
  const title = d.state === 'buy' ? 'BUY signal' : d.state === 'sell' ? 'SELL signal' : 'No signal right now';
  return <div className={`verdict-card ${cls(d.state)}`}>
    <small>{DIAL_LABEL[dial]} setting · as of {dayName(tape.as_of)} close{tape.provisional ? ' (provisional)' : ''}</small>
    <h3>{title}</h3>
    {d.state !== 'neutral' && <ul className="why">
      {d.drivers.map(x => <li key={x.id}><b>{x.name}</b> <span className="fine">· {when(x.age)}</span></li>)}
    </ul>}
    {d.state === 'neutral' && <p className="fine">
      {tape.dial.counts.buys + tape.dial.counts.sells > 0
        ? `Individual signals did fire (${tape.dial.counts.buys} buy, ${tape.dial.counts.sells} sell in the last ${tape.dial.counts.fresh_sessions} sessions, listed below), but not enough to meet this setting's rule: ${d.rule.charAt(0).toLowerCase()}${d.rule.slice(1)}. Choose “Frequent” to treat each one as an alert.`
        : 'Nothing has fired in the last few sessions.'}
      {last ? ` Last ${DIAL_LABEL[dial].toLowerCase()} signal: ${last.side.toUpperCase()} ${when(last.sessions_ago)} (${dayName(last.date)}).` : ''}
    </p>}
    {d.state !== 'neutral' && <p className="fine">{d.since === 1 ? 'New today.' : `Active for ${d.since} sessions.`} SELL means exit or avoid a long position; it is not a short recommendation.</p>}
    <p className="trust"><b>How much to trust it:</b> not much yet. None of the {tape.total} signals has beaten chance in testing, so treat this as an alert to look at the chart, not a prediction.</p>
  </div>;
}

function SignalLog({ tape, rowById, capital, risk }: { tape: SignalTape; rowById: Map<string, SignalRow>; capital: number; risk: number }) {
  const [more, setMore] = useState(false);
  const days = more ? tape.log : tape.log.slice(0, 6);
  const atr = new Map(tape.recent_fires.map(f => [`${f.date}|${f.id}|${f.side}`, f.atr14]));
  const fresh = tape.dial.counts.fresh_sessions;
  const anySell = tape.log.some(d => d.sessions_ago < fresh && d.fires.some(f => f.side === 'SELL'));
  return <div className="slog">
    <h4>Signals · last 20 sessions</h4>
    {tape.log.length === 0 && <p className="fine">No signals fired in the last 20 sessions.</p>}
    {anySell && !tape.blocked && <p className="fine hold">If you hold a position: recent SELL signals mean consider exiting or tightening your stop.</p>}
    {days.map(day => <div key={day.date} className="slog-day">
      <div className="slog-head"><b>{dayName(day.date)}</b><span className="fine">{px(day.close)} <em className={day.change_pct >= 0 ? 'up' : 'down'}>{pct(day.change_pct, 1)}</em></span></div>
      {day.fires.map(f => {
        const buy = f.side === 'BUY';
        const a = atr.get(`${day.date}|${f.id}|${f.side}`);
        const row = rowById.get(f.id);
        const live = buy && day.sessions_ago < fresh && !tape.blocked && a != null;
        const stop = live ? day.close - 2 * a! : 0, target = live ? day.close + 4 * a! : 0;
        const shares = live ? Math.max(0, Math.floor(Math.min(capital * risk / 100 / (2 * a!), capital * 0.25 / day.close))) : 0;
        return <div key={f.id + f.side} className={`slog-row ${buy ? 'up' : 'down'}`} title={f.family}>
          <span className="tag">{f.side}</span>
          <span><b>{f.name}</b><br /><span className="fine">{f.plain}</span>
            {live && <><br /><span className="plan">If you act: buy at the next open · stop <b>{px(stop)}</b> ({pct(-2 * a! / day.close, 1)}) · target <b>{px(target)}</b> · about <b>{shares}</b> shares · hold at most {row?.hold ?? '—'} sessions</span></>}
          </span>
        </div>;
      })}
    </div>)}
    {tape.log.length > 6 && <button type="button" className="link" onClick={() => setMore(!more)}>{more ? 'Show fewer days' : `Show all ${tape.log.length} days`}</button>}
  </div>;
}

function AllSignals({ tape }: { tape: SignalTape }) {
  const [fam, setFam] = useState('All');
  const [state, setState] = useState<'all' | 'buy' | 'sell'>('all');
  const rows = tape.rows.filter(r => (fam === 'All' || r.family === fam) && (state === 'all' || r.state === state));
  return <div>
    <div className="chips filters">
      {['All', ...FAMILIES].map(f => <button key={f} type="button" className="chip" aria-pressed={fam === f} onClick={() => setFam(f)}>{f}</button>)}
      {(['all', 'buy', 'sell'] as const).map(s => <button key={s} type="button" className="chip" aria-pressed={state === s} onClick={() => setState(s)}>{s === 'all' ? 'Any state' : `${s} active`}</button>)}
    </div>
    <ul className="sig-list">
      {rows.map(r => {
        const side = r.evidence ? (r.state === 'sell' ? r.evidence.sell : r.evidence.buy) : null;
        return <li key={r.id} className="sig-row" title={`BUY: ${r.buy_rule}\nSELL: ${r.sell_rule}`}>
          <div className="sig-name"><span>{r.name}</span><em className="fine">{r.buys_1y} buy · {r.sells_1y} sell in a year</em></div>
          <div className={`sig-state ${cls(r.state)}`}>{r.state === 'none' ? '—' : `${r.state.toUpperCase()}${r.fired_today ? ' · today' : r.age != null ? ` · ${r.age}d` : ''}`}</div>
          <div className="sig-ev">
            {side && <><span className="fine">{r.state === 'sell' ? 'sell' : 'buy'} edge vs normal {side.alpha_edge == null ? '—' : pct(side.alpha_edge, 2)}{side.alpha_ci95 ? ` (${pct(side.alpha_ci95[0], 1)} to ${pct(side.alpha_ci95[1], 1)})` : ''}</span><Verdict side={side} /></>}
            {r.evidence?.confirm && <span className="fine">unseen stocks: {signed(r.evidence.confirm.mean_r)}R/trade vs {signed(r.evidence.confirm.null_median)}R for random entries</span>}
          </div>
        </li>;
      })}
      {rows.length === 0 && <li className="fine">No signals match.</li>}
    </ul>
  </div>;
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

export function SignalsPanel({ tape, recon, desk, dial, setDial }: {
  tape: SignalTape; recon?: Reconciliation | null; desk: string; dial: DialName; setDial: (d: DialName) => void;
}) {
  const [capital, setCapital] = useState(100000);
  const [risk, setRisk] = useState(0.5);
  const ev = tape.evidence;
  const rowById = useMemo(() => new Map(tape.rows.map(r => [r.id, r])), [tape.rows]);
  return <section className="card swing-card signals-card">
    <div className="card-head">
      <h2>Buy / sell signals</h2>
      <span className="stance-pill aside">{tape.dial.counts.buys}▲ {tape.dial.counts.sells}▼ <small>last {tape.dial.counts.fresh_sessions} days</small></span>
    </div>

    {tape.provisional && <p className="notice">Nasdaq hasn't posted the {dayName(tape.provisional.date)} daily bar yet, so today's signals use a provisional bar built from 5-minute data. {tape.provisional.volume_basis === 'assumed' ? ' Its volume could not be calibrated reliably, so volume-based signals (breakouts, gaps, climaxes, 52-week highs) are quiet today.' : ''} They update automatically when the official bar arrives.</p>}

    <Picker tape={tape} dial={dial} setDial={setDial} />

    {tape.blocked
      ? <div className="verdict-card aside"><h3>Signals paused</h3><p className="fine">Data problem: {tape.blocked_reason ?? 'a required feed is stale'}. Signals and plans return when the data is current.</p></div>
      : <VerdictCard tape={tape} dial={dial} rowById={rowById} />}

    <div className="sizer">
      <span className="k">Position size for buy plans</span>
      <label>Account ($) <input type="number" min="0" step="1000" value={capital} onChange={e => setCapital(Math.max(0, Number(e.target.value) || 0))} /></label>
      <label>Risk per trade (%) <input type="number" min="0.05" max="5" step="0.05" value={risk} onChange={e => setRisk(Math.min(5, Math.max(0.05, Number(e.target.value) || 0.5)))} /></label>
    </div>
    <SignalLog tape={tape} rowById={rowById} capital={capital} risk={risk} />
    <p className="fine">Buy plans use a stop 2 ATR below the signal close and a target 4 ATR above, fill at the next open, cap a position at 25% of the account and use no leverage. A gap through the stop can lose more than planned.</p>

    <details>
      <summary>How reliable are these signals?</summary>
      {ev
        ? <div className={`evidence-banner ${ev.confirmed ? 'ok' : 'warn'}`}>
            <b>{ev.confirmed ? 'Trend family confirmed out of sample' : 'No signal has confirmed predictive edge'}</b>
            <p className="fine">
              {ev.best?.validated ?? 0} of {ev.best?.sides ?? tape.rows.length * 2} signal sides pass. The best factor-adjusted t-statistic is {ev.best?.t?.toFixed(1) ?? '—'} against a bar of {ev.hurdles?.t.toFixed(1) ?? '3.0'}, and the best deflated Sharpe is {ev.best?.dsr?.toFixed(2) ?? '—'} against {ev.hurdles?.dsr ?? 0.95} ({ev.hurdles?.trial_looks ?? '—'} statistical looks counted).
              Use signals to set entries, stops and sizes consistently, not as forecasts.
            </p>
          </div>
        : <div className="evidence-banner warn"><b>No evidence file</b><p className="fine">Run python -m server.research. Until then these signals carry no track record.</p></div>}
      {recon?.disagree && <div className="dissent">
        <b>Other KEEL methods disagree right now</b>
        <ul>{recon.calls.map(c => <li key={c.source}><span>{c.source}</span><em className={c.direction > 0 ? 'up' : c.direction < 0 ? 'down' : 'aside'}>{c.call}</em></li>)}</ul>
        <p className="fine">{recon.note}</p>
      </div>}
      <p className="fine">The three frequency settings: {DIAL_ORDER.map(k => `${DIAL_LABEL[k]}: ${tape.dial[k].rule}`).join(' · ')}.</p>
    </details>

    <details>
      <summary>All {tape.total} signals · evidence and filters</summary>
      <AllSignals tape={tape} />
      <p className="fine">“Edge vs normal” is the 10-session return from the next open, net of market, size and growth exposure and of that stock's own earlier average, pooled over {ev?.universe ?? '—'} names 2017–2026 (exploratory). Hover a row for the exact rules.</p>
    </details>
    <Journal desk={desk} />
    <p className="fine">{tape.note}</p>
  </section>;
}

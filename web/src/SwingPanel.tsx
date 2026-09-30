import { useState } from 'react';
import { pct, px } from './format';
import type { Swing, SwingForecast, MarketStatus, Rider } from './types';

const rate = (v: number | null | undefined) => v == null ? '—' : `${(v*100).toFixed(1)}%`;


const atrs = (v: number) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(1)} ATR`;

function StatusBlock({ s }: { s: MarketStatus }) {
  const pos = Math.round(s.range_position * 100);
  const lvl = (name: string, l: MarketStatus['support']) => <div><dt>{name}</dt><dd>{l ? <>{px(l.price)} <span className="fine">({pct(l.pct, 1)}, {atrs(l.atr)})</span></> : <span className="fine">none in {s.pivot_lookback_sessions} sessions</span>}</dd></div>;
  const ma = (name: string, m: MarketStatus['vs_ema21'] | null) => <div><dt>{name}</dt><dd>{m ? <>{m.above ? 'Above' : 'Below'} <span className="fine">({px(m.price)}, {atrs(m.atr)})</span></> : '—'}</dd></div>;
  return <div className="status-block">
    <div className="card-head"><h3>Market status</h3><span className="stance-pill aside">{s.regime}</span></div>
    <dl className="swing-grid">
      {ma('EMA21', s.vs_ema21)}{ma('EMA50', s.vs_ema50)}{ma('200-day', s.vs_sma200)}
      {lvl('Nearest support', s.support)}{lvl('Nearest resistance', s.resistance)}
      <div><dt>{s.range_window}-day range</dt><dd>{pos}% <span className="fine">({px(s.range_low)}–{px(s.range_high)})</span></dd></div>
      <div><dt>Vs 52-week</dt><dd><span className="fine">{pct(s.year_high_pct, 1)} from high · {pct(s.year_low_pct, 1)} from low</span></dd></div>
    </dl>
    <p className="fine">Trend engine gates ({s.gates_passed}/3): {s.gates.map(g => `${g.ok ? '✓' : '✗'} ${g.name}`).join(' · ')}. Support and resistance are confirmed pivots (five bars later), so a level can be broken by today's price.</p>
    <p className="fine">{s.caveat}</p>
  </div>;
}

export function RiderPanel({ r }: { r: Rider }) {
  const t = r.stats;
  const cls = r.label === 'Long' || r.label === 'Buy setup' ? 'up' : 'aside';
  return <section className="card swing-card">
    <div className="card-head"><h2>Trend rider</h2><span className={`stance-pill ${cls}`}>{r.label}</span></div>
    <p className="fine">Long only, paper · completed close {r.as_of} · {r.config.lookback}-session breakout, {r.config.trail_atr} ATR trailing stop, no profit target</p>
    <p className="readout">{r.now}</p>
    <details>
      <summary>Replay evidence · {t.trades} trades, {t.from}–{t.to}</summary>
      <table className="parts"><tbody>
        <tr><th>Win rate / median trade</th><td>{rate(t.win_rate)} / {pct(t.median_return, 1)}</td></tr>
        <tr><th>Mean trade / profit factor</th><td>{pct(t.mean_return, 1)} / {t.profit_factor?.toFixed(2) ?? '—'}</td></tr>
        <tr><th>CAGR / max drawdown</th><td>{pct(t.cagr, 1)} / {pct(t.max_drawdown, 0)}</td></tr>
        <tr><th>Days exposed</th><td>{rate(t.exposure)}</td></tr>
        <tr><th>Buy &amp; hold, same span</th><td>{pct(t.buy_hold, 0)} total</td></tr>
      </tbody></table>
      <table className="parts"><thead><tr><th>Recent trade</th><th>Return</th><th>Bars</th></tr></thead><tbody>
        {r.recent_trades.map(x => <tr key={x.entry_date}><th>{x.entry_date} → {x.exit_date}</th><td>{pct(x.return, 1)}</td><td>{x.bars_held}</td></tr>)}
      </tbody></table>
      <p className="fine">{r.caveat} Replay assumes 100% allocation and {r.config.cost_bps} bp per side.</p>
    </details>
  </section>;
}

export function SwingPanel({ swing, forecasts }: { swing: Swing; forecasts: SwingForecast[] }) {
  const [capital, setCapital] = useState(100000);
  const p = swing.plan;
  const cost = swing.config.cost_bps / 10000;
  const units = p ? Math.max(0, Math.floor(Math.min(
    capital * swing.config.risk_fraction / (p.reference*(1+cost)-p.stop*(1-cost)),
    capital * swing.config.max_allocation / (p.reference*(1+cost))))) : null;
  return <section className="card swing-card">
    <div className="card-head"><h2>Swing plan</h2><span className={`stance-pill ${swing.label === 'Buy setup' ? 'up' : swing.label === 'Exit / avoid' ? 'down' : 'aside'}`}>{swing.label}</span></div>
    {swing.status && <StatusBlock s={swing.status} />}
    <p className="fine">{swing.mode} · completed close {swing.as_of}</p>
    <p className="readout">{swing.action_if_flat}</p>
    <p className="fine">If already long: {swing.action_if_long}.</p>
    <ul className="notes">{swing.reasons.map(r => <li key={r}>{r}</li>)}</ul>
    <dl className="swing-grid">
      <div><dt>ATR 14</dt><dd>{px(swing.metrics.atr14)}</dd></div>
      <div><dt>ADX 14</dt><dd>{swing.metrics.adx14?.toFixed(1) ?? '—'}</dd></div>
      <div><dt>Volume / prior 20d</dt><dd>{swing.metrics.relative_volume?.toFixed(2) ?? '—'}×</dd></div>
      <div><dt>QQQ filter</dt><dd>{swing.metrics.market_ok ? 'Above EMA50' : 'Off / missing'}</dd></div>
    </dl>
    {p && <div className="trade-plan">
      <p>Next-open range <b>{px(p.min_open)}–{px(p.max_open)}</b></p>
      <p>Initial stop <b>{px(p.stop)}</b> · Target <b>{px(p.target)}</b></p>
      <p>Net reward / risk <b>{p.rr.toFixed(2)}R</b> at the reference close</p>
      <label>Paper account ($) <input type="number" min="0" step="1000" value={capital} onChange={e => setCapital(Math.max(0, Number(e.target.value) || 0))}/></label>
      <p className="fine">Approx. {units} shares at the reference price, using {pct(swing.config.risk_fraction,1)} risk and a {pct(swing.config.max_allocation,0)} allocation cap. Recalculate at the next open; cancel gaps outside the range or reward/risk below {swing.config.min_rr}R. A gap through the stop can exceed planned risk.</p>
    </div>}
    <p className="fine">{swing.event_calendar}</p>
    {swing.paper_position && <p className="fine">Simulated open position from {swing.paper_position.entry_date}: stop {px(swing.paper_position.stop)}, target {px(swing.paper_position.target)}{swing.paper_pending_exit ? ` · ${swing.paper_pending_exit}` : ''}. This is not your account position.</p>}
    <details>
      <summary>Paper-trade evidence · {swing.evidence}</summary>
      <table className="parts"><thead><tr><th>Measure</th><th>Full replay</th><th>Recent year</th></tr></thead><tbody>
        <tr><th>Closed trades</th><td>{swing.stats.trades}</td><td>{swing.recent.trades}</td></tr>
        <tr><th>Win rate</th><td>{rate(swing.stats.win_rate)}</td><td>{rate(swing.recent.win_rate)}</td></tr>
        <tr><th>Mean net R</th><td>{swing.stats.expectancy_r?.toFixed(2) ?? '—'}</td><td>{swing.recent.expectancy_r?.toFixed(2) ?? '—'}</td></tr>
        <tr><th>Account return</th><td>{pct(swing.stats.net_return)}</td><td>{pct(swing.recent.net_return)}</td></tr>
        <tr><th>Max drawdown</th><td>{pct(swing.stats.max_drawdown)}</td><td>{pct(swing.recent.max_drawdown)}</td></tr>
        <tr><th>Days exposed</th><td>{rate(swing.stats.exposure)}</td><td>{rate(swing.recent.exposure)}</td></tr>
        <tr><th>Buy / hold*</th><td>{pct(swing.stats.buy_hold_return)}</td><td>{pct(swing.recent.buy_hold_return)}</td></tr>
      </tbody></table>
      <p className="fine">{swing.stats.from}–{swing.stats.to}. Friction: {swing.config.cost_bps} bp per side. Returns include open positions at the close; trade statistics include closed trades only. *Buy/hold uses 100% allocation; the swing model caps a position at 25% and earns no interest on cash. Dividends and taxes are excluded.</p>
      <p className="fine">These are retrospective, dependent observations. A small sample cannot establish a reliable win probability. Stops take priority when the daily bar touches both stop and target.</p>
    </details>
    {forecasts.length > 0 && <details open>
      <summary>Forecast accuracy check</summary>
      <table className="parts"><thead><tr><th>Horizon</th><th>Estimate</th><th>New error</th><th>Old trend error</th></tr></thead><tbody>
        {forecasts.map(f => <tr key={f.sessions} title={`${f.selected}; ${f.evaluation.Adaptive.n} non-overlapping forecast windows. No-change error: ${rate(f.evaluation['No change'].mape)}. 80% interval observed coverage: ${rate(f.measured_coverage)} (${f.coverage_n} windows).`}><th>{f.sessions}d</th><td>{px(f.price)}</td><td>{rate(f.evaluation.Adaptive.mape)}</td><td>{rate(f.evaluation['Original trend component'].mape)}</td></tr>)}
      </tbody></table>
      <p className="fine">Error = mean absolute percentage error on completed, non-overlapping windows in the latest year. Lower is better. “Old” is the original 63/252-session trend component, not the full blend. Hover a row for sample counts and the no-change baseline.</p>
      {forecasts.filter(f => f.sessions === 10).map(f => <p className="fine" key={f.sessions}>10-session model: {f.selected}. Empirical range {px(f.low)}–{px(f.high)}. Measured coverage {rate(f.measured_coverage)} across {f.coverage_n} windows; intended coverage 80%, not a guarantee. A no-change estimate supplies no directional buy/sell signal.</p>)}
    </details>}
  </section>;
}

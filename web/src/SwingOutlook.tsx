import { SWING_COLOR, SWING_WORD } from "./odds";
import type { SwingHorizon, SwingStance } from "./types";

const pct = (v: number, d = 0) => `${(v * 100).toFixed(d)}%`;
const signed = (v: number, d = 1) => `${v >= 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(d)}%`;
const vote = (v: number) => (v > 0 ? "▲" : v < 0 ? "▼" : "·");

function Meter({ h }: { h: SwingHorizon }) {
  return <div className="sw-meter" role="img" aria-label={`Score ${h.score}`}>
    {h.levels.map(l => <span key={l.score} className={l.score === h.score ? "on" : ""} style={{ background: SWING_COLOR[l.grade], opacity: l.score === h.score ? 1 : 0.28 }}
      title={`Score ${l.score > 0 ? "+" : ""}${l.score}: up ${pct(l.up)} of the time (normal ${pct(l.up - l.lift)}), ${signed(l.excess, 2)} vs normal, n = ${l.n.toLocaleString()}`}>{l.score > 0 ? `+${l.score}` : l.score}</span>)}
  </div>;
}

function Horizon({ name, h, tested }: { name: string; h: SwingHorizon; tested: SwingStance["tested"]["weekly"] }) {
  const c = SWING_COLOR[h.grade];
  return <div className="sw-h" style={{ borderColor: c }}>
    <div className="sw-head"><span className="k">{name}</span><span className="fine">{tested.passed ? `passed on ${tested.stocks} new stocks` : "did not pass its test"}</span></div>
    <p className="sw-word" style={{ color: c }}>{SWING_WORD[h.grade]}</p>
    <p className="fine">Up <b style={{ color: c }}>{pct(h.up)}</b> of the time at this reading vs {pct(h.base_up)} normally · {signed(h.excess, 2)} vs normal over {h.sessions} sessions</p>
    <Meter h={h} />
    <ul className="sw-votes">
      {h.votes.filter(v => v.in_blend).map(v => <li key={v.id} className={v.vote > 0 ? "up" : v.vote < 0 ? "down" : ""}>
        <b>{vote(v.vote)}</b><span>{v.label}</span><em className="fine">held in {v.years_positive}/{v.years} years</em>
      </li>)}
    </ul>
  </div>;
}

export function SwingOutlook({ s }: { s: SwingStance }) {
  const w = s.horizons.weekly, m = s.horizons.monthly;
  const rejected = (m ?? w)?.votes.filter(v => !v.in_blend) ?? [];
  return <section className="card swing-outlook">
    <div className="card-head"><h2>Swing outlook</h2><span className="fine">as of {s.as_of} close</span></div>
    <div className="sw-grid">
      {w && <Horizon name="Next week" h={w} tested={s.tested.weekly} />}
      {m && <Horizon name="Next month" h={m} tested={s.tested.monthly} />}
    </div>
    <p className="fine">Built only from factors that held up: short-term reversal (buy after a down stretch), the turn of the month, and the volatility regime. Colours compare the measured up-rate at this reading with a normal period, so red means genuinely worse than usual, not just "below 50%".</p>
    <details>
      <summary>Why trend and seasonality are not in it</summary>
      <ul className="sw-rejected">{rejected.map(v => <li key={v.id}><b>{v.label}</b> <span className="fine">(now {vote(v.vote)}) {v.note}</span></li>)}</ul>
      <p className="fine">Tested on 124 stocks, then 62 new ones, 2017–2026. A trend vote describes the chart well; it just has not predicted the next week or month for single stocks in this period.</p>
    </details>
  </section>;
}

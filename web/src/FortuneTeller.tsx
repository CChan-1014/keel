import { pct } from "./format";
import type { Oracle } from "./types";

const tone = (bias: string) => (bias === "bullish" ? "up" : bias === "bearish" ? "down" : "aside");
const mark = (v: number) => (v > 0 ? "＋" : v < 0 ? "－" : "·");

export function Orb({ bias, small }: { bias: string; small?: boolean }) {
  return <span className={`orb ${tone(bias)} ${small ? "small" : ""}`} aria-hidden="true"><i /></span>;
}

export function FortuneTeller({ o, symbol }: { o: Oracle; symbol: string }) {
  const ev = o.evidence;
  const rec = o.record;
  const t = tone(o.bias);
  return <section className={`card oracle-card ${t}`}>
    <div className="card-head">
      <h2><Orb bias={o.bias} /> Fortune teller</h2>
      <span className="fine">for fun and context</span>
    </div>

    {o.blocked
      ? <p className="fine">Paused while data is blocked.</p>
      : <>
          <div className={`oracle-say ${t}`}>
            <b>{o.bias === "neutral" ? "Neutral" : o.bias.toUpperCase()}</b>
            <span className="act">{o.action}</span>
          </div>
          <p className="fine">{symbol} reads <b>{o.label.toLowerCase()}</b> (score {o.score > 0 ? "+" : ""}{o.score} of ±4){o.provisional ? " · provisional bar" : ""}.</p>
          {o.caution && <p className="notice">{o.caution}</p>}
          <ul className="voters">
            {o.votes.map(v => <li key={v.id} className={v.vote > 0 ? "up" : v.vote < 0 ? "down" : ""}>
              <span className="vote">{mark(v.vote)}</span><span><b>{v.name}</b> <span className="fine">{v.why}</span></span>
            </li>)}
          </ul>
        </>}

    <details>
      <summary>How it has done</summary>
      {ev && <div className="track">
        <p className="fine"><b>Backtest, 40 stocks, 2017–2026.</b> Ten sessions after a reading, versus the stock's own average:</p>
        <table className="parts"><tbody>
          {(["bullish", "neutral", "bearish"] as const).map(k => <tr key={k}>
            <th>{k[0].toUpperCase() + k.slice(1)} <span className="fine">({Math.round(ev[k].share * 100)}% of days)</span></th>
            <td>{ev[k].raw_edge == null ? "—" : pct(ev[k].raw_edge, 2)}{ev[k].raw_ci95 ? <span className="fine"> ({pct(ev[k].raw_ci95[0], 1)} to {pct(ev[k].raw_ci95[1], 1)})</span> : null}</td>
          </tr>)}
        </tbody></table>
        <p className="fine">{ev.ordered ? "Readings were ordered as they should be." : "Bullish readings did not beat bearish ones."} A real edge would show bullish well above bearish with intervals clear of zero. Here they are not.</p>
      </div>}
      {rec && <div className="track">
        <p className="fine"><b>Live record.</b> {rec.readings_logged === 0
          ? "No readings journaled yet. One is saved per completed session and scored ten sessions later."
          : `${rec.readings_logged} readings journaled since ${rec.since}; ${rec.scored} scored so far${rec.scored ? `, ${rec.hits} correct (${Math.round((rec.hit_rate ?? 0) * 100)}%)` : ""}.`}
          {rec.base_rate_up != null ? ` For reference, ${Math.round(rec.base_rate_up * 100)}% of ten-session periods for this stock were up, so a bullish call is right that often by luck.` : ""}</p>
      </div>}
      <p className="fine">Four fixed rules vote: signals, trend, momentum and a contrarian stretch check. BUY at +2 or more, SELL at −2 or less, otherwise HOLD. {o.note} Not investment advice.</p>
    </details>
  </section>;
}

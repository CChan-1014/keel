import { pct, px } from "./format";
import type { GapOdds, GapRow, PriceMap, StretchEvidence } from "./types";

const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const pc = (v: number | null | undefined, d = 0) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);

function Odds({ a, b, own }: { a?: GapOdds; b?: GapOdds; own: GapRow["own"] }) {
  if (!a && !b) return null;
  const cell = (o?: GapOdds) => (o ? <><b>{pc(o.event)}</b> vs {pc(o.control)}</> : "—");
  return <p className="fine gap-odds" title={`${a ? `40 stocks: ${a.n.toLocaleString()} gaps. ` : ""}${b ? `36 unseen stocks: ${b.n.toLocaleString()} gaps. ` : ""}Control: chance price touches a random level the same ATR distance away.`}>
    Filled within 10 sessions: {cell(a)} for a random level <span className="faint">(40 stocks)</span> · {cell(b)} <span className="faint">(36 unseen)</span>
    {own.n != null && own.n >= 15 && own.p10 != null ? <> · {symbolOwn(own)}</> : null}
  </p>;
}
const symbolOwn = (own: GapRow["own"]) => `this stock ${pc(own.p10)} (${own.n} gaps)`;

function Gap({ g }: { g: GapRow }) {
  const up = g.direction === "up";
  return <li className={`gap-row ${up ? "up" : "down"}`}>
    <div className="gap-head">
      <b>{up ? "▲ Gap up" : "▼ Gap down"} {pc(g.size_pct, 1)}</b>
      <span className="fine">{day(g.date)} · {g.size_atr.toFixed(1)} ATR{g.true_gap ? " · true gap" : ""} · {g.age} sessions ago</span>
    </div>
    <p>Fill level <b>{px(g.level)}</b> <span className={g.distance_pct < 0 ? "down" : "up"}>({pct(g.distance_pct, 1)}{g.distance_atr != null ? `, ${Math.abs(g.distance_atr).toFixed(1)} ATR ${g.distance_pct < 0 ? "below" : "above"}` : ""})</span>
      {g.retrace > 0.05 && <span className="fine"> · price has retraced {Math.round(g.retrace * 100)}% of the way</span>}</p>
    <Odds a={g.evidence?.exploratory} b={g.evidence?.unseen} own={g.own} />
  </li>;
}

function Rung({ r }: { r: { atr: number; price: number; pct: number } }) {
  return <div className={`rung ${r.atr > 0 ? "up" : "down"}`}>
    <span>{r.atr > 0 ? "+" : "−"}{Math.abs(r.atr)} ATR</span><b>{px(r.price)}</b><span className="fine">{r.pct >= 0 ? "+" : "−"}{Math.abs(r.pct * 100).toFixed(1)}%</span>
  </div>;
}

function Stretch({ pm }: { pm: PriceMap }) {
  const m = pm.mean;
  const side = m.z != null && m.z < 0 ? "below" : "above";
  const ev = (k: "exploratory" | "unseen"): StretchEvidence[keyof StretchEvidence] => m.evidence[k]?.[side];
  const own = m.own[side];
  const z = m.z ?? 0;
  const clamp = Math.max(-3, Math.min(3, z));
  return <>
    <div className="zbar" role="img" aria-label={`Price is ${z.toFixed(1)} standard deviations from its 20-day average`}>
      <i style={{ left: `${((clamp + 3) / 6) * 100}%` }} /><span className="tick" style={{ left: "16.7%" }}>−2σ</span><span className="tick" style={{ left: "50%" }}>mean</span><span className="tick" style={{ left: "83.3%" }}>+2σ</span>
    </div>
    <p className="readout">{m.state ? `Price is ${m.state}` : "—"}{m.z != null ? ` (${z >= 0 ? "+" : "−"}${Math.abs(z).toFixed(1)}σ from its 20-day average ${px(m.mean)})` : ""}.</p>
    <dl className="swing-grid">
      <div><dt>20-day mean</dt><dd>{px(m.mean)}</dd></div>
      <div><dt>±2σ band</dt><dd>{px(m.lower)} – {px(m.upper)}</dd></div>
      <div><dt>From EMA21</dt><dd>{m.atr_from_ema21 == null ? "—" : `${m.atr_from_ema21 >= 0 ? "+" : "−"}${Math.abs(m.atr_from_ema21).toFixed(1)} ATR`}</dd></div>
    </dl>
    {(ev("exploratory") || own) && <p className="fine">
      After a first close 2σ {side} the mean, price touched the mean within 10 sessions
      {ev("exploratory") ? <> <b>{pc(ev("exploratory")!.event)}</b> of the time across 40 stocks (a random level that far away: {pc(ev("exploratory")!.control)})</> : null}
      {ev("unseen") ? <>, and {pc(ev("unseen")!.event)} across 36 other stocks (random: {pc(ev("unseen")!.control)})</> : null}
      {own ? <>; for this stock alone {pc(own.touched)} over {own.n} episodes</> : null}. A stretch is not a snap-back signal: it returns to the mean no more often than chance.
    </p>}
  </>;
}

export function PriceMapCard({ pm, symbol }: { pm: PriceMap; symbol: string }) {
  const a = pm.atr;
  const sig = pm.evidence?.signals_unseen;
  const fr = pm.evidence?.fill_rates;
  const big = fr?.["all|2+ ATR"], small = fr?.["all|0.5–1 ATR"];
  return <section className="card pricemap-card">
    <div className="card-head"><h2>Price map: gaps, mean reversion, ATR</h2><span className="fine">levels, with the odds</span></div>

    <h3>Open gaps</h3>
    {pm.gaps.new && <p className={`notice gap-new`}>{symbol} gapped {pm.gaps.new.direction} {pc(pm.gaps.new.size_pct, 1)} ({pm.gaps.new.size_atr.toFixed(1)} ATR) on the latest session{pm.gaps.new.filled_same_day ? " and filled it the same day." : " and it is still open."}</p>}
    {pm.gaps.open.length === 0
      ? <p className="fine">No unfilled gaps in the last year.</p>
      : <ul className="gap-list">{pm.gaps.open.slice(0, 4).map(g => <Gap key={g.date + g.direction} g={g} />)}</ul>}
    {pm.gaps.open_total > 4 && <p className="fine">{pm.gaps.open_total - 4} more open gap{pm.gaps.open_total - 4 === 1 ? "" : "s"} further from price.</p>}
    <p className="fine gaps-truth"><b>Do gaps get filled?</b> Mostly, yes{small ? `: small gaps (under 1 ATR) fill within 10 sessions ${pc(small.p10)} of the time` : ""}. But so does any price level that near; compared with random levels at the same distance, gaps are <b>not</b> filled more often{big ? `, and large gaps (2+ ATR) are filled less: only ${pc(big.p10)} within 10 sessions, median ${big.median_days ?? "—"} days, ${pc(big.never)} never` : ""}. Treat a gap edge as a level price tends to revisit, not a magnet.</p>

    <h3>Mean reversion</h3>
    <Stretch pm={pm} />

    <h3>ATR levels <span className="fine">ATR {px(a.atr)} · {pc(a.atr_pct, 1)} of price</span></h3>
    <div className="ladder">
      {a.ladder.filter(r => r.atr > 0).map(r => <Rung key={r.atr} r={r} />)}
      <div className="rung now"><span>Now</span><b>{px(a.close)}</b><span className="fine">last close</span></div>
      {a.ladder.filter(r => r.atr < 0).map(r => <Rung key={r.atr} r={r} />)}
    </div>
    <dl className="swing-grid">
      <div><dt>Ordinary next-day reach</dt><dd>{px(a.expected_low)} – {px(a.expected_high)}</dd></div>
      <div><dt>ATR band (EMA21 ± 2)</dt><dd>{px(a.band_lower)} – {px(a.band_upper)}</dd></div>
      <div><dt>Trailing stop, long</dt><dd>{px(a.chandelier_long)} <span className="fine">22-day high − 3 ATR</span></dd></div>
      <div><dt>Trailing stop, short</dt><dd>{px(a.chandelier_short)} <span className="fine">22-day low + 3 ATR</span></dd></div>
    </dl>
    <p className="fine">ATR is the average daily <i>range</i>, not a standard deviation: over the last {a.calibration.days} sessions the close stayed within 1 ATR of the previous close on {pc(a.calibration.close_within_1atr)} of days, and the whole day's range on {pc(a.calibration.range_within_1atr)}. Use the ladder for stops, targets and sizing: it measures how far a normal day reaches, and says nothing about direction.</p>

    {sig && <details>
      <summary>How the gap and stretch signals tested</summary>
      <table className="parts"><thead><tr><th>Signal (36 unseen stocks, 10 sessions)</th><th>Edge</th><th>Net of market</th></tr></thead><tbody>
        {Object.entries(sig).flatMap(([id, sides]) => Object.entries(sides).map(([side, r]) => <tr key={id + side}>
          <th>{id === "gap_fill" ? "Gap fade" : "Stretch from the mean"} · {side}</th>
          <td>{pct(r.raw.mean_edge, 2)}{r.raw.ci95 ? <span className="fine"> ({pct(r.raw.ci95[0], 1)} to {pct(r.raw.ci95[1], 1)})</span> : null}</td>
          <td>{pct(r.alpha.mean_edge, 2)}{r.alpha.t != null ? <span className="fine"> t {r.alpha.t.toFixed(1)}</span> : null}</td></tr>))}
      </tbody></table>
      <p className="fine">Neither reaches the t ≥ 3 bar, and as trades they did no better than random entries. They appear in the signal list like the others, with their evidence.</p>
    </details>}
    <p className="fine">Context for stops, targets and expectations, not advice.</p>
  </section>;
}

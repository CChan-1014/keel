import type { ScoreRow } from "./types";

const TIER_NOTE: Record<ScoreRow["tier"], string> = {
  proven: "Passed a test written down before it was run, on stocks never used to design it.",
  measured: "Accurate as a description (sizes, ranges, frequencies), checked out of sample. Not a direction call.",
  no_edge: "Tested for predictive power and found none. Context only.",
  untested: "Never tested here, or not calibrated.",
};

export function Scorecard({ rows, symbol }: { rows: ScoreRow[]; symbol: string }) {
  const tiers = (["proven", "measured", "no_edge", "untested"] as const).filter(t => rows.some(r => r.tier === t));
  return <section className="card scorecard">
    <div className="card-head"><h2>Which numbers to trust · {symbol}</h2><span className="fine">ranked by evidence, best first</span></div>
    <p className="fine">Every metric on this desk, ordered by how well it has held up when tested. Direction calls rank low because none has survived testing; size and timing measures rank high because they have.</p>
    {tiers.map(t => <div key={t} className={`tier tier-${t}`}>
      <div className="tier-head"><b>{rows.find(r => r.tier === t)!.tier_label}</b><span className="fine">{TIER_NOTE[t]}</span></div>
      <ol start={rows.find(r => r.tier === t)!.rank}>
        {rows.filter(r => r.tier === t).map(r => <li key={r.name}>
          <div className="sc-top"><b>{r.name}</b><span className="sc-where">{r.where}</span></div>
          <p className="fine sc-claim">Claim: {r.claim}</p>
          <p className="sc-acc">{r.accuracy}</p>
          <p className="fine sc-use">Use it for: {r.use}</p>
        </li>)}
      </ol>
    </div>)}
  </section>;
}

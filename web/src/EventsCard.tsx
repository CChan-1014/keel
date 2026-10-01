import { useState } from "react";
import { sendJson } from "./api";
import { pct } from "./format";
import type { EventHistory, EventsPayload, UpcomingEvent } from "./types";

const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
const when = (d: number) => (d === 0 ? "today" : d === 1 ? "tomorrow" : `in ${d} days`);
const KIND_ORDER = ["earnings", "deliveries", "btc_update", "financing", "other_8k"];

function Upcoming({ e }: { e: UpcomingEvent }) {
  const i = e.impact;
  return <li className={`ev-row ${e.days <= 3 ? "soon" : ""}`}>
    <div className="ev-date"><b>{day(e.date)}</b><span className="fine">{when(e.days)}</span></div>
    <div className="ev-main">
      <b>{e.title}</b>{e.estimated && <em className="fine"> · estimated date</em>}
      {i && <p className="fine">Past reactions: typically ±{(i.median_abs * 100).toFixed(1)}% in a day{i.ratio ? ` (${i.ratio.toFixed(1)}× a normal day)` : ""}, up {Math.round(i.up_share * 100)}% of the time, {i.n} events.</p>}
      {!i && e.note && <p className="fine">{e.note}</p>}
      {i && e.note && <p className="fine">{e.note}</p>}
    </div>
  </li>;
}

function Reaction({ h }: { h: EventHistory }) {
  return <tr><th>{h.title} <span className="fine">n={h.n}</span></th>
    <td>±{((h.median_abs ?? 0) * 100).toFixed(1)}%</td><td>±{((h.p75_abs ?? 0) * 100).toFixed(1)}%</td>
    <td>{Math.round((h.up_share ?? 0) * 100)}%</td><td>{h.ratio ? `${h.ratio.toFixed(1)}×` : "—"}</td></tr>;
}

export function EventsCard({ ev, symbol, deskId, onChanged }: { ev: EventsPayload; symbol: string; deskId: string; onChanged: () => void }) {
  const [date, setDate] = useState("");
  const [title, setTitle] = useState("");
  const [err, setErr] = useState("");
  const kinds = KIND_ORDER.filter(k => ev.history[k]?.enough);
  const earnings = ev.history.earnings;
  const widening = earnings?.widening ?? ev.history.deliveries?.widening;
  const add = async () => {
    setErr("");
    try { await sendJson("/api/custom-events", "POST", { date, title, desk: deskId }); setDate(""); setTitle(""); onChanged(); }
    catch (e) { setErr(e instanceof Error ? e.message : "Couldn't save."); }
  };
  return <section className="card events-card">
    <div className="card-head"><h2>Events and financial impact</h2><span className="fine">measured, not guessed</span></div>

    <h3>Coming up</h3>
    <ul className="ev-list">
      {ev.upcoming.slice(0, 7).map(e => <Upcoming key={e.id} e={e} />)}
      {ev.upcoming.length === 0 && <li className="fine">No scheduled events in the next four months.</li>}
    </ul>

    {kinds.length > 0 && <>
      <h3>How {symbol} has reacted</h3>
      <table className="parts react"><thead><tr><th>Event</th><th>Typical</th><th>Big (75th)</th><th>Up</th><th>vs normal day</th></tr></thead>
        <tbody>{kinds.map(k => <Reaction key={k} h={ev.history[k]} />)}</tbody></table>
      <p className="fine">Close-to-close move on the first session that could trade on the news. “Typical” is the median size, ignoring direction. A normal day is ±{((ev.typical_daily ?? 0) * 100).toFixed(1)}%. Direction is not predictable from this: the share of up moves sits near half.</p>
    </>}

    {earnings?.financials && earnings.financials.length > 0 && <details>
      <summary>Earnings: results versus price reaction</summary>
      <div className="scroll-x"><table className="parts qtable"><thead><tr><th>Reported</th><th>Quarter</th><th>Revenue YoY</th><th>Op. margin</th><th>EPS surprise</th><th>Next-day move</th></tr></thead>
        <tbody>{[...earnings.financials].reverse().map(r => <tr key={r.date}>
          <th>{day(r.date)}</th><td>{r.quarter ? r.quarter.replace("Q", " Q") : "—"}</td>
          <td>{r.revenue_yoy == null ? "—" : pct(r.revenue_yoy, 0)}</td><td>{r.operating_margin == null ? "—" : `${(r.operating_margin * 100).toFixed(1)}%`}</td>
          <td>{r.eps_surprise == null ? "—" : pct(r.eps_surprise, 0)}</td><td className={r.move >= 0 ? "up" : "down"}>{pct(r.move, 1)}</td></tr>)}</tbody></table></div>
      <p className="fine">Better numbers have not reliably meant a higher price: reactions depend on what was expected, which this table cannot see.</p>
    </details>}

    {widening && widening.measured != null && <p className="fine evwiden">
      <b>Do events widen the one-month range?</b> The model says they should (×{widening.predicted.toFixed(2)}). Over {symbol}'s own history, one-month windows containing the event were ×{widening.measured.toFixed(2)} as wide as windows without one. That is why the outlook shows the event-stress range as a what-if and keeps the normal range as the default.
    </p>}

    <details>
      <summary>Add your own event</summary>
      <div className="evform">
        <input type="date" value={date} onChange={e => setDate(e.target.value)} aria-label="Event date" />
        <input type="text" value={title} placeholder="e.g. Investor day" maxLength={80} onChange={e => setTitle(e.target.value)} aria-label="Event name" />
        <button type="button" className="chip" onClick={add} disabled={!date || !title.trim()}>Add</button>
      </div>
      {err && <p className="fine down">{err}</p>}
      <p className="fine">Shows up in this desk's calendar and raises an alert as it approaches.</p>
    </details>
  </section>;
}

import { useState } from "react";
import { DIAL_LABEL } from "./dial";
import { GRADE_LABEL, oddsColor } from "./odds";
import { Orb } from "./FortuneTeller";
import { cls, pct, px } from "./format";
import type { AlertItem, DeskCard, DialName, Odds, Overview } from "./types";

export const rel = (ts: number) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 90 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`;
};
const when = (d: number) => (d === 0 ? "today" : d === 1 ? "tomorrow" : `in ${d} days`);
const KIND_GLYPH: Record<string, string> = { signal: "◆", oracle: "◐", event: "▣", move: "↕", gap: "▯", filing: "▤", data: "!" };

export function Spark({ values, up }: { values: number[]; up: boolean }) {
  if (values.length < 2) return <svg className="spark" viewBox="0 0 120 36" />;
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 120},${34 - ((v - lo) / span) * 30}`).join(" ");
  return <svg className={`spark ${up ? "up" : "down"}`} viewBox="0 0 120 36" preserveAspectRatio="none" aria-hidden="true">
    <polyline points={`0,36 ${pts} 120,36`} className="area" />
    <polyline points={pts} className="line" />
  </svg>;
}

export function Call({ state, odds }: { state: string | null | undefined; odds?: Odds | null }) {
  const label = state === "buy" ? "BUY" : state === "sell" ? "SELL" : "NO CALL";
  const live = (state === "buy" || state === "sell") && odds;
  const c = live ? oddsColor(state as "buy" | "sell", odds!.grade) : undefined;
  return <span className={`call-chip ${state === "buy" ? "up" : state === "sell" ? "down" : "aside"}`} style={c ? { color: c, borderColor: c } : undefined}
    title={live ? `${GRADE_LABEL[odds!.grade]}: ${Math.round(odds!.p * 100)}% of past ${state} signals in ${odds!.band} volatility worked` : undefined}>
    {label}{live ? ` · ${Math.round(odds!.p * 100)}%` : ""}</span>;
}

function TickerCard({ d, dial, onOpen, onRemove, unread }: { d: DeskCard; dial: DialName; onOpen: () => void; onRemove?: () => void; unread: number }) {
  const state = d.dial?.[dial];
  const up = (d.spark?.at(-1) ?? 0) >= (d.spark?.[0] ?? 0);
  const o = d.oracle;
  const status = d.data?.blocked ? "blocked" : d.data?.provisional ? "provisional" : d.pending ? "pending" : "live";
  return <article className={`tcard ${state === "buy" ? "buy" : state === "sell" ? "sell" : ""}`}>
    <button type="button" className="tcard-hit" onClick={onOpen} aria-label={`Open ${d.symbol}`} />
    <div className="tcard-top">
      <div><b className="sym">{d.symbol}</b><span className="fine"> {d.name}</span></div>
      <span className="tcard-badges">
        {unread > 0 && <span className="badge" title={`${unread} unread alerts`}>{unread}</span>}
        <span className={`dot ${status}`} title={status === "live" ? "Data current" : status === "provisional" ? "Today's bar is provisional" : status === "blocked" ? d.data?.reason ?? "Data problem" : "Loading"} />
      </span>
    </div>
    <div className="tcard-px">
      <b>{d.price != null ? px(d.price) : "—"}</b>
      <em className={cls(d.change_pct)}>{d.change_pct != null ? pct(d.change_pct) : ""}</em>
    </div>
    <Spark values={d.spark ?? []} up={up} />
    <div className="tcard-row">
      <span className="k">{DIAL_LABEL[dial]} signal</span><Call state={state} odds={state === "buy" || state === "sell" ? d.odds?.[state] : null} />
    </div>
    {o && <div className="tcard-row oracle-row">
      <span className="k"><Orb bias={o.bias} small /> Fortune teller</span>
      <span className={`say ${o.bias === "bullish" ? "up" : o.bias === "bearish" ? "down" : "aside"}`}>{o.bias === "neutral" ? "Neutral" : o.bias[0].toUpperCase() + o.bias.slice(1)} · {o.action}</span>
    </div>}
    {o?.caution && <p className="tcard-caution">Event risk ahead</p>}
    {d.next_event && <p className="fine tcard-next">{d.next_event.title} {when(d.next_event.days)}{d.next_event.estimated ? " (est.)" : ""}</p>}
    {onRemove && <button type="button" className="tcard-x" onClick={onRemove} aria-label={`Remove ${d.symbol}`} title="Remove from dashboard">×</button>}
  </article>;
}

function AddTicker({ onAdd }: { onAdd: (symbol: string) => Promise<void> }) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async () => {
    if (!value.trim()) return;
    setBusy(true); setErr("");
    try { await onAdd(value.trim().toUpperCase()); setValue(""); }
    catch (e) { setErr(e instanceof Error ? e.message : "Couldn't add that."); }
    finally { setBusy(false); }
  };
  return <article className="tcard add">
    <p className="k">Add a ticker</p>
    <p className="fine">Any US stock or ETF. It gets signals, outlook ranges, events and a fortune-teller reading.</p>
    <div className="addrow">
      <input type="text" value={value} placeholder="e.g. NVDA" maxLength={10} onChange={e => setValue(e.target.value.toUpperCase())}
        onKeyDown={e => e.key === "Enter" && submit()} aria-label="Ticker symbol" disabled={busy} />
      <button type="button" className="chip" onClick={submit} disabled={busy || !value.trim()}>{busy ? "Checking…" : "Add"}</button>
    </div>
    {err && <p className="fine down">{err}</p>}
  </article>;
}

export function Home({ overview, alerts, dial, onOpen, onAdd, onRemove, onAlerts }: {
  overview: Overview; alerts: AlertItem[]; dial: DialName; onOpen: (id: string) => void;
  onAdd: (symbol: string) => Promise<void>; onRemove: (id: string) => void; onAlerts: () => void;
}) {
  const desks = overview.desks;
  const live = desks.filter(d => d.dial?.[dial] === "buy" || d.dial?.[dial] === "sell");
  const nextEvents = desks.filter(d => d.next_event).map(d => ({ d, e: d.next_event! })).sort((a, b) => a.e.days - b.e.days).slice(0, 6);
  const unread = overview.alerts.unread;
  return <div className="page home">
    <section className="pulse">
      <div className="pulse-tile"><p className="k">Watching</p><b>{desks.length}</b><span className="fine">tickers</span></div>
      <div className="pulse-tile"><p className="k">{DIAL_LABEL[dial]} signals now</p><b>{live.length}</b>
        <span className="fine">{live.length ? live.map(d => `${d.symbol} ${d.dial?.[dial]?.toUpperCase()}`).join(" · ") : "none active"}</span></div>
      <button type="button" className="pulse-tile btn" onClick={onAlerts}><p className="k">Alerts</p><b className={unread ? "up" : ""}>{unread}</b><span className="fine">{unread ? "unread: open" : "all caught up"}</span></button>
      <div className="pulse-tile"><p className="k">Next event</p><b className="sm">{nextEvents[0] ? when(nextEvents[0].e.days) : "—"}</b><span className="fine">{nextEvents[0] ? `${nextEvents[0].d.symbol}: ${nextEvents[0].e.title}` : "none scheduled"}</span></div>
    </section>

    <section className="tgrid">
      {desks.map(d => <TickerCard key={d.id} d={d} dial={dial} unread={overview.alerts.by_desk[d.id] ?? 0} onOpen={() => onOpen(d.id)} onRemove={d.builtin ? undefined : () => onRemove(d.id)} />)}
      <AddTicker onAdd={onAdd} />
    </section>

    <section className="home-cols">
      <div className="card feed">
        <div className="card-head"><h2>Alert feed</h2><button type="button" className="link" onClick={onAlerts}>Open alert center</button></div>
        {alerts.length === 0 && <p className="fine">Nothing yet. Alerts appear here when a signal changes, an event nears, a stock makes an unusual move, or a new SEC filing lands.</p>}
        <ul className="feed-list">
          {alerts.slice(0, 8).map(a => <li key={a.id} className={`${a.severity} ${a.read ? "read" : ""}`}>
            <span className="glyph">{KIND_GLYPH[a.kind] ?? "•"}</span>
            <div><b>{a.title}</b><p className="fine">{a.body}</p></div>
            <span className="fine ts">{rel(a.ts)}</span>
          </li>)}
        </ul>
      </div>
      <div className="card upnext">
        <div className="card-head"><h2>Coming up</h2></div>
        {nextEvents.length === 0 && <p className="fine">No scheduled events in the next four months.</p>}
        <ul className="feed-list">
          {nextEvents.map(({ d, e }) => <li key={d.id + e.date} className={e.days <= 3 ? "warning" : "info"}>
            <span className="glyph">▣</span>
            <div><b>{d.symbol}: {e.title}</b><p className="fine">{new Date(`${e.date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" })}{e.estimated ? " · estimated" : ""}</p></div>
            <span className="fine ts">{when(e.days)}</span>
          </li>)}
        </ul>
      </div>
    </section>
    <p className="fine foot">Signals, the fortune teller and outlook ranges are context, not predictions: none has a confirmed edge. This is not investment advice.</p>
  </div>;
}

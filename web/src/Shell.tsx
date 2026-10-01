import { useCallback, useEffect, useRef, useState } from "react";
import { DeskPage } from "./App";
import { AlertCenter } from "./AlertCenter";
import { getJson, sendJson } from "./api";
import { DIAL_ORDER, useStored } from "./dial";
import { Home } from "./Home";
import { CryptoPage } from "./CryptoPage";
import type { AlertItem, AlertSettings, DeskMeta, DialName, Market, Overview } from "./types";

const viewFromUrl = () => new URLSearchParams(window.location.search).get("desk") ?? "home";
const permission = (): NotificationPermission | "unsupported" => (typeof Notification === "undefined" ? "unsupported" : Notification.permission);

function countdown(iso: string, now: number) {
  const ms = new Date(iso).getTime() - now;
  if (!Number.isFinite(ms) || ms <= 0) return "";
  const m = Math.floor(ms / 60000), h = Math.floor(m / 60), d = Math.floor(h / 24);
  return d >= 1 ? `${d}d ${h % 24}h` : h >= 1 ? `${h}h ${m % 60}m` : `${m}m`;
}

function Nav({ view, desks, market, unread, now, onGo, onBell }: {
  view: string; desks: DeskMeta[]; market: Market | null; unread: number; now: number; onGo: (v: string) => void; onBell: () => void;
}) {
  return <nav className="nav" aria-label="KEEL">
    <button type="button" className="nav-brand" onClick={() => onGo("home")}><span className="mark">KEEL</span><span className="brand-sub">Command Center</span></button>
    <div className="nav-tabs" role="tablist">
      <button type="button" role="tab" aria-selected={view === "home"} onClick={() => onGo("home")}>Overview</button>
      <button type="button" role="tab" aria-selected={view === "crypto"} className="nav-crypto" onClick={() => onGo("crypto")}>Crypto</button>
      {desks.map(d => <button key={d.id} type="button" role="tab" aria-selected={view === d.id} onClick={() => onGo(d.id)}>{d.symbol}</button>)}
    </div>
    <div className="nav-right">
      {market && <span className={`mkt ${market.open ? "open" : ""}`} title={`NYSE ${market.open ? "closes" : "opens"} ${new Date(market.next_change).toLocaleString()}`}>
        <i />{market.label}{countdown(market.next_change, now) ? ` · ${market.next_label} in ${countdown(market.next_change, now)}` : ""}</span>}
      <span className="clock">{new Date(now).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
      <button type="button" className={`bell ${unread ? "on" : ""}`} onClick={onBell} aria-label={`Alerts, ${unread} unread`}>
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 3a6 6 0 0 0-6 6v3.2L4.4 15.5A1 1 0 0 0 5.3 17h13.4a1 1 0 0 0 .9-1.5L18 12.2V9a6 6 0 0 0-6-6zm-2 15a2 2 0 0 0 4 0z" fill="currentColor" /></svg>
        {unread > 0 && <b>{unread > 99 ? "99+" : unread}</b>}
      </button>
    </div>
  </nav>;
}

export function Shell() {
  const [view, setView] = useState(viewFromUrl);
  const [metas, setMetas] = useState<DeskMeta[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [unread, setUnread] = useState(0);
  const [drawer, setDrawer] = useState(false);
  const [toasts, setToasts] = useState<AlertItem[]>([]);
  const [now, setNow] = useState(Date.now());
  const [perm, setPerm] = useState(permission);
  const [dial, setDial] = useStored<DialName>("keel.dial", "balanced", DIAL_ORDER);
  const permRef = useRef(perm);
  permRef.current = perm;

  const go = useCallback((next: string) => {
    const url = new URL(window.location.href);
    if (next === "home") url.searchParams.delete("desk"); else url.searchParams.set("desk", next);
    window.history.pushState({}, "", url);
    setView(next);
    window.scrollTo({ top: 0 });
  }, []);
  useEffect(() => { const f = () => setView(viewFromUrl()); window.addEventListener("popstate", f); return () => window.removeEventListener("popstate", f); }, []);
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);

  const loadDesks = useCallback(() => getJson<{ desks: DeskMeta[] }>("/api/desks").then(d => setMetas(d.desks)).catch(() => undefined), []);
  const loadOverview = useCallback(() => getJson<Overview>("/api/overview").then(o => { setOverview(o); setUnread(o.alerts.unread); setOverviewError(""); })
    .catch(e => setOverviewError(e instanceof Error ? e.message : "The overview didn't load.")), []);
  const loadAlerts = useCallback(() => getJson<{ alerts: AlertItem[]; unread: number }>("/api/alerts?limit=60").then(d => { setAlerts(d.alerts); setUnread(d.unread); }).catch(() => undefined), []);

  useEffect(() => { loadDesks(); loadAlerts(); loadOverview(); }, [loadDesks, loadAlerts, loadOverview]);
  useEffect(() => { const t = setInterval(loadOverview, view === "home" ? 12000 : 30000); return () => clearInterval(t); }, [loadOverview, view]);

  // Live alerts: toast, bell, and a browser notification when the tab is in the background.
  useEffect(() => {
    const stream = new EventSource("/api/events");
    stream.addEventListener("alert", (event) => {
      const a = JSON.parse((event as MessageEvent).data) as AlertItem;
      setAlerts(prev => (prev.some(x => x.id === a.id) ? prev : [{ ...a, read: false }, ...prev].slice(0, 100)));
      setUnread(n => n + 1);
      setToasts(prev => [...prev, a].slice(-4));
      setTimeout(() => setToasts(prev => prev.filter(t => t.id !== a.id)), 9000);
      if (permRef.current === "granted" && document.hidden) new Notification(`KEEL · ${a.title}`, { body: a.body, tag: a.id });
      setTimeout(loadOverview, 1500);
    });
    return () => stream.close();
  }, [loadOverview]);

  useEffect(() => { document.title = unread > 0 && view === "home" ? `(${unread}) KEEL` : view === "home" ? "KEEL — Command Center" : document.title; }, [unread, view]);

  const markRead = async (ids?: string[]) => {
    setAlerts(prev => prev.map(a => (!ids || ids.includes(a.id) ? { ...a, read: true } : a)));
    try { const c = await sendJson<{ unread: number }>("/api/alerts/read", "POST", { ids: ids ?? null }); setUnread(c.unread); } catch { /* the next refresh corrects the count */ }
  };
  const saveSettings = async (patch: Partial<AlertSettings>) => {
    setOverview(o => (o ? { ...o, settings: { ...o.settings, ...patch } } : o));
    try { const s = await sendJson<AlertSettings>("/api/settings", "POST", patch); setOverview(o => (o ? { ...o, settings: s } : o)); } catch { loadOverview(); }
  };
  const enableBrowser = async () => {
    if (typeof Notification === "undefined") return;
    const result = await Notification.requestPermission();
    setPerm(result);
    if (result === "granted") new Notification("KEEL", { body: "Browser notifications are on." });
  };
  const addTicker = async (symbol: string) => { await sendJson("/api/desks", "POST", { symbol }); await loadDesks(); await loadOverview(); };
  const removeTicker = async (id: string) => {
    if (!window.confirm(`Remove ${id.toUpperCase()} from the dashboard?`)) return;
    await sendJson(`/api/desks/${id}`, "DELETE");
    if (view === id) go("home");
    await loadDesks(); await loadOverview();
  };

  const deskMeta = metas.find(d => d.id === view);
  const navDesks = metas.length ? metas : (overview?.desks ?? []);

  return <>
    <Nav view={view} desks={navDesks} market={overview?.market ?? null} unread={unread} now={now} onGo={go} onBell={() => setDrawer(true)} />
    {view === "home" && (overview
      ? <Home overview={overview} alerts={alerts} dial={dial} onOpen={go} onAdd={addTicker} onRemove={removeTicker} onAlerts={() => setDrawer(true)} />
      : <main className="boot"><h1>{overviewError ? "The desks didn't come up." : "Waking up the desks."}</h1>
          <p>{overviewError || "Each ticker is pulling its price history, filings and events. The first load takes a few seconds."}</p>
          {overviewError && <button type="button" onClick={loadOverview}>Try again</button>}</main>)}
    {view === "crypto" && <CryptoPage />}
    {view !== "home" && view !== "crypto" && (deskMeta
      ? <DeskPage key={deskMeta.id} deskMeta={deskMeta} dial={dial} setDial={setDial} />
      : metas.length > 0
        ? <main className="boot"><h1>No desk called “{view}”.</h1><button type="button" onClick={() => go("home")}>Back to the overview</button></main>
        : <main className="boot"><h1>Loading.</h1></main>)}

    {drawer && <AlertCenter alerts={alerts} desks={navDesks} settings={overview?.settings ?? null} onClose={() => setDrawer(false)} onRead={markRead}
      onOpen={go} onSettings={saveSettings} notifPermission={perm} onEnableBrowser={enableBrowser} />}

    <div className="toasts" aria-live="polite">
      {toasts.map(t => <div key={t.id} className={`toast ${t.severity}`} role="status">
        <button type="button" className="toast-body" onClick={() => { markRead([t.id]); if (metas.some(d => d.id === t.desk)) go(t.desk); setToasts(p => p.filter(x => x.id !== t.id)); }}>
          <b>{t.title}</b><span>{t.body}</span>
        </button>
        <button type="button" className="toast-x" onClick={() => setToasts(p => p.filter(x => x.id !== t.id))} aria-label="Dismiss">×</button>
      </div>)}
    </div>
  </>;
}

import { DIAL_LABEL, DIAL_ORDER } from "./dial";
import { rel } from "./Home";
import type { AlertItem, AlertSettings, DeskMeta } from "./types";

const KIND_GLYPH: Record<string, string> = { signal: "◆", oracle: "◐", event: "▣", move: "↕", gap: "▯", filing: "▤", data: "!" };

export function AlertCenter({ alerts, desks, settings, onClose, onRead, onOpen, onSettings, notifPermission, onEnableBrowser }: {
  alerts: AlertItem[]; desks: DeskMeta[]; settings: AlertSettings | null; onClose: () => void; onRead: (ids?: string[]) => void;
  onOpen: (deskId: string) => void; onSettings: (patch: Partial<AlertSettings>) => void; notifPermission: NotificationPermission | "unsupported"; onEnableBrowser: () => void;
}) {
  const known = new Set(desks.map(d => d.id));
  const symbol = (id: string) => (id === "market" ? "Market" : desks.find(d => d.id === id)?.symbol ?? id.toUpperCase());
  return <div className="drawer-wrap" role="dialog" aria-label="Alert center">
    <button type="button" className="scrim" onClick={onClose} aria-label="Close alert center" />
    <aside className="drawer">
      <div className="card-head"><h2>Alert center</h2><button type="button" className="link" onClick={onClose}>Close</button></div>

      {settings && <section className="prefs">
        <label className="switch"><input type="checkbox" checked={settings.alerts_enabled} onChange={e => onSettings({ alerts_enabled: e.target.checked })} /><span>Alerts on</span></label>
        <div className="pref">
          <p className="k">Signal alerts at</p>
          <div className="seg dial-seg" role="group" aria-label="Alert frequency">
            {DIAL_ORDER.map(k => <button key={k} type="button" aria-pressed={settings.alert_dial === k} onClick={() => onSettings({ alert_dial: k })}>{DIAL_LABEL[k]}</button>)}
          </div>
        </div>
        <label className="switch"><input type="checkbox" checked={settings.os_notify} onChange={e => onSettings({ os_notify: e.target.checked })} /><span>Mac notifications <em className="fine">(while KEEL is running)</em></span></label>
        <div className="pref">
          <span className="fine">Browser notifications: {notifPermission === "unsupported" ? "not supported here" : notifPermission === "granted" ? "on" : notifPermission === "denied" ? "blocked in your browser settings" : "off"}</span>
          {notifPermission === "default" && <button type="button" className="chip" onClick={onEnableBrowser}>Enable</button>}
        </div>
      </section>}

      <div className="drawer-head">
        <p className="k">Recent</p>
        <button type="button" className="link" onClick={() => onRead()} disabled={!alerts.some(a => !a.read)}>Mark all read</button>
      </div>
      {alerts.length === 0 && <p className="fine">No alerts yet.</p>}
      <ul className="feed-list drawer-list">
        {alerts.map(a => <li key={a.id} className={`${a.severity} ${a.read ? "read" : ""}`}>
          <span className="glyph">{KIND_GLYPH[a.kind] ?? "•"}</span>
          <div>
            <b>{a.title}</b>
            <p className="fine">{a.body}</p>
            <p className="fine meta">{symbol(a.desk)} · {a.kind} · {rel(a.ts)}
              {known.has(a.desk) && <> · <button type="button" className="link" onClick={() => { onRead([a.id]); onOpen(a.desk); onClose(); }}>open</button></>}
              {!a.read && <> · <button type="button" className="link" onClick={() => onRead([a.id])}>mark read</button></>}
            </p>
          </div>
        </li>)}
      </ul>
    </aside>
  </div>;
}

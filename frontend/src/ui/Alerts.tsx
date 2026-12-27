import { useEffect, useRef, useState } from "react";
import { type Actions, saved, useStore } from "../store";

const EVERY = 60_000;

/** Answers that arrived since you last looked, first of all the ones an alarm started. */
export function Alerts({ actions }: { actions: Actions }) {
  const { past, account } = useStore();
  const [seen, setSeen] = useState(Number(saved.get("seen")) || 0);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const on = !actions.backend.recorded && (!account?.accounts || account.signed_in);
  useEffect(() => {
    if (!on) return;
    const look = () => { if (document.visibilityState === "visible") void actions.refreshSets(); };
    const timer = setInterval(look, EVERY);
    return () => clearInterval(timer);
  }, [actions, on]);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false); };
    addEventListener("pointerdown", away); addEventListener("keydown", away);
    return () => { removeEventListener("pointerdown", away); removeEventListener("keydown", away); };
  }, [open]);
  if (!on) return null;
  const list = past.filter((m) => m.place && m.state !== "done").sort((a, b) => Number(b.alarm ?? false) - Number(a.alarm ?? false) || b.at - a.at).slice(0, 8);
  const fresh = list.filter((m) => m.at > seen).length;
  const toggle = () => { if (!open) { const now = Date.now() / 1000; saved.set("seen", String(now)); } else setSeen(Date.now() / 1000); setOpen(!open); };
  return (
    <div className="alerts" ref={box}>
      <button id="alerts" className="small" aria-expanded={open} aria-label={`Alerts, ${fresh} new`} onClick={toggle}>
        <svg viewBox="0 0 24 24" aria-hidden><path d="M6 16V10a6 6 0 1 1 12 0v6l2 2H4zM10 21h4" /></svg>{fresh > 0 && <i>{fresh}</i>}
      </button>
      {open && (
        <div className="drop" role="region" aria-label="Alerts">
          <h2>Open incidents</h2>
          {list.length === 0 && <p className="quiet">Nothing open. New answers show up here.</p>}
          <ul>{list.map((m) => (
            <li key={m.incident}><button onClick={() => { setOpen(false); setSeen(Date.now() / 1000); void actions.reopen(m.incident); }}>
              <strong>{m.headline}</strong><span>{m.alarm ? "Started by an alarm. " : ""}{m.place}, {new Date(m.at * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}{m.at > seen && " (new)"}</span>
            </button></li>
          ))}</ul>
          <button className="link" onClick={() => { setOpen(false); actions.page("history"); }}>See every incident</button>
        </div>
      )}
    </div>
  );
}

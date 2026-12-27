import { type ReactNode, useEffect, useRef, useState } from "react";
import { type Actions, saved, useStore } from "../store";
import type { WidgetPlace } from "../types";

export interface Widget { id: string; name: string; size: 1 | 2 | 3; view: ReactNode }
const SIZES = [[1, "Narrow"], [2, "Medium"], [3, "Full width"]] as const;

/** Keeps what a person chose, adds widgets that are new since then, and drops ones that no longer exist. */
export function arrangeWidgets(all: Pick<Widget, "id" | "size">[], kept: WidgetPlace[] | null): WidgetPlace[] {
  const known = new Set(all.map((w) => w.id)), seen = new Set<string>();
  const chosen = (kept ?? []).filter((k) => known.has(k.id) && !seen.has(k.id) && seen.add(k.id));
  return [...chosen, ...all.filter((w) => !seen.has(w.id)).map((w) => ({ id: w.id, size: w.size, hidden: false }))];
}

export function Widgets({ all, actions, arranging, onDone }: { all: Widget[]; actions: Actions; arranging: boolean; onDone: () => void }) {
  const signedIn = useStore((s) => s.account?.signed_in ?? false);
  const [kept, setKept] = useState<WidgetPlace[] | null>(() => { try { return JSON.parse(saved.get("layout") ?? "null") as WidgetPlace[] | null; } catch { return null; } });
  const [held, setHeld] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const touched = useRef(false);
  useEffect(() => {
    if (!signedIn) return;
    let mine = true;
    actions.backend.layout().then((l) => { if (mine && l && !touched.current) setKept(l); }, () => undefined);
    return () => { mine = false; };
  }, [actions, signedIn]);
  const places = arrangeWidgets(all, kept), shown = places.filter((p) => !p.hidden);
  const change = (next: WidgetPlace[] | null, words = "") => {
    touched.current = true;
    setKept(next); setSaid(words);
    saved.set("layout", JSON.stringify(next));
    if (signedIn) actions.backend.saveLayout(next ?? []).catch((e: Error) => setSaid(e.message));
  };
  const name = (id: string) => all.find((w) => w.id === id)?.name ?? id;
  const put = (id: string, before: string) => {
    if (id === before) return places;
    const moving = places.find((p) => p.id === id)!, from = places.indexOf(moving), to = places.findIndex((p) => p.id === before);
    const rest = places.filter((p) => p.id !== id);
    rest.splice(to, 0, moving);
    return from === to ? places : rest;
  };
  const step = (id: string, by: -1 | 1) => {
    const next = shown[shown.findIndex((p) => p.id === id) + by];
    if (next) change(put(id, next.id), `${name(id)} is now number ${shown.indexOf(next) + 1} of ${shown.length}.`);
  };
  const set = (id: string, more: Partial<WidgetPlace>, words: string) => change(places.map((p) => (p.id === id ? { ...p, ...more } : p)), words);
  return (
    <>
      {arranging && (
        <div className="fresh arrange">
          <span><strong>Arrange this page</strong> Drag a box by its top bar, or use the buttons. {signedIn ? "It is kept for your account." : "It is kept in this browser."}</span>
          <button id="reset-layout" className="small" onClick={() => change(null, "The page is back to how it was at first.")}>Start over</button>
          <button id="done" className="main small" onClick={onDone}>Done</button>
          {places.some((p) => p.hidden) && <div className="row">Hidden: {places.filter((p) => p.hidden).map((p) => <button key={p.id} className="small" onClick={() => set(p.id, { hidden: false }, `${name(p.id)} is shown again.`)}>Show {name(p.id)}</button>)}</div>}
        </div>
      )}
      <p className="hidden" role="status">{said}</p>
      <div className={`widgets${arranging ? " arranging" : ""}`}>
        {shown.map((p, i) => {
          const w = all.find((x) => x.id === p.id)!;
          return (
            <div
              key={p.id} data-widget={p.id} className={`widget s${p.size}${held === p.id ? " held" : ""}${held && held !== p.id && over === p.id ? " target" : ""}`}
              onDragOver={(e) => { if (held) { e.preventDefault(); if (over !== p.id) setOver(p.id); } }}
              onDrop={(e) => { e.preventDefault(); if (held) change(put(held, p.id), `${name(held)} was moved.`); }}
            >
              {arranging && (
                <div className="grip" draggable onDragStart={(e) => { setHeld(p.id); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", p.id); }} onDragEnd={() => { setHeld(null); setOver(null); }}>
                  <strong>{w.name}</strong>
                  <button className="small" aria-label={`Move ${w.name} earlier`} disabled={i === 0} onClick={() => step(p.id, -1)}>←</button>
                  <button className="small" aria-label={`Move ${w.name} later`} disabled={i === shown.length - 1} onClick={() => step(p.id, 1)}>→</button>
                  <select aria-label={`Width of ${w.name}`} value={p.size} onChange={(e) => set(p.id, { size: Number(e.target.value) as 1 | 2 | 3 }, `${w.name} changed its width.`)}>{SIZES.map(([v, words]) => <option key={v} value={v}>{words}</option>)}</select>
                  <button className="small" aria-label={`Hide ${w.name}`} disabled={shown.length === 1} onClick={() => set(p.id, { hidden: true }, `${w.name} is hidden.`)}>Hide</button>
                </div>
              )}
              <div className="inside" inert={arranging}>{w.view}</div>
            </div>
          );
        })}
      </div>
    </>
  );
}

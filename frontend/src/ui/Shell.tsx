import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import { type Actions, recents, saved, type Stage, useStore, type ViewAs } from "../store";
import type { Memory } from "../types";
import { About } from "./About";
import { Alerts } from "./Alerts";
import { FeedbackButton } from "./Feedback";

const ICONS = {
  trends: "M3 3v18h18M7 15l4-5 4 3 5-7", chat: "M4 4h16v12H9l-5 4z",
  overview: "M3 3h8v8H3zM13 3h8v5h-8zM13 10h8v11h-8zM3 13h8v8H3z", map: "M12 2 2 7l10 5 10-5zM2 12l10 5 10-5M2 17l10 5 10-5",
  history: "M12 7v5l3 2M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5", bring: "M12 16V4M7 9l5-5 5 5M4 16v4h16v-4",
  site: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18", account: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 21c0-5 16-5 16 0",
};
type Page = keyof typeof ICONS;
const PLACE: Record<Stage, Page> = {
  overview: "overview", choose: "map", ready: "map", watching: "map", answer: "map", fixed: "map", history: "history", bring: "bring", site: "site", account: "account", legal: "overview", trends: "trends", chat: "chat",
};

export function Sidebar({ actions, open, onClose }: { actions: Actions; open: boolean; onClose: () => void }) {
  const { stage, account } = useStore();
  const [narrow, setNarrow] = useState(saved.get("sidebar") === "narrow");
  const pages: [Page, string, () => void][] = [
    ["overview", "Overview", actions.home], ["map", "Map", actions.map], ["trends", "Trends", () => actions.page("trends")], ["history", "Incidents", () => actions.page("history")], ["chat", "Assistant", () => actions.page("chat")], ["bring", "Add data", actions.bring],
  ];
  if (!actions.backend.recorded) pages.push(["site", "Check a website", () => actions.page("site")]);
  if (account?.accounts) pages.push(["account", account.signed_in ? account.name ?? "Account" : "Sign in", () => actions.page("account")]);
  return (
    <div className={`sidebar${narrow ? " narrow" : ""}${open ? " open" : ""}`} onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
      <button id="home" className="name" onClick={() => { actions.home(); onClose(); }}>Whydown</button>
      <nav aria-label="Main">
        {pages.map(([page, name, go]) => (
          <button key={page} id={page === "overview" ? "overview" : `nav-${page}`} aria-current={PLACE[stage] === page ? "page" : undefined} title={narrow ? name : undefined} onClick={() => { go(); onClose(); }}>
            <svg viewBox="0 0 24 24" aria-hidden><path d={ICONS[page]} /></svg><span>{name}</span>
          </button>
        ))}
      </nav>
      {!actions.backend.recorded && <FeedbackButton actions={actions} />}
      <About recorded={actions.backend.recorded} />
      {!actions.backend.recorded && <button id="legal" className="link" onClick={() => { actions.page("legal"); onClose(); }}>Privacy and terms</button>}
      <button className="fold" aria-expanded={!narrow} onClick={() => { saved.set("sidebar", narrow ? "wide" : "narrow"); setNarrow(!narrow); }}>{narrow ? "»" : "« Make smaller"}<span className="hidden">{narrow ? "Make the menu wider" : ""}</span></button>
    </div>
  );
}

export function Topbar({ actions, onMenu }: { actions: Actions; onMenu: () => void }) {
  const { company, viewAs, options, sets, account } = useStore();
  const [searching, setSearching] = useState(false);
  useEffect(() => {
    const keys = (e: globalThis.KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setSearching(true); } };
    addEventListener("keydown", keys);
    return () => removeEventListener("keydown", keys);
  }, []);
  const known = (account?.accounts ? sets : recents()).filter((r) => r.id !== company?.id && r.id !== "live").slice(0, 20);
  return (
    <header>
      <button id="menu" className="small" onClick={onMenu}>Menu</button>
      <label className="switcher"><span className="hidden">Looking at</span>
        <select id="company" value={company?.id ?? ""} onChange={(e) => { const v = e.target.value; if (v === "+") actions.bring(); else if (v) void actions.open(v); else { actions.practice(); actions.home(); } }}>
          {company && <option value={company.id}>{company.name}{company.live && " (live)"}</option>}
          {options?.live && !company?.live && <option value="live">{options.live} (live)</option>}
          {!actions.backend.recorded && known.map((r) => <option key={r.id} value={r.id}>{r.name} (earlier data)</option>)}
          <option value="">{company ? "Practice shop" : "No company open"}</option>
          <option value="+">Add data</option>
        </select>
      </label>
      <button id="find-all" className="find" onClick={() => setSearching(true)}>Search<kbd>Ctrl K</kbd></button>
      <label className="switch"><span>View</span>
        <select id="view-as" aria-label="View" value={viewAs} onChange={(e) => actions.viewAs(e.target.value as ViewAs)}>
          <option value="simple">Simple</option><option value="business">Business</option><option value="engineer">Engineer</option>
        </select>
      </label>
      <Alerts actions={actions} />
      {searching && <Search actions={actions} onClose={() => setSearching(false)} />}
    </header>
  );
}

interface Item { key: string; name: string; what: string; go: () => void }

/** One box that finds pages, parts, practice problems and past answers. */
function Search({ actions, onClose }: { actions: Actions; onClose: () => void }) {
  const { shop, company, options } = useStore();
  const box = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState("");
  const [at, setAt] = useState(0);
  const [past, setPast] = useState<Memory[]>([]);
  useEffect(() => { box.current?.showModal(); actions.backend.history().then((h) => setPast(h.past), () => undefined); }, [actions]);
  const all: Item[] = [
    { key: "p1", name: "Overview", what: "Page", go: actions.home }, { key: "p2", name: "Map", what: "Page", go: actions.map },
    { key: "p3", name: "Incidents", what: "Page", go: () => actions.page("history") }, { key: "p5", name: "Trends", what: "Page", go: () => actions.page("trends") }, { key: "p6", name: "Assistant", what: "Page", go: () => actions.page("chat") }, { key: "p4", name: "Add data", what: "Page", go: actions.bring },
    ...(company ?? shop)?.services.map((s) => ({ key: `s${s.id}`, name: s.name, what: "Part", go: () => { actions.map(); actions.select(s.id); } })) ?? [],
    ...past.map((m) => ({ key: `i${m.incident}`, name: m.headline, what: `Past answer, ${m.place || "practice shop"}`, go: () => void actions.reopen(m.incident) })),
    ...shop?.scenarios.map((s) => ({ key: `c${s.id}`, name: s.title, what: "Practice problem", go: () => void actions.start(s) })) ?? [],
    ...options?.samples.map((s) => ({ key: `e${s.id}`, name: `${s.company}: ${s.title}`, what: "Example company", go: () => void actions.openSample(s.id) })) ?? [],
  ];
  const wanted = text.trim().toLowerCase();
  const found = all.filter((i) => `${i.name} ${i.what}`.toLowerCase().includes(wanted)).slice(0, 9);
  const pick = (item?: Item) => { if (item) { box.current?.close(); item.go(); } };
  const keys = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setAt((at + (e.key === "ArrowDown" ? 1 : -1) + found.length) % Math.max(found.length, 1)); }
    if (e.key === "Enter") { e.preventDefault(); pick(found[at]); }
  };
  return (
    <dialog ref={box} className="search" aria-label="Search" onClose={onClose}>
      <div>
        <input id="find" type="text" autoFocus placeholder="Parts, problems, past answers" aria-label="Search" role="combobox" aria-expanded aria-controls="found" aria-activedescendant={found[at] ? `f-${found[at].key}` : undefined} value={text} onChange={(e) => { setText(e.target.value); setAt(0); }} onKeyDown={keys} />
        <ul id="found" role="listbox" aria-label="Results">
          {found.map((i, n) => <li key={i.key} id={`f-${i.key}`} role="option" aria-selected={n === at} onPointerMove={() => setAt(n)} onClick={() => pick(i)}><strong>{i.name}</strong><span>{i.what}</span></li>)}
        </ul>
        {found.length === 0 && <p className="quiet">Nothing matches.</p>}
      </div>
    </dialog>
  );
}

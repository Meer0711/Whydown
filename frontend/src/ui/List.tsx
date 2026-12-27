import { useState } from "react";
import type { Health, Service } from "../types";

/** Above this many parts a map stops being readable, so only the list is offered. */
export const TooMany = 80;
const ORDER: Health[] = ["failing", "slow", "strained", "no_data", "ok"];
const WORDS: Record<Health, string> = {
  ok: "Working", slow: "Slow", strained: "Needs attention", failing: "Failing", no_data: "No data",
};

export function List({ services, health, cause, selected, onPick, onlyTrouble = false }: {
  services: Service[]; health: Record<string, Health>; cause: string | null; selected: string | null; onPick: (id: string | null) => void; onlyTrouble?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [trouble, setTrouble] = useState(onlyTrouble);
  const known = Object.keys(health).length > 0;
  const of = (s: Service) => health[s.id] ?? "ok";
  const wanted = search.trim().toLowerCase();
  const rows = services
    .filter((s) => `${s.name} ${s.id} ${s.role}`.toLowerCase().includes(wanted) && (!trouble || of(s) !== "ok"))
    .sort((a, b) => Number(b.id === cause) - Number(a.id === cause) || ORDER.indexOf(of(a)) - ORDER.indexOf(of(b)) || a.name.localeCompare(b.name));
  return (
    <div className="list" role="region" aria-label="All parts">
      <div className="row">
        <label htmlFor="search">Search parts<input id="search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
        {known && <label className="check"><input id="trouble" type="checkbox" checked={trouble} onChange={(e) => setTrouble(e.target.checked)} />Only parts in trouble or without data</label>}
      </div>
      <p className="quiet" aria-live="polite">{rows.length} of {services.length} parts</p>
      <ul>
        {rows.map((s) => (
          <li key={s.id}>
            <button aria-pressed={selected === s.id} className={s.id === cause ? "cause" : of(s)} onClick={() => onPick(selected === s.id ? null : s.id)}>
              <strong>{s.name}</strong>
              <span>{s.id === cause ? "The cause" : known ? WORDS[of(s)] : ""}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

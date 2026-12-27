import { useMemo } from "react";
import type { Look } from "../scene/Scene";
import { type Places, route } from "../scene/layout";
import type { Call, Health, Service } from "../types";
import { WORDS } from "./Part";

const X = 34, Y = 24, W = 152, H = 46;

/** Everything a part relies on, or everything that relies on it, however far away. */
export function reach(from: string, calls: Call[], way: "caller" | "callee"): Set<string> {
  const other = way === "caller" ? "callee" : "caller", found = new Set<string>(), next = [from];
  while (next.length) {
    const at = next.pop()!;
    for (const c of calls) if (c[way] === at && !found.has(c[other]) && c[other] !== from) { found.add(c[other]); next.push(c[other]); }
  }
  return found;
}

/** The same map as plain boxes. Easier to read closely, print, or use on a slow computer. */
export function Flat({ services, calls, places, looks, health, selected, pointer, onPick }: {
  services: Service[]; calls: Call[]; places: Places; looks: Record<string, Look>; health: Record<string, Health>; selected: string | null; pointer: string | null;
  onPick: (id: string | null) => void;
}) {
  const xs = Object.values(places).map((p) => p[0] * X), ys = Object.values(places).map((p) => p[1] * Y);
  const left = Math.min(...xs) - W / 2 - 20, top = Math.min(...ys) - H / 2 - 20;
  const wide = Math.max(...xs) + W / 2 + 20 - left, tall = Math.max(...ys) + H / 2 + 20 - top;
  const near = useMemo(() => {
    if (!selected) return null;
    return new Set([selected, ...reach(selected, calls, "caller"), ...reach(selected, calls, "callee")]);
  }, [selected, calls]);
  return (
    <div className="flatmap" tabIndex={0} role="region" aria-label="Map as plain boxes">
      <svg viewBox={`${left} ${top} ${wide} ${tall}`} style={{ minWidth: Math.min(wide, 900) }}>
        {calls.map((c) => {
          const path = route(c, places), bad = !["well"].includes(looks[c.callee] ?? "well") && !["well"].includes(looks[c.caller] ?? "well");
          const off = near && !(near.has(c.caller) && near.has(c.callee));
          return <polyline key={`${c.caller} ${c.callee}`} className={`${bad ? "bad" : ""}${off ? " off" : ""}`} points={path.map((p) => `${p[0] * X},${p[1] * Y}`).join(" ")} />;
        })}
        {services.map((s) => {
          const p = places[s.id];
          if (!p) return null;
          const seen = health[s.id], word = looks[s.id] === "cause" ? "The cause" : seen ? WORDS[seen] : "";
          return (
            <g key={s.id} transform={`translate(${p[0] * X - W / 2} ${p[1] * Y - H / 2})`} role="button" tabIndex={0} aria-pressed={selected === s.id} aria-label={s.name.length > 19 ? `${s.name} ${word}` : undefined}
              className={`${looks[s.id]}${seen === "no_data" ? " unknown" : ""}${pointer === s.id ? " now" : ""}${near && !near.has(s.id) ? " off" : ""}`}
              onClick={() => onPick(selected === s.id ? null : s.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(selected === s.id ? null : s.id); } }}>
              <rect width={W} height={H} rx={8} />
              <text x={12} y={word ? 19 : 28}>{s.name.length > 19 ? `${s.name.slice(0, 18)}…` : s.name}</text>
              {word && <text className="word" x={12} y={36}>{word}</text>}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

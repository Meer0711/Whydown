import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { arrange, PLACES } from "../scene/layout";
import { paletteFor } from "../scene/palette";
import { type Look, Scene, SceneGuard } from "../scene/Scene";
import { type Actions, diagnosisOf, healthOf, lookingAt, useStore } from "../store";
import type { Health, ServiceState } from "../types";
import { Flat } from "./Flat";
import { List, TooMany } from "./List";
import { Part, WORDS } from "./Part";
import { healthAt, Replay } from "./Replay";

export function useMedia(query: string) {
  return useSyncExternalStore(
    (changed) => {
      const media = matchMedia(query);
      media.addEventListener("change", changed);
      return () => media.removeEventListener("change", changed);
    },
    () => matchMedia(query).matches,
  );
}

function useNight() {
  const system = useMedia("(prefers-color-scheme: dark)");
  const chosen = useSyncExternalStore(
    (changed) => {
      const watch = new MutationObserver(changed);
      watch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      return () => watch.disconnect();
    },
    () => document.documentElement.dataset.theme,
  );
  return chosen ? chosen === "dark" : system;
}

export function lookOf(health: Health | undefined, isCause: boolean, solved: boolean): Look {
  if (isCause) return "cause";
  if (!health || health === "ok" || health === "no_data") return "well";
  if (solved) return "victim";
  return health === "failing" ? "failing" : "slow";
}

const CLOSEST = 3;

/** The map of a company. `states` colours it on the overview page, where nothing is being investigated. */
export function MapView({ actions, states }: { actions: Actions; states?: ServiceState[] }) {
  const { shop: practice, company, stage, health: seen, steps, selected, insight, moment, listed: wanted } = useStore();
  const preview = stage === "overview";
  const shop = company ?? practice;
  const places = useMemo(() => (company ? arrange(company.services, company.calls) : PLACES), [company]);
  const labels = useRef(new Map<string, HTMLElement>());
  const frame = useRef<HTMLDivElement>(null);
  const [flat, setFlat] = useState(false);
  const [as, setAs] = useState<"3d" | "2d" | "list">(!preview && wanted ? "list" : "3d");
  useEffect(() => { if (!preview && wanted) setAs("list"); }, [preview, wanted]);
  const asList = as === "list", boxes = as === "2d";
  const [zoom, setZoom] = useState(1);
  const night = useNight();
  const still = useMedia("(prefers-reduced-motion: reduce)");
  useEffect(() => setZoom(1), [company?.id]);
  if (!shop) return null;
  const count = shop.services.length;
  const past = stage === "answer" && moment !== null && insight !== null;
  const now = preview ? Object.fromEntries((states ?? []).map((s) => [s.service, healthOf(s)])) : seen;
  const health = past ? healthAt(insight.timeline, moment) : now;
  const listed = asList || count > TooMany;
  const cause = stage === "answer" && !past ? diagnosisOf(steps)?.service ?? null : null;
  const others = cause ? diagnosisOf(steps)?.other_causes.map((o) => o.service) ?? [] : [];
  const solved = stage === "answer" && cause !== null;
  const looks = Object.fromEntries(shop.services.map((s) => [s.id, lookOf(health[s.id], s.id === cause || others.includes(s.id), solved)]));
  const pointer = stage === "watching" ? lookingAt(steps) : cause;
  const part = preview ? undefined : shop.services.find((s) => s.id === selected);
  const known = Object.keys(health).length > 0;
  const status = !part || !known ? "" : part.id === cause ? "This is the cause" : others.includes(part.id) ? "This is a second problem" : WORDS[health[part.id] ?? "ok"];
  const pick = (id: string | null) => { if (preview) actions.map(); actions.select(id); };
  const shown = new Set(Object.values(looks));
  return (
    <div className="mapview" ref={frame}>
      <div className="mapbar">
        {count <= TooMany && (
          <div className="zoom" role="group" aria-label="Show as">
            {([["3d", "3D map"], ["2d", "2D map"], ["list", "List"]] as const).map(([v, name]) => <button key={v} id={`as-${v}`} className="small" aria-pressed={as === v} onClick={() => setAs(v)}>{name}</button>)}
          </div>
        )}
        {!listed && !flat && !boxes && (
          <div className="zoom" role="group" aria-label="Map size">
            <button className="small" aria-label="Zoom out" disabled={zoom <= 1} onClick={() => setZoom(Math.max(1, zoom / 1.5))}>−</button>
            <button className="small" aria-label="Zoom in" disabled={zoom >= CLOSEST} onClick={() => setZoom(Math.min(CLOSEST, zoom * 1.5))}>+</button>
            {zoom > 1 && <button className="small" onClick={() => setZoom(1)}>Whole map</button>}
          </div>
        )}
        {document.fullscreenEnabled && <button className="small wide" onClick={() => void (document.fullscreenElement ? document.exitFullscreen() : frame.current?.requestFullscreen())}>Full screen</button>}
        {!listed && known && (
          <ul className="legend" aria-label="What the colours mean">
            {shown.has("cause") ? <li className="bad">The cause</li> : shown.has("failing") && <li className="bad">Failing</li>}
            {shown.has("slow") && <li className="slow">Slow or nearly full</li>}
            {shown.has("victim") && <li className="victim">Only affected</li>}
            <li className="well">Working</li>
            {Object.values(health).includes("no_data") && <li className="unknown">No data</li>}
          </ul>
        )}
      </div>
      <div className={`stage${flat && !listed ? " flat" : ""}${stage === "answer" ? " replaying" : ""}`}>
        {listed && <List services={shop.services} health={health} cause={cause} selected={selected} onPick={pick} onlyTrouble={wanted === "trouble"} />}
        {!listed && boxes && <Flat services={shop.services} calls={shop.calls} places={places} looks={looks} health={health} selected={preview ? null : selected} pointer={pointer} onPick={pick} />}
        {!listed && !boxes && (
          <div className="board">
            {!flat && (
              <SceneGuard onFail={() => setFlat(true)}>
                <Scene
                  key={company?.id ?? "practice"} services={shop.services} calls={shop.calls} places={places} looks={looks} health={health} pointer={pointer}
                  palette={paletteFor(night)} still={still} labels={labels} onPick={pick} zoom={zoom}
                />
              </SceneGuard>
            )}
            <div className="labels" role="region" aria-label={`Parts of ${company?.name ?? "the shop"}`}>
              {shop.services.map((s) => (
                <button
                  key={s.id} aria-pressed={selected === s.id}
                  className={`${looks[s.id]}${health[s.id] === "no_data" ? " unknown" : ""}${pointer === s.id ? " now" : ""}`}
                  ref={(el) => { if (el) labels.current.set(s.id, el); else labels.current.delete(s.id); }}
                  onClick={() => pick(selected === s.id ? null : s.id)}
                >
                  {s.name}{health[s.id] === "no_data" && <small> no data</small>}
                </button>
              ))}
            </div>
          </div>
        )}
        {stage === "answer" && insight && insight.timeline.minutes.length > 1 && <Replay actions={actions} still={still} />}
        {part && <Part part={part} status={status} services={shop.services} actions={actions} />}
      </div>
    </div>
  );
}

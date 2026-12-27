import { type CSSProperties, useEffect, useMemo, useRef, useState } from "react";
import type { Backend } from "./api";
import { createActions, saved, type Stage, useStore } from "./store";
import { MapView } from "./ui/MapView";
import { OverviewPage } from "./ui/Overview";
import { ChatPage } from "./ui/Chat";
import { Panel } from "./ui/Panel";
import { Sidebar, Topbar } from "./ui/Shell";
import { TrendsPage } from "./ui/Trends";

const WITH_MAP = new Set<Stage>(["choose", "ready", "watching", "answer", "fixed"]);
const LEAST = 340, MOST = 680;

export function App({ backend }: { backend: Backend }) {
  const actions = useMemo(() => createActions(backend), [backend]);
  const stage = useStore((s) => s.stage);
  const [menu, setMenu] = useState(false);
  const [width, setWidth] = useState(Number(saved.get("panel")) || 400);
  const work = useRef<HTMLElement>(null);
  useEffect(() => { void actions.load(); }, [actions]);
  const size = (next: number) => { const w = Math.round(Math.max(LEAST, Math.min(MOST, next))); setWidth(w); saved.set("panel", String(w)); };
  return (
    <div className="app">
      <Sidebar actions={actions} open={menu} onClose={() => setMenu(false)} />
      {menu && <div className="shade" onClick={() => setMenu(false)} />}
      <div className="content">
        <Topbar actions={actions} onMenu={() => setMenu(!menu)} />
        {WITH_MAP.has(stage) ? (
          <main ref={work} className="work" style={{ "--panel": `${width}px` } as CSSProperties}>
            <Panel actions={actions} />
            <div
              className="divider" role="separator" aria-orientation="vertical" aria-label="Width of the text" tabIndex={0} aria-valuenow={width} aria-valuemin={LEAST} aria-valuemax={MOST}
              onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
              onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) size(e.clientX - work.current!.getBoundingClientRect().left); }}
              onKeyDown={(e) => { if (e.key === "ArrowLeft") size(width - 20); if (e.key === "ArrowRight") size(width + 20); }}
            />
            <MapView actions={actions} />
          </main>
        ) : stage === "trends" ? <main className="page"><TrendsPage actions={actions} /></main> : stage === "chat" ? <main className="page"><ChatPage actions={actions} /></main> : stage === "overview" ? <main className="page"><OverviewPage actions={actions} /></main> : <main className="page"><Panel actions={actions} /></main>}
      </div>
    </div>
  );
}

import { useEffect, useState } from "react";
import { type Actions, evidenceOf, useStore } from "../store";
import type { Health, PartDetails, Service } from "../types";
import { LineChart, show } from "./Chart";
import { EditPart, TeamUpdateForm } from "./Company";

const NAMES: Record<string, string> = {
  requests: "Requests", errors: "Requests that fail", latency: "Response time", cpu: "Processor in use", memory: "Memory in use",
  connections: "Connections in use", disk: "Storage in use", backlog: "Queue filled",
};

export function Part({ part, status, services, actions }: { part: Service; status: string; services: Service[]; actions: Actions }) {
  const { incident, company, steps, technical, account } = useStore();
  const [found, setFound] = useState<PartDetails | null>(null);
  const from = company?.id ?? null;
  useEffect(() => {
    let mine = true;
    setFound(null);
    if (incident || from) actions.backend.part({ incident, company: from }, part.id).then((d) => { if (mine) setFound(d); }, () => undefined);
    return () => { mine = false; };
  }, [actions, incident, from, part.id]);
  const mine = company && !company.example && !company.live && account?.role !== "viewer";
  const clues = evidenceOf(steps).filter((e) => e.service === part.id);
  const others = (ids: string[]) => ids.map((id) => services.find((s) => s.id === id)).filter((s) => s !== undefined);
  return (
    <aside className="part" aria-label={`About ${part.name}`}>
      <button className="close" aria-label="Close" onClick={() => actions.select(null)}>×</button>
      <h2>{part.name}</h2>
      <p>{part.role}</p>
      {status && <p><strong>{status}</strong></p>}
      {clues.length > 0 && <ul>{clues.map((c) => <li key={c.id}>{c.plain}</li>)}</ul>}
      {found && (
        <>
          {found.needs.length > 0 && <Linked title="Relies on" list={others(found.needs)} actions={actions} />}
          {found.needed_by.length > 0 && <Linked title="Used by" list={others(found.needed_by)} actions={actions} />}
          <details open={technical}>
            <summary>Measurements</summary>
            {found.measures.length === 0 && <p className="quiet">This part sends no measurements.</p>}
            <div className="measures">
              {found.measures.map((m) => (
                <figure key={m.name}>
                  <figcaption>{NAMES[m.name] ?? m.name}{m.normal !== null && <small> normally {show(m.normal)} {m.unit === "per second" ? "a second" : m.unit}</small>}</figcaption>
                  <LineChart minutes={m.values.map((_, i) => (i * m.step_seconds) / 60)} values={m.values} unit={m.unit} normal={m.normal} label={`${NAMES[m.name] ?? m.name} of ${part.name}`} height={58} axis={false} marks={found.changes} />
                </figure>
              ))}
            </div>
          </details>
          {found.logs.length > 0 && (
            <details open={technical}>
              <summary>Latest messages</summary>
              <ul className="logs">{found.logs.slice(-8).map((l, i) => <li key={i}><small>Minute {Math.round(l.minute)}, {l.level.toLowerCase()}</small><code>{l.message}</code></li>)}</ul>
            </details>
          )}
          {found.changes.length > 0 && (
            <details open={technical}>
              <summary>Changes</summary>
              <ul className="logs">{found.changes.map((c, i) => <li key={i}><small>Minute {Math.round(c.minute)}</small> {c.text || c.kind}</li>)}</ul>
            </details>
          )}
        </>
      )}
      {mine && <TeamUpdateForm key={`u${part.id}`} part={part} actions={actions} />}
      {mine && <EditPart key={part.id} part={part} actions={actions} />}
    </aside>
  );
}

function Linked({ title, list, actions }: { title: string; list: Service[]; actions: Actions }) {
  return <p className="linked">{title}: {list.map((s, i) => <span key={s.id}>{i > 0 && ", "}<button className="link" onClick={() => actions.select(s.id)}>{s.name}</button></span>)}</p>;
}

export const WORDS: Record<Health, string> = {
  ok: "Working", slow: "Slow", strained: "Needs attention", failing: "Failing", no_data: "No data",
};

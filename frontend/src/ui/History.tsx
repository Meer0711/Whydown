import { useEffect, useRef, useState } from "react";
import { type Actions, useStore } from "../store";
import type { Follow, History, Memory } from "../types";
import { Past } from "./Answer";

const STATES: Record<Follow, string> = { open: "Open", working: "Being fixed", done: "Done" };
const SHOW = { all: "All", ...STATES };

/** Who is looking after it, and how far they are. Saved as soon as it changes. */
function Handling({ memory, actions, onChange }: { memory: Memory; actions: Actions; onChange: (m: Memory) => void }) {
  const [owner, setOwner] = useState(memory.owner ?? "");
  const [problem, setProblem] = useState("");
  // Shown at once and sent one after another, so a quick second change never undoes the first.
  const last = useRef<Promise<void>>(Promise.resolve());
  const save = (state: Follow, who: string) => {
    if (state === (memory.state ?? "open") && who === (memory.owner ?? "")) return;
    const before = memory;
    setProblem("");
    onChange({ ...memory, state, owner: who });
    last.current = last.current.then(() => actions.backend.follow_up(memory.incident, state, who)).then(
      () => { void actions.refreshSets(); },
      (e: Error) => { setProblem(e.message); setOwner(before.owner ?? ""); onChange(before); },
    );
  };
  return (
    <div className="handling">
      <select aria-label={`Progress of ${memory.headline}`} value={memory.state ?? "open"} onChange={(e) => save(e.target.value as Follow, owner.trim())}>
        {(Object.keys(STATES) as Follow[]).map((s) => <option key={s} value={s}>{STATES[s]}</option>)}
      </select>
      <input aria-label={`Who looks after ${memory.headline}`} placeholder="Who is on it?" maxLength={60} value={owner} onChange={(e) => setOwner(e.target.value)} onBlur={() => save(memory.state ?? "open", owner.trim())} />
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}

export function HistoryPage({ actions }: { actions: Actions }) {
  const account = useStore((s) => s.account);
  const [found, setFound] = useState<History | null>(null);
  const [problem, setProblem] = useState("");
  const [show, setShow] = useState<keyof typeof SHOW>("all");
  const edits = account?.role !== "viewer";
  const list = found?.past.filter((m) => show === "all" || (m.state ?? "open") === show) ?? [];
  useEffect(() => { actions.backend.history().then(setFound, (e: Error) => setProblem(e.message)); }, [actions, account]);
  return (
    <>
      <h1>Past investigations</h1>
      {problem && <p role="alert">{problem}</p>}
      {found && found.judged > 0 && <p>Your team marked {found.right} of {found.judged} answers as right.</p>}
      {found && Object.entries(found.by_strength).length > 0 && (
        <p className="quiet">{(["strong", "some", "weak"] as const).filter((s) => found.by_strength[s]).map((s) => `${s[0]!.toUpperCase()}${s.slice(1)} evidence: ${found.by_strength[s]!.right} of ${found.by_strength[s]!.judged} right.`).join(" ")}</p>
      )}
      {found?.past.length === 0 && (
        <p>{account?.accounts && !account.signed_in ? "Sign in to see what your team has investigated." : "Nothing here yet. Investigate a problem and it will show up here."}</p>
      )}
      {found && found.past.length > 0 && (
        <>
          <div className="zoom" role="group" aria-label="Show">
            {(Object.keys(SHOW) as (keyof typeof SHOW)[]).map((s) => <button key={s} className="small" aria-pressed={show === s} onClick={() => setShow(s)}>{SHOW[s]}</button>)}
          </div>
          {list.length === 0 && <p className="quiet">None here.</p>}
          <ul className="past">
            {list.map((m) => (
              <li key={m.incident}>
                <small>{m.alarm && <b className="tag">Alarm</b>}{m.place || "Practice shop"}</small><Past memory={m} actions={actions} />
                {edits && <Handling memory={m} actions={actions} onChange={(n) => setFound((f) => f && { ...f, past: f.past.map((p) => (p.incident === n.incident ? n : p)) })} />}
              </li>
            ))}
          </ul>
        </>
      )}
      <button id="back" onClick={actions.home}>Back to the overview</button>
    </>
  );
}

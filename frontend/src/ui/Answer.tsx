import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { type Actions, compared, diagnosisOf, evidenceOf, useStore } from "../store";
import type { Diagnosis, Memory } from "../types";
import { Warnings } from "./Company";

const LEVELS = { strong: 3, some: 2, weak: 1 } as const;
const KINDS: Record<string, string> = { metric: "Measurement", log: "Error message", call: "Calls between parts", change: "Recent change", team: "Said by a person" };

/** In words and steps, never a percentage: nobody has measured one on real outages. */
export function StrengthOf({ d }: { d: Diagnosis }) {
  const { steps } = useStore();
  const used = evidenceOf(steps).filter((e, i, all) => d.evidence_ids.includes(e.id) && all.findIndex((x) => x.id === e.id) === i);
  const kinds = new Set(used.map((e) => e.source)).size;
  return (
    <p className="sure">
      <span className={`steps3 ${d.strength}`} aria-hidden>{[1, 2, 3].map((n) => <i key={n} className={n <= LEVELS[d.strength] ? "on" : ""} />)}</span>
      <strong>{d.strength[0]!.toUpperCase() + d.strength.slice(1)} evidence</strong>
      {used.length > 0 && <span className="quiet">{used.length} {used.length === 1 ? "clue" : "clues"} of {kinds} {kinds === 1 ? "kind" : "kinds"}</span>}
    </p>
  );
}

/** Compares this answer with the problem that was fixed. */
function Checked({ d }: { d: Diagnosis }) {
  const check = useStore((s) => s.check);
  if (!check) return null;
  const { same, gone } = compared(d, check);
  const words = !gone
    ? "The fix has not worked yet. The same problem is still there."
    : same
      ? "The fix worked. The problem shows in this data, but it is over."
      : d.cause === "healthy" && d.strength === "strong"
        ? "The fix worked. The problem no longer shows."
        : d.cause === "healthy" ? "The problem no longer shows, but some parts sent no data." : "The earlier problem is gone, but this data shows a different one.";
  return <p className={`checked ${gone ? "good" : "bad"}`} role="status"><strong>{words}</strong> <span>Before: {check.headline}.</span></p>;
}
const TABS = ["Answer", "Impact", "Clues", "Ask"] as const;
type Tab = (typeof TABS)[number];

/** One question per tab: what is wrong, how bad it is, how we know, and anything else. */
export function Answer({ actions }: { actions: Actions }) {
  const { steps } = useStore();
  const [tab, setTab] = useState<Tab>(useStore.getState().viewAs === "business" ? "Impact" : "Answer");
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  const d = diagnosisOf(steps);
  if (!d) return null;
  const View = { Answer: Why, Impact, Clues, Ask }[tab];
  const move = (by: number) => {
    const next = TABS[(TABS.indexOf(tab) + by + TABS.length) % TABS.length]!;
    setTab(next);
    document.getElementById(`tab-${next}`)?.focus();
  };
  return (
    <>
      {d.ended_minute !== null && <p className="badge">Already over</p>}
      <h1 ref={heading} tabIndex={-1}>{d.headline}</h1>
      <Checked d={d} />
      <div className="tabs" role="tablist" aria-label="About this answer" onKeyDown={(e) => { if (e.key === "ArrowRight") move(1); if (e.key === "ArrowLeft") move(-1); }}>
        {TABS.map((t) => (
          <button key={t} id={`tab-${t}`} role="tab" aria-selected={t === tab} aria-controls="tab" tabIndex={t === tab ? 0 : -1} onClick={() => setTab(t)}>{t}</button>
        ))}
      </div>
      <div id="tab" className="tab" role="tabpanel" aria-labelledby={`tab-${tab}`}><View d={d} actions={actions} /></div>
    </>
  );
}

interface ViewProps { d: Diagnosis; actions: Actions }

function Why({ d, actions }: ViewProps) {
  const { busy, company, insight, account } = useStore();
  const [report, setReport] = useState(false);
  // These buttons appear where "Skip to the answer" was. A double click there must not press them.
  const [settled, setSettled] = useState(false);
  useEffect(() => { const timer = setTimeout(() => setSettled(true), 400); return () => clearTimeout(timer); }, []);
  const next = company ? `Back to ${company.name}` : "Try another problem";
  const viewer = company && account?.role === "viewer";
  return (
    <>
      <p>{d.explanation}</p>
      <StrengthOf d={d} />
      {company && company.knows_normal === false && d.service && <p className="quiet small-text">There was no healthy day to compare with, so I took the start of this data as normal.</p>}
      {d.notes.map((n) => <p key={n} className="note">{n}</p>)}
      {d.other_causes.map((o) => (
        <section key={o.service} className="second">
          <h2>There is a second problem</h2>
          <p><strong>{o.headline}.</strong> {o.explanation}</p>
          {o.fix && <p>To fix it: {o.fix.title.toLowerCase()}.</p>}
        </section>
      ))}
      {insight && insight.similar.length > 0 && (
        <section>
          <h2>This has happened before</h2>
          <ul className="clues">{insight.similar.map((m) => <li key={m.incident}><Past memory={m} actions={actions} /></li>)}</ul>
        </section>
      )}
      {insight && <Warnings list={insight.outlook} />}
      {d.fix && (
        <section className="fix">
          <h2>{d.fix.title}</h2>
          <p>{d.fix.detail}</p>
          <p className="quiet">Risk: {d.fix.risk}</p>
        </section>
      )}
      {d.prevent && <section><h2>Stop it happening again</h2><p>{d.prevent}</p></section>}
      <div className="row">
        {d.fix && !viewer && <button id="approve" className="main" disabled={busy || !settled} onClick={() => void actions.approve()}>Approve this fix</button>}
        <button id="again" disabled={!settled} className={d.fix ? "" : "main"} onClick={actions.reset}>{next}</button>
      </div>
      <button id="report" className="link" onClick={() => setReport(true)}>Open the report</button>
      {company && !viewer && !company.example && <Judge actions={actions} />}
      {report && <Report actions={actions} onClose={() => setReport(false)} />}
    </>
  );
}

const day = (at: number) => new Date(at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "long" });

export function Past({ memory: m, actions }: { memory: Memory; actions: Actions }) {
  return (
    <>
      <button className="link" onClick={() => void actions.reopen(m.incident)}>{m.headline}</button>{" "}
      <span className="quiet">{day(m.at)}. {m.right === null ? "" : m.right ? "Confirmed as right." : `Marked as wrong. ${m.actual}`} {m.note}</span>
    </>
  );
}

/** People close the loop, and the next similar problem shows what they learned. */
export function Judge({ actions }: { actions: Actions }) {
  const { insight, busy } = useStore();
  const [right, setRight] = useState<boolean | null>(null);
  const [text, setText] = useState("");
  if (!insight) return null;
  if (insight.outcome) return <p role="status" className="quiet">Thank you. This is remembered for next time.</p>;
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (right !== null) void actions.judge({ right, fixed: null, actual: right ? "" : text.trim(), note: right ? text.trim() : "" });
  };
  return (
    <form className="edit" onSubmit={save}>
      <fieldset>
        <legend>Was this right?</legend>
        <button type="button" id="right" aria-pressed={right === true} onClick={() => setRight(true)}>Yes</button>
        <button type="button" id="wrong" aria-pressed={right === false} onClick={() => setRight(false)}>No</button>
      </fieldset>
      {right !== null && (
        <>
          <label htmlFor="learned">{right ? "What helped? (optional)" : "What was it really? (optional)"}
            <input id="learned" maxLength={300} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <button id="remember" className="main" disabled={busy}>Remember this</button>
        </>
      )}
    </form>
  );
}

function Impact() {
  const { insight } = useStore();
  const [value, setValue] = useState("");
  const [orders, setOrders] = useState("");
  if (!insight) return <p className="quiet">Working out what it meant for customers.</p>;
  const i = insight.impact;
  if (!i.failed) return <p>No failed requests were measured at the parts customers use directly.</p>;
  const worst = Math.max(...i.parts.map((p) => p.failed));
  const cost = Math.round((i.failed / 100) * Number(orders) * Number(value));
  return (
    <>
      <p className="number"><strong>{i.at_least && <small>At least </small>}{i.failed.toLocaleString()}</strong> requests from customers failed</p>
      <p>That is {(i.share * 100).toFixed(1)}% of all requests in this time.{i.lasted_minutes > 0 && (i.ended_minute === null ? ` It has lasted about ${i.lasted_minutes} minutes so far.` : ` It lasted about ${i.lasted_minutes} minutes.`)}</p>
      {i.at_least && <p className="note">The true number is higher. {i.began_earlier ? "The trouble began before your data starts." : "Some readings are missing."}</p>}
      <p className="quiet">Counted where customers arrive: {i.counted_at.slice(0, 4).join(", ")}{i.counted_at.length > 4 && ` and ${i.counted_at.length - 4} more`}.</p>
      <section>
        <h2>Parts that failed most</h2>
        <ul className="bars">
          {i.parts.slice(0, 6).map((p) => (
            <li key={p.id}><span>{p.name}</span><i aria-hidden style={{ width: `${(p.failed / worst) * 100}%` }} /><b>{p.failed.toLocaleString()}</b></li>
          ))}
        </ul>
        <p className="quiet">One visit can pass through several parts, so do not add these up.</p>
      </section>
      <section>
        <h2>Estimate the lost sales</h2>
        <label htmlFor="orders">Of 100 failed requests, how many would have been an order?<input id="orders" type="number" min={0} max={100} step="any" inputMode="decimal" value={orders} onChange={(e) => setOrders(e.target.value)} /></label>
        <label htmlFor="value">Value of a typical order<input id="value" type="number" min={0} step="any" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} /></label>
        <p aria-live="polite">{cost > 0 ? <><strong>About {cost.toLocaleString()}</strong> in lost orders. This is only as good as your two numbers.</> : "Fill in both numbers to see an estimate."}</p>
      </section>
    </>
  );
}

function Clues({ d, actions }: ViewProps) {
  const { steps, shop: practice, company, technical } = useStore();
  const services = (company ?? practice)?.services ?? [];
  const clues = evidenceOf(steps).filter((e, i, all) => d.evidence_ids.includes(e.id) && all.findIndex((x) => x.id === e.id) === i);
  const cleared = d.ruled_out.map((id) => services.find((s) => s.id === id)?.name ?? id);
  return (
    <>
      {clues.length > 0 ? (
        <>
          <h2>How it knows</h2>
          <ul className="clues cards">
            {clues.map((e) => (
              <li key={e.id} className="clue">
                <small>{KINDS[e.source] ?? e.source}{e.onset_minute !== null && `, from minute ${Math.round(e.onset_minute)}`}</small>
                <span>{e.plain}</span>
                {technical && <code>{e.technical}</code>}
              </li>
            ))}
          </ul>
          <button id="technical" className="link" aria-expanded={technical} onClick={() => actions.viewAs(technical ? "simple" : "engineer")}>
            {technical ? "Hide technical details" : "Show technical details"}
          </button>
        </>
      ) : <p>It checked every part and found nothing unusual.</p>}
      {d.alternatives.length > 0 && (
        <section>
          <h2>Other explanations it considered</h2>
          <ul className="clues">{d.alternatives.map((a) => <li key={a.service + a.cause}><strong>{a.headline}.</strong> <span className="quiet">Less likely: {a.against.join(" ")}</span></li>)}</ul>
        </section>
      )}
      {cleared.length > 0 && <section><h2>Affected, but not to blame</h2><p>{cleared.join(", ")}</p></section>}
    </>
  );
}

function Ask({ actions }: ViewProps) {
  const { insight, talk, busy } = useStore();
  const [question, setQuestion] = useState("");
  const send = (e: FormEvent) => {
    e.preventDefault();
    if (question.trim().length > 1) void actions.ask(question.trim()).then(() => setQuestion(""));
  };
  return (
    <>
      <p className="quiet">Ask about this problem. Answers come only from what was found.</p>
      <div className="row chips">
        {insight?.suggestions.filter((s) => !talk.some((t) => t.question === s)).map((s) => <button key={s} disabled={busy} onClick={() => void actions.ask(s)}>{s}</button>)}
      </div>
      <dl className="talk" aria-live="polite">
        {talk.map((t, i) => <div key={i}><dt>{t.question}</dt><dd>{t.reply.text}{t.reply.by === "ai" && <span className="quiet"> Written by the AI model.</span>}</dd></div>)}
      </dl>
      <form className="edit" onSubmit={send}>
        <label htmlFor="question">Your question<input id="question" maxLength={300} value={question} onChange={(e) => setQuestion(e.target.value)} /></label>
        <button id="ask" className="main" disabled={busy}>Ask</button>
      </form>
    </>
  );
}

function Report({ actions, onClose }: { actions: Actions; onClose: () => void }) {
  const { incident } = useStore();
  const box = useRef<HTMLDialogElement>(null), page = useRef<HTMLIFrameElement>(null);
  const [html, setHtml] = useState("");
  const [problem, setProblem] = useState("");
  useEffect(() => {
    box.current?.showModal();
    actions.backend.report(incident!, "html").then(setHtml, (e: Error) => setProblem(e.message));
  }, [actions, incident]);
  const save = async (kind: "md" | "csv") => {
    try {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([await actions.backend.report(incident!, kind)]));
      link.download = `whydown-report.${kind}`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    } catch (e) { setProblem((e as Error).message); }
  };
  const buttons: ReactNode = actions.backend.recorded
    ? <p className="quiet">In the full app you can save this as a PDF, a text file or a table.</p>
    : (
      <div className="row">
        <button id="save-pdf" className="main" disabled={!html} onClick={() => page.current?.contentWindow?.print()}>Print or save as PDF</button>
        <button id="save-text" onClick={() => void save("md")}>Save as text</button>
        <button id="save-table" onClick={() => void save("csv")}>Save the clues as a table</button>
      </div>
    );
  return (
    <dialog ref={box} className="report" aria-label="Report" onClose={onClose}>
      <div>
        {problem ? <p role="alert">{problem}</p> : <iframe ref={page} title="Report" srcDoc={html} />}
        {buttons}
        <button id="close-report" onClick={() => box.current?.close()}>Close</button>
      </div>
    </dialog>
  );
}

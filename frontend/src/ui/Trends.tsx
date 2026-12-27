import { useEffect, useState } from "react";
import { type Actions, useStore } from "../store";
import type { Trends } from "../types";
import { LineChart } from "./Chart";

const RANGES = [[1, "24 hours"], [7, "7 days"], [30, "30 days"], [90, "90 days"]] as const;
const percent = (share: number) => (share === 0 ? "100" : share < 0.0001 ? "99.99" : (100 * (1 - share)).toFixed(2));
const at = (seconds: number, days: number) => new Date(seconds * 1000).toLocaleString(undefined, days === 1 ? { hour: "numeric", minute: "2-digit" } : { day: "numeric", month: "short", ...(days < 90 && { hour: "numeric" }) });

/** The long view: whether things get better or worse. It only shows hours that were really measured. */
export function TrendsPage({ actions }: { actions: Actions }) {
  const { company, account } = useStore();
  const [days, setDays] = useState(30);
  const [part, setPart] = useState("");
  const [asTable, setAsTable] = useState(false);
  const [example, setExample] = useState(false);
  const [answer, setFound] = useState<Trends | null>(null);
  const [problem, setProblem] = useState("");
  const [again, setAgain] = useState(0);
  const id = company?.id ?? "";
  const showExample = example || !id;
  useEffect(() => { setPart(""); setFound(null); }, [showExample, id]);
  useEffect(() => {
    let mine = true;
    setProblem("");
    (showExample ? actions.backend.trendsExample(days, part) : actions.backend.trends(id, days, part)).then((t) => { if (mine) setFound(t); }, (e: Error) => { if (mine) setProblem(e.message); });
    return () => { mine = false; };
  }, [actions, id, days, part, showExample, again]);
  const found = answer && answer.example === showExample ? answer : null; // never mix the example with real numbers
  // While the past is being read, or a live system is open, look again now and then.
  const waiting = found?.collecting && !found.collecting.done;
  useEffect(() => {
    if (!found?.live) return;
    const timer = setInterval(() => { if (document.visibilityState === "visible") setAgain((n) => n + 1); }, waiting ? 5_000 : 300_000);
    return () => clearInterval(timer);
  }, [found?.live, waiting]);
  const parts = showExample ? found?.parts ?? [] : company?.services.filter((s) => !s.external) ?? [];
  const name = (sid: string) => parts.find((p) => p.id === sid)?.name ?? sid;
  const title = showExample ? found?.name ?? "Example" : company!.name;
  const empty = found && !showExample && !found.since;
  const guest = account?.accounts && !account.signed_in;
  return (
    <div className="overview trends">
      <div className="title">
        <div><h1>Trends</h1><p className="quiet">{title}{found?.since && !showExample ? `, measured since ${new Date(found.since * 1000).toLocaleDateString(undefined, { day: "numeric", month: "long" })}` : ""}</p></div>
        {!empty && (
          <div className="row">
            <div className="zoom" role="group" aria-label="How far back">
              {RANGES.map(([d, words]) => <button key={d} id={`days-${d}`} className="small" aria-pressed={days === d} onClick={() => setDays(d)}>{words}</button>)}
            </div>
            <select id="trend-part" aria-label="Part" value={part} onChange={(e) => setPart(e.target.value)}><option value="">All customers</option>{parts.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          </div>
        )}
      </div>
      {problem && <p role="alert" className="alert">{problem}</p>}
      {showExample && found && (
        <div className="fresh slow"><span><strong>Example</strong> These are made-up numbers for a made-up shop. {id ? "" : "Open a company to see its own."}</span>{id && <button className="small" onClick={() => setExample(false)}>Back to {company!.name}</button>}</div>
      )}
      {found?.collecting?.problem && <div className="fresh bad"><span role="status"><strong>History has stopped</strong> {found.collecting.problem} It is tried again every ten minutes.</span></div>}
      {waiting && !found.collecting?.problem && <div className="fresh"><span role="status"><strong>Reading the past 30 days</strong> This page fills in by itself.</span></div>}
      {empty && !waiting && (
        <section className="card" id="no-history">
          <h2>No history yet</h2>
          <p>Long charts need data from many days, and this data covers only {company!.minutes} minutes. There are two ways to get them:</p>
          <ul className="clues">
            <li><strong>Connect live monitoring.</strong> Whydown reads up to 30 past days at once, as far as your monitoring kept them, and then adds every new hour.</li>
            <li><strong>Upload files regularly</strong> under the same company name. Each upload adds its hours.</li>
          </ul>
          <div className="row"><button className="main" onClick={actions.bring}>{guest ? "Sign in to connect your data" : "Add data"}</button><button id="see-example" onClick={() => setExample(true)}>See an example month</button></div>
        </section>
      )}
      {!found && !problem && <div className="card"><div className="skeleton" /></div>}
      {found && !empty && <Charts found={found} part={part} title={part ? name(part) : "All customers"} name={name} asTable={asTable} setAsTable={setAsTable} setPart={setPart} actions={actions} />}
    </div>
  );
}

function Charts({ found, part, title, name, asTable, setAsTable, setPart, actions }: {
  found: Trends; part: string; title: string; name: (id: string) => string; asTable: boolean; setAsTable: (v: boolean) => void; setPart: (id: string) => void; actions: Actions;
}) {
  const { points, total, before, days } = found;
  const minutes = points.map((p) => (p.at - found.from) / 60);
  const span = found.bucket_hours === 1 ? "hour" : found.bucket_hours === 24 ? "day" : `${found.bucket_hours} hours`;
  const names = { tick: (m: number) => at(found.from + m * 60, days), at: (i: number) => at(points[i]!.at, days) };
  const marks = found.incidents.map((i) => ({ minute: Math.min((i.at - found.from) / 60, minutes.at(-1) ?? 0), text: i.headline }));
  const missing = days * 24 - total.measured_hours;
  const compare = (now: number | null, then: number | null | undefined, better: "less" | "more", words: (v: number) => string) => {
    if (now === null || then === null || then === undefined) return "No earlier period to compare with";
    if (Math.abs(now - then) <= Math.abs(then) * 0.02) return "About the same as the period before";
    return `${(now < then) === (better === "less") ? "Better" : "Worse"} than before (${words(then)})`;
  };
  const measures = [
    ["Requests that fail", points.map((p) => p.failing), "%"],
    ["Response time", points.map((p) => p.latency), "ms"],
    ["Requests per minute", points.map((p) => p.per_minute), "a minute"],
  ] as const;
  return (
    <>
      <ul className="kpis" aria-label="Key numbers">
        <li className="card"><h2>Requests that worked</h2><strong>{total.share === null ? "No data" : `${percent(total.share)}%`}</strong><span>{compare(total.share, before?.share, "less", (v) => `${percent(v)}%`)}</span></li>
        <li className="card"><h2>Failed requests</h2><strong>{total.failed === null ? "No data" : total.failed.toLocaleString()}</strong><span>{total.requests === null ? "" : `of ${total.requests.toLocaleString()}`}</span></li>
        <li className="card"><h2>Hours with trouble</h2><strong>{total.share === null ? "No data" : total.trouble_hours}</strong><span>at least 5 in 100 requests failed</span></li>
        <li className="card"><h2>Average response</h2><strong>{total.latency === null ? "No data" : `${Math.round(total.latency).toLocaleString()} ms`}</strong><span>{compare(total.latency, before?.latency, "less", (v) => `${Math.round(v).toLocaleString()} ms`)}</span></li>
      </ul>
      {missing > 0 && <p className="quiet small-text">{total.measured_hours} of {days * 24} {total.measured_hours === 1 ? "hours was" : "hours were"} measured. Gaps are left empty, and are not counted as good or bad.</p>}
      <div className="head"><h2>{title}</h2><button className="link" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>{asTable ? "Show as charts" : "Show as table"}</button></div>
      {asTable ? (
        <section className="card"><div className="scroll tall" tabIndex={0} role="region" aria-label={`${title} as a table`}><table>
          <thead><tr><th>From</th>{measures.map(([m]) => <th key={m}>{m}</th>)}</tr></thead>
          <tbody>{points.map((p, i) => <tr key={p.at}><td>{names.at(i)}</td>{measures.map(([m, values, unit]) => <td key={m}>{values[i] === null ? "not measured" : `${values[i]!.toLocaleString()}${unit === "%" ? "%" : unit === "ms" ? " ms" : ""}`}</td>)}</tr>)}</tbody>
        </table></div></section>
      ) : (
        <div className="stack">
          {measures.map(([m, values, unit], i) => (
            <section key={m} className={`card${i === 0 ? " wide" : ""}`}>
              <h3>{m}</h3>
              <LineChart minutes={minutes} values={values as (number | null)[]} unit={unit} label={`${m}, ${title}`} marks={i === 0 ? marks : []} height={i === 0 ? 240 : 170} names={names} />
              <p className="quiet small-text">Each point is {span === "hour" ? "one hour" : span === "day" ? "one day" : span}.{i === 0 && marks.length > 0 && " Upright lines are incidents."}</p>
            </section>
          ))}
        </div>
      )}
      <div className="two even">
        <section className="card" id="worst">
          <h2>Where requests failed most</h2>
          {found.worst.length === 0 ? <p className="quiet">No part had failures worth mentioning.</p> : (
            <table><thead><tr><th>Part</th><th>Failed</th><th>Hours with trouble</th></tr></thead><tbody>
              {found.worst.map((w) => <tr key={w.id}><td><button className="link" aria-pressed={part === w.id} onClick={() => setPart(part === w.id ? "" : w.id)}>{name(w.id)}</button></td><td>{(w.failed ?? 0).toLocaleString()}</td><td>{w.trouble_hours}</td></tr>)}
            </tbody></table>
          )}
          {found.worst.length > 0 && <p className="quiet small-text">A part near the top may only suffer from a part it relies on.</p>}
        </section>
        <section className="card">
          <h2>Incidents in this time</h2>
          {found.incidents.length === 0 ? <p className="quiet">None were investigated.</p> : (
            <ul className="past">{found.incidents.map((i) => <li key={`${i.at}${i.headline}`}><small>{at(i.at, 7)}</small>{i.incident ? <button className="link" onClick={() => void actions.reopen(i.incident!)}>{i.headline}</button> : i.headline}</li>)}</ul>
          )}
        </section>
      </div>
    </>
  );
}

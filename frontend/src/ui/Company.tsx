import { useState } from "react";
import { type Actions, CODE, useStore } from "../store";
import type { Service, TeamUpdate, Warning } from "../types";
import { LiveSetup } from "./Live";

const SHAPES: Record<string, string> = {
  website: "Website or app", gateway: "Entrance", login: "Sign-in", search: "Search", shelf: "Product shelf", sign: "Suggestions",
  cart: "Cart", checkout: "Checkout counter", payment: "Payments", stock: "Stock room", delivery: "Delivery", message: "Messages",
  calendar: "Calendar", video: "Video", files: "Files", database: "Database", memory: "Quick memory", queue: "Waiting line",
  service: "Other service", partner: "Outside company",
};

const example = (key: boolean) => `curl -X POST ${location.protocol.startsWith("http") ? location.origin : "https://your-whydown"}/api/companies \\${key ? `
  -H "Authorization: Bearer YOUR_KEY" \\` : ""}
  -H "Content-Type: application/json" \\
  -d @monitoring.json`;

/** Three ways in, from easiest to most automatic. */
export function Bring({ actions }: { actions: Actions }) {
  const { options, busy, account } = useStore();
  const EXAMPLE = example(Boolean(account?.accounts));
  const [name, setName] = useState("");
  const [copied, setCopied] = useState(false);
  const read = async (list: FileList | null) => {
    if (!list?.length) return;
    const files = await Promise.all([...list].map(async (f) => [f.name, await f.text()] as const));
    await actions.openFiles(Object.fromEntries(files), name);
  };
  const first = options?.samples[0]?.id;
  return (
    <>
      <h1>Use your company’s data</h1>
      <p>The map is drawn from your own data, so it shows only the parts you have. Choose the way that suits you.</p>
      {actions.backend.recorded && <p className="fresh slow"><span><strong>This demo has no server.</strong> It cannot read your data. This page shows how the <a href={CODE} target="_blank" rel="noreferrer">full app</a> does it.</span></p>}
      <section>
        <h2>Upload files</h2>
        <p>The quickest start. Export the last hour from your monitoring tool as CSV files. Only <code>metrics.csv</code> is required. Add <code>normal.csv</code> from a healthy day for the best answers.</p>
        <label htmlFor="company-name">Company name<input id="company-name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} /></label>
        <label className="pick">{busy ? "Reading your files" : "Choose files"}
          <input id="files" type="file" multiple accept=".csv,.json" disabled={busy || actions.backend.recorded} onChange={(e) => { void read(e.target.files); e.target.value = ""; }} />
        </label>
        {first && !actions.backend.recorded && (
          <p className="quiet">Examples to copy: {["services", "calls", "metrics", "logs", "changes"].map((f, i) => (
            <span key={f}>{i > 0 && ", "}<a href={`/api/samples/${first}/${f}.csv`} download>{f}.csv</a></span>
          ))}</p>
        )}
      </section>
      <section>
        <h2>Send it from a program</h2>
        <p>A script can send the same information as one JSON document.{account?.accounts && " It signs in with the access key you get when you connect live monitoring below."}</p>
        <pre tabIndex={0}>{EXAMPLE}</pre>
        <button id="copy" onClick={() => { void navigator.clipboard?.writeText(EXAMPLE).then(() => setCopied(true), () => undefined); }}>
          {copied ? "Copied" : "Copy"}
        </button>
      </section>
      <section>
        <h2>Connect live monitoring</h2>
        <p>Best for everyday use. Whydown reads Prometheus and Loki directly, and an alarm can start an investigation by itself.</p>
        {account?.accounts && account.signed_in ? <LiveSetup actions={actions} /> : options?.live
          ? <button id="live" className="main" disabled={busy} onClick={() => void actions.investigateLive()}>Investigate {options.live} now</button>
          : <p className="quiet">Not connected yet. The person who runs Whydown adds one settings file. The steps are in docs/CONNECT.md.</p>}
      </section>
      <section>
        <h2>Or explore a made-up company</h2>
        <ul className="problems">
          {options?.samples.map((s) => (
            <li key={s.id}><button disabled={busy} onClick={() => void actions.openSample(s.id)}><strong>{s.company}</strong><span>{s.title}</span></button></li>
          ))}
        </ul>
      </section>
      <button id="back" onClick={actions.home}>Back to the overview</button>
    </>
  );
}

/** What will fill up soon if nothing changes. */
export function Warnings({ list }: { list: Warning[] }) {
  if (list.length === 0) return null;
  return (
    <section className="warnings">
      <h2>Coming up</h2>
      <ul className="clues">{list.slice(0, 4).map((w) => <li key={w.service + w.measure}>{w.text}</li>)}</ul>
    </section>
  );
}

export function Ready({ actions }: { actions: Actions }) {
  const { company, busy, account } = useStore();
  const [sure, setSure] = useState(false);
  if (!company) return null;
  const { services, calls, minutes } = company;
  return (
    <>
      <h1>{company.name}</h1>
      <p>This map has {services.length} parts and {calls.length} links, all taken from your data. It covers {minutes} minutes.</p>
      {calls.length === 0 && <p>No links were given, so I cannot follow a problem from part to part. Adding <code>calls.csv</code> makes answers much better.</p>}
      <Warnings list={company.outlook} />
      {company.advice.length > 0 && (
        <section>
          <h2>To get better answers</h2>
          <ul className="clues">{company.advice.map((tip) => <li key={tip}>{tip}</li>)}</ul>
        </section>
      )}
      <p className="quiet">{company.example ? "Select any part to see its measurements and messages. With your own data you can also rename parts and add team updates." : "Select any part to see its measurements, rename it, or add a team update."}</p>
      <div className="row">
        <button id="investigate" className="main" disabled={busy || account?.role === "viewer"} onClick={() => void actions.investigate()}>Find out what is wrong</button>
        <button id="other" onClick={actions.bring}>Use other data</button>
      </div>
      {account?.role !== "viewer" && !actions.backend.recorded && !company.example && !company.live && (sure
        ? <div className="row">
            <button id="really-delete" disabled={busy} onClick={() => void actions.removeCompany()}>Yes, delete it</button>
            <button onClick={() => setSure(false)}>Keep it</button>
          </div>
        : <button id="delete" className="link" onClick={() => setSure(true)}>Delete this data</button>)}
    </>
  );
}

export function EditPart({ part, actions }: { part: Service; actions: Actions }) {
  const { options, busy } = useStore();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(part.name);
  const [kind, setKind] = useState(part.kind);
  if (!open) return <button id="edit" onClick={() => setOpen(true)}>Rename or change shape</button>;
  return (
    <form className="edit" onSubmit={(e) => { e.preventDefault(); void actions.changePart({ ...part, name: name.trim() || part.name, kind }).then(() => setOpen(false)); }}>
      <label htmlFor="part-name">Name<input id="part-name" value={name} maxLength={40} onChange={(e) => setName(e.target.value)} /></label>
      <label htmlFor="part-kind">Shape
        <select id="part-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          {(options?.kinds ?? []).map((k) => <option key={k} value={k}>{SHAPES[k] ?? k}</option>)}
        </select>
      </label>
      <button id="save-part" className="main" disabled={busy}>Save</button>
    </form>
  );
}

/** For what machines cannot see: a broken conveyor belt, a van that never came. */
export function TeamUpdateForm({ part, actions }: { part: Service; actions: Actions }) {
  const busy = useStore((s) => s.busy);
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState(false);
  const [kind, setKind] = useState<TeamUpdate["kind"]>("stopped");
  const [text, setText] = useState("");
  const [by, setBy] = useState("");
  if (!open) return (
    <>
      {saved && <p role="status">Update added. It will be used in the next investigation.</p>}
      <button id="add-update" onClick={() => setOpen(true)}>Add a team update</button>
    </>
  );
  return (
    <form className="edit" onSubmit={(e) => {
      e.preventDefault();
      if (text.trim()) void actions.addUpdate({ service: part.id, kind, text: text.trim(), by: by.trim() }).then((ok) => { if (ok) { setSaved(true); setOpen(false); setText(""); } });
    }}>
      <label htmlFor="update-kind">How is work going?
        <select id="update-kind" value={kind} onChange={(e) => setKind(e.target.value as TeamUpdate["kind"])}>
          <option value="stopped">Stopped</option><option value="slowed">Slower than usual</option><option value="note">Fine, just a note</option>
        </select>
      </label>
      <label htmlFor="update-text">What happened?<input id="update-text" required maxLength={200} value={text} onChange={(e) => setText(e.target.value)} /></label>
      <label htmlFor="update-by">Your name (optional)<input id="update-by" maxLength={40} value={by} onChange={(e) => setBy(e.target.value)} /></label>
      <button id="save-update" className="main" disabled={busy}>Add update</button>
    </form>
  );
}

import { useEffect, useRef, useState } from "react";
import { type Actions, diagnosisOf, useStore } from "../store";
import type { Step } from "../types";
import { AccountPage } from "./Account";
import { Answer, Judge } from "./Answer";
import { Bring, Ready } from "./Company";
import { HistoryPage } from "./History";
import { LegalPage } from "./Legal";
import { SitePage } from "./Site";

function Choose({ actions }: { actions: Actions }) {
  const { shop, busy } = useStore();
  if (!shop) return <p className="quiet">Setting up the shop.</p>;
  const surprise = () => {
    const pick = shop.scenarios[Math.floor(Math.random() * shop.scenarios.length)];
    if (pick) void actions.start(pick);
  };
  return (
    <>
      <h1>Practise on a model shop</h1>
      <p>This is a model of an online shop. Pick a problem, and the investigator will find what caused it.</p>
      <div className="row">
        <button id="surprise" className="main" disabled={busy} onClick={surprise}>Pick one for me</button>
        <button id="bring" onClick={actions.bring}>Use your company’s data</button>
        {!actions.backend.recorded && <button id="site" onClick={() => actions.page("site")}>Check a website</button>}
      </div>
      <ul className="problems">
        {shop.scenarios.map((s) => (
          <li key={s.id}>
            <button disabled={busy} onClick={() => void actions.start(s)}>
              <strong>{s.title}</strong><span>{s.story}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function Trail({ steps }: { steps: Step[] }) {
  const end = useRef<HTMLLIElement>(null);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "nearest" }); }, [steps.length]);
  // "Checking X" is replaced by what was found there, so the list stays short.
  const shown = steps.filter((s, i) => s.kind !== "verdict" && !(s.kind === "inspect" && steps[i + 1]));
  return (
    <ol className="trail" aria-live="polite">
      {shown.map((s) => <li key={s.seq} className={s.kind} ref={end}>{s.plain}</li>)}
    </ol>
  );
}

function Watching({ actions }: { actions: Actions }) {
  const { scenario, steps, company } = useStore();
  return (
    <>
      <h1>{scenario?.title ?? (company ? `Investigating ${company.name}` : "Investigating")}</h1>
      {scenario && <p>{scenario.story}</p>}
      <Trail steps={steps} />
      <div className="row">
        <button id="skip" onClick={actions.skip}>Skip to the answer</button>
        <button id="stop" onClick={actions.reset}>Stop</button>
      </div>
    </>
  );
}

function Fixed({ actions }: { actions: Actions }) {
  const { steps, company, sample, options, busy } = useStore();
  const [applied, setApplied] = useState(false);
  const next = options?.samples.find((s) => s.id === sample)?.next;
  const fresh = async (list: FileList | null) => {
    if (!list?.length || !company) return;
    const files = Object.fromEntries(await Promise.all([...list].map(async (f) => [f.name, await f.text()] as const)));
    await actions.checkFix(() => actions.backend.files(files, company.name));
  };
  const fix = diagnosisOf(steps)?.fix;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  if (company) return (
    <>
      <h1 ref={heading} tabIndex={-1}>Fix approved</h1>
      <p><strong>{fix?.title}.</strong> {fix?.detail}</p>
      <ol className="flow">
        <li className="done"><strong>Approved</strong><span>You decided what to do.</span></li>
        <li className={applied ? "done" : "now"}><strong>Applied by your team</strong><span>Whydown never changes your systems, so a person does this.</span>
          {!applied && <button id="applied" onClick={() => setApplied(true)}>We applied it</button>}</li>
        <li className={applied ? "now" : ""}><strong>Checked</strong><span>Send fresh data, and Whydown looks whether the problem is gone.</span>
          {applied && (
            <div className="row">
              {next && <button id="next-sample" className="main" disabled={busy} onClick={() => void actions.checkFix(() => actions.backend.sample(next), next)}>Load the data from after the fix</button>}
              <label className={next ? "pick plain" : "pick"}>{busy ? "Reading your files" : "Choose files"}
                <input id="check-files" type="file" multiple accept=".csv,.json" disabled={busy} onChange={(e) => { void fresh(e.target.files); e.target.value = ""; }} />
              </label>
            </div>
          )}</li>
      </ol>
      {!company.example && <Judge actions={actions} />}
      <button id="again" onClick={actions.reset}>Back to {company.name}</button>
    </>
  );
  return (
    <>
      <h1 ref={heading} tabIndex={-1}>The shop is working again</h1>
      <p>You approved: {fix?.title.toLowerCase()}. The investigator only suggests. A person always decides.</p>
      <button id="again" className="main" onClick={actions.reset}>Try another problem</button>
    </>
  );
}

/** On these screens a problem is about one small action, so what is on screen stays. */
const KEEP = new Set(["overview", "ready", "answer", "history", "site", "account", "legal"]);

export function Panel({ actions }: { actions: Actions }) {
  const { stage, problem, shop } = useStore();
  const View = stage === "overview" || stage === "trends" || stage === "chat" ? null : { choose: Choose, bring: Bring, ready: Ready, watching: Watching, answer: Answer, fixed: Fixed, history: HistoryPage, site: SitePage, account: AccountPage, legal: LegalPage }[stage];
  return (
    <div className={`panel ${stage}`}>
      {problem && (
        <div role="alert" className="alert">
          <p>{problem}</p>
          <button onClick={() => (!shop ? void actions.load() : stage === "bring" ? actions.bring() : KEEP.has(stage) ? useStore.setState({ problem: null }) : actions.reset())}>{!shop ? "Try again" : stage === "bring" || KEEP.has(stage) ? "OK" : "Start again"}</button>
        </div>
      )}
      {View && <View actions={actions} />}
    </div>
  );
}

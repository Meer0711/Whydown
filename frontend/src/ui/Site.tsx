import { type FormEvent, useState } from "react";
import type { Actions } from "../store";
import type { SiteReport } from "../types";

/** For anyone with a website and no monitoring at all. */
export function SitePage({ actions }: { actions: Actions }) {
  const [address, setAddress] = useState("");
  const [found, setFound] = useState<SiteReport | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const check = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setProblem(""); setFound(null);
    try { setFound(await actions.backend.checkSite(address)); } catch (error) { setProblem((error as Error).message); }
    setBusy(false);
  };
  return (
    <>
      <h1>Check a website</h1>
      <p>Whydown visits the site once, like a browser would, and tells you what it finds.</p>
      <form className="edit" onSubmit={(e) => void check(e)}>
        <label htmlFor="address">Website address<input id="address" required maxLength={300} autoComplete="url" autoCapitalize="none" spellCheck={false} value={address} onChange={(e) => setAddress(e.target.value)} /></label>
        <button id="check" className="main" disabled={busy}>{busy ? "Checking" : "Check it"}</button>
      </form>
      <div aria-live="polite">
        {problem && <p role="alert">{problem}</p>}
        {found && (
          <section>
            <h2>{found.headline}</h2>
            <ul className="checks">{found.checks.map((c) => <li key={c.name} className={c.ok === false ? "bad" : "good"}><strong>{c.name}: {c.ok === false ? "problem" : "fine"}</strong><span>{c.plain}</span></li>)}</ul>
            <p className="quiet">This looks from the outside only. To find out why something is slow or broken, use your company’s data.</p>
          </section>
        )}
      </div>
      <button id="back" onClick={actions.home}>Back to the overview</button>
    </>
  );
}

import { type FormEvent, useEffect, useState } from "react";
import type { Actions } from "../store";
import { useStore } from "../store";
import type { LiveForm, LiveFound, LiveState } from "../types";

const site = () => (location.protocol.startsWith("http") ? location.origin : "https://your-whydown");
const QUERIES = [["requests", "Requests per second"], ["errors", "Failing requests, in percent"], ["latency", "Response time, in milliseconds"]] as const;

/** A company connects its own monitoring. It is tested first, and the key is never shown again. */
export function LiveSetup({ actions }: { actions: Actions }) {
  const owner = useStore((s) => s.account?.role === "owner");
  const api = actions.backend.live;
  const [now, setNow] = useState<LiveState | null>(null);
  const [found, setFound] = useState<LiveFound | null>(null);
  const [key, setKey] = useState("");
  const [said, setSaid] = useState<{ good: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => { api.read().then(setNow, (e: Error) => setSaid({ good: false, text: e.message })); }, [api]);
  const run = async (work: () => Promise<void>) => {
    setBusy(true); setSaid(null);
    try { await work(); } catch (e) { setSaid({ good: false, text: (e as Error).message }); }
    setBusy(false);
  };
  if (!now) return said ? <p role="alert">{said.text}</p> : <p className="quiet">Checking the connection.</p>;
  if (!now.possible) return <p className="quiet">Live connections are switched off on this site. You can still upload files or send data from a program.</p>;
  const send = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data = new FormData(e.currentTarget), text = (n: string) => String(data.get(n) ?? "").trim();
    const form: LiveForm = {
      name: text("live-name") || "Live system", prometheus_url: text("prometheus"), loki_url: text("loki"), token: text("token") || (now.has_token ? null : ""),
      service_label: text("label") || "service_name", notify_url: text("channel") || (now.has_channel ? null : ""),
      queries: Object.fromEntries(QUERIES.map(([q]) => [q, text(`q-${q}`)]).filter(([, v]) => v)),
    };
    void run(async () => {
      setFound(null);
      const seen = await api.test(form);
      setFound(seen);
      const saved = await api.save(form);
      setNow(saved); setKey(saved.key ?? ""); setOpen(false);
      setSaid({ good: true, text: `Connected. I found ${seen.parts} parts and ${seen.links} links between them.` });
      useStore.setState({ options: await actions.backend.options() });
    });
  };
  return (
    <div className="live">
      {said && <p role={said.good ? "status" : "alert"} className={said.good ? "checked good" : "alert"}>{said.text}</p>}
      {found && found.links === 0 && <p className="note">No links between parts were found, so answers will be weaker. Turn on the “service graph” in your OpenTelemetry collector.</p>}
      {key && (
        <div className="note">
          <label htmlFor="live-key">Your access key. Copy it now, because it is shown only once.<input id="live-key" readOnly value={key} onFocus={(e) => e.target.select()} /></label>
        </div>
      )}
      {now.connected && (
        <>
          <p><strong>{now.name}</strong> is connected to <code>{now.prometheus_url}</code>.</p>
          <div className="row">
            <button id="live" className="main" disabled={busy} onClick={() => void actions.open("live")}>Open the live view</button>
            {owner && <button onClick={() => setOpen(!open)}>{open ? "Close the settings" : "Change the connection"}</button>}
          </div>
          {owner && (
            <details>
              <summary>Let your tools start an investigation</summary>
              <p>Use your access key in your alarm system, build pipeline or script.</p>
              <pre tabIndex={0}>{`# After every update\ncurl -X POST ${site()}/api/live/changes \\\n  -H "Authorization: Bearer YOUR_KEY" -H "Content-Type: application/json" \\\n  -d '{"service": "checkout", "summary": "checkout 4.2"}'\n\n# As the webhook of your alarm system\nPOST ${site()}/api/live/alert\nAuthorization: Bearer YOUR_KEY`}</pre>
              <div className="row">
                <button disabled={busy} onClick={() => void run(async () => { setKey((await api.newKey()).key); setSaid({ good: true, text: "The old key stopped working." }); })}>Make a new key</button>
                {now.has_channel && <button disabled={busy} onClick={() => void run(async () => { const { sent } = await api.hello(); setSaid(sent ? { good: true, text: "A test message was sent." } : { good: false, text: "The message did not arrive. Check the address." }); })}>Send a test message</button>}
                <button disabled={busy} onClick={() => void run(async () => { setNow(await api.drop()); setKey(""); useStore.setState({ options: await actions.backend.options() }); })}>Disconnect</button>
              </div>
            </details>
          )}
        </>
      )}
      {!now.connected && !owner && <p className="quiet">Not connected yet. The owner of your workspace can do this.</p>}
      {owner && (!now.connected || open) && (
        <form className="edit" onSubmit={send}>
          <p className="quiet">Whydown only reads. The address must start with https:// and be reachable from the internet, so protect it with an access key.</p>
          <label htmlFor="live-name">Name<input id="live-name" name="live-name" maxLength={60} defaultValue={now.name ?? ""} placeholder="Our shop" /></label>
          <label htmlFor="prometheus">Prometheus address<input id="prometheus" name="prometheus" type="url" required maxLength={300} defaultValue={now.prometheus_url ?? ""} placeholder="https://prometheus.example.com" /></label>
          <label htmlFor="loki">Loki address, for error messages (optional)<input id="loki" name="loki" type="url" maxLength={300} defaultValue={now.loki_url ?? ""} /></label>
          <label htmlFor="token">Access key for both (optional)<input id="token" name="token" type="password" autoComplete="off" maxLength={4000} placeholder={now.has_token ? "Saved. Leave empty to keep it" : ""} /></label>
          <label htmlFor="channel">Slack or Teams webhook, for answers to alarms (optional)<input id="channel" name="channel" type="password" autoComplete="off" maxLength={1000} placeholder={now.has_channel ? "Saved. Leave empty to keep it" : ""} /></label>
          <details>
            <summary>My measurements have other names</summary>
            <p className="quiet">The usual OpenTelemetry names are used unless you change them here. Each query must return one line per service.</p>
            <label htmlFor="label">Label that names the service<input id="label" name="label" maxLength={60} pattern="[A-Za-z_][A-Za-z0-9_]*" defaultValue={now.service_label ?? "service_name"} /></label>
            {QUERIES.map(([q, name]) => <label key={q} htmlFor={`q-${q}`}>{name}<textarea id={`q-${q}`} name={`q-${q}`} rows={2} maxLength={2000} defaultValue={now.queries?.[q] ?? ""} /></label>)}
          </details>
          <button id="connect" className="main" disabled={busy}>{busy ? "Testing the connection" : "Test and connect"}</button>
        </form>
      )}
    </div>
  );
}

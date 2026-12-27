import { useCallback, useEffect, useRef, useState } from "react";
import { type Actions, healthOf, saved, useStore, CODE } from "../store";
import type { History, LongSum, Overview, PartDetails } from "../types";
import { Past } from "./Answer";
import { LineChart } from "./Chart";
import { MapView } from "./MapView";
import { type Widget, Widgets } from "./Widgets";

const ago = (at: number) => {
  const minutes = Math.round(Date.now() / 60_000 - at / 60);
  if (minutes < 0) return "";
  if (minutes < 2) return "just now";
  return minutes < 90 ? `${minutes} minutes ago` : minutes < 2880 ? `${Math.round(minutes / 60)} hours ago` : `${Math.round(minutes / 1440)} days ago`;
};

export function OverviewPage({ actions }: { actions: Actions }) {
  const { company, problem, shop } = useStore();
  return (
    <div className="overview">
      {problem && (
        <div role="alert" className="alert">
          <p>{problem}</p>
          <button onClick={() => (shop ? useStore.setState({ problem: null }) : void actions.load())}>{shop ? "OK" : "Try again"}</button>
        </div>
      )}
      {company ? <Dashboard key={company.id} actions={actions} /> : <Welcome actions={actions} />}
    </div>
  );
}

function Welcome({ actions }: { actions: Actions }) {
  const { options, busy, account } = useStore();
  const guest = account?.accounts && !account.signed_in, demo = actions.backend.recorded;
  return (
    <>
      <div className="title">
        <div><h1>Find out why a service is down</h1><p className="quiet">Whydown follows the clues from part to part, and explains the cause in plain English.{guest && " Try it with an example. You need no account for that."}</p></div>
        {demo && <div className="row"><button id="try" className="main" disabled={busy || !options?.samples[0]} onClick={() => void actions.openSample(options!.samples[0]!.id)}>Try an example</button><button onClick={() => document.getElementById("about")?.click()}>How it works</button><a className="button" href={CODE} target="_blank" rel="noreferrer">See the code</a></div>}
        {guest && <div className="row"><button id="try" className="main" disabled={busy || !options?.samples[0]} onClick={() => void actions.openSample(options!.samples[0]!.id)}>Try an example</button><button id="sign-up" onClick={actions.signUp}>{account.open ? "Create a free account" : "Sign in"}</button></div>}
      </div>
      <div className="starts">
        <section className="card">
          <h2>Use your company’s data</h2>
          {demo
            ? <><p>This is a demo with recorded examples. The full app also reads your own CSV files or live monitoring.</p><a className="button" href={CODE} target="_blank" rel="noreferrer">Get the full app</a></>
            : <><p>Upload CSV files from your monitoring, or connect it live. You get a map of your own parts.</p><button id="bring" className="main" onClick={actions.bring}>Add your data</button></>}
        </section>
        <section className="card">
          <h2>Practise on a model shop</h2>
          <p>Break a small online shop in twelve ways, and watch how the cause is found.</p>
          <button id="practice" onClick={actions.practice}>Open the practice shop</button>
        </section>
        {!actions.backend.recorded && (
          <section className="card">
            <h2>Check a website</h2>
            <p>No monitoring yet? Test any public website from the outside.</p>
            <button id="site" onClick={() => actions.page("site")}>Check a website</button>
          </section>
        )}
      </div>
      <div className="two">
        <section className="card">
          <h2>Or open an example company</h2>
          <ul className="problems">
            {options?.samples.map((s) => (
              <li key={s.id}><button disabled={busy} onClick={() => void actions.openSample(s.id)}><strong>{s.company}</strong><span>{s.title}</span></button></li>
            ))}
          </ul>
        </section>
        <Recent actions={actions} />
      </div>
    </>
  );
}

const PACES = [[30, "every 30 seconds"], [60, "every minute"], [300, "every 5 minutes"], [0, "only when I ask"]] as const;
const OLD_SECONDS = 3600;

/** Keeps a live system's numbers fresh. It waits for each answer, and rests while nobody is looking. */
function useFresh(actions: Actions) {
  const { id, live } = useStore((s) => s.company)!;
  const [found, setFound] = useState<Overview | null>(null);
  const [failed, setFailed] = useState("");
  const [at, setAt] = useState(0);
  const [loading, setLoading] = useState(false);
  const [pace, setPace] = useState(() => { const kept = saved.get("pace"); return kept === null ? 60 : Number(kept); });
  const running = useRef(false);
  const renew = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    setLoading(true);
    try {
      const fresh = await actions.renew();
      if (fresh) { setFound(fresh); setAt(Date.now()); setFailed(""); }
    } catch (e) { setFailed((e as Error).message); }
    running.current = false;
    setLoading(false);
  }, [actions]);
  useEffect(() => {
    let mine = true;
    actions.backend.overview(id).then((o) => { if (mine) { setFound(o); setAt(Date.now()); } }, (e: Error) => { if (mine) setFailed(e.message); });
    return () => { mine = false; };
  }, [actions, id]);
  useEffect(() => {
    if (!live || !pace) return;
    const look = () => { if (document.visibilityState === "visible") void renew(); };
    const timer = setInterval(look, pace * 1000);
    document.addEventListener("visibilitychange", look);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", look); };
  }, [live, pace, renew]);
  return { found, failed, at, loading, renew, pace, setPace: (p: number) => { saved.set("pace", String(p)); setPace(p); } };
}

function Freshness({ at, failed, loading, renew, pace, setPace }: Omit<ReturnType<typeof useFresh>, "found">) {
  const company = useStore((s) => s.company)!;
  const [, tick] = useState(0);
  useEffect(() => { const timer = setInterval(() => tick((n) => n + 1), 10_000); return () => clearInterval(timer); }, []);
  if (company.live) {
    const seconds = Math.round((Date.now() - at) / 1000), late = at > 0 && pace > 0 && seconds > pace * 2 + 20;
    const when = seconds < 20 ? "just now" : seconds < 90 ? `${seconds} seconds ago` : `${Math.round(seconds / 60)} minutes ago`;
    return (
      <div className={`fresh ${failed || late ? "bad" : "good"}`}>
        <span role="status"><strong>{failed ? "Connection lost" : late ? "Waiting for new data" : "Live"}</strong> {at > 0 && `Updated ${when}.`} {failed}</span>
        <label>Refresh <select id="pace" value={pace} onChange={(e) => setPace(Number(e.target.value))}>{PACES.map(([v, name]) => <option key={v} value={v}>{name}</option>)}</select></label>
        <button id="renew" className="small" disabled={loading} onClick={() => void renew()}>{loading ? "Refreshing" : "Refresh now"}</button>
      </div>
    );
  }
  const old = Date.now() / 1000 - company.ended_at > OLD_SECONDS;
  return <div className={`fresh ${old ? "slow" : ""}`}><span><strong>Saved data</strong> {old ? "This picture is not recent and does not update by itself. Newer trouble does not show here." : "This picture does not update by itself."}</span></div>;
}

const MEASURES: Record<string, string> = { errors: "Requests that fail", latency: "Response time", requests: "Requests" };

/** Choose what to look at: all customers or one part, which measurement, and how far back. */
function Chart({ actions, found }: { actions: Actions; found: Overview | null }) {
  const { id, services, minutes, knows_normal } = useStore((s) => s.company)!;
  const [part, setPart] = useState("");
  const [measure, setMeasure] = useState("errors");
  const [back, setBack] = useState(0);
  const [asTable, setAsTable] = useState(false);
  const [details, setDetails] = useState<PartDetails | null>(null);
  useEffect(() => {
    let mine = true;
    setDetails(null);
    if (part) actions.backend.part({ incident: null, company: id }, part).then((d) => { if (mine) setDetails(d); }, () => { if (mine) setDetails({ measures: [], logs: [], changes: [], needs: [], needed_by: [] }); });
    return () => { mine = false; };
  }, [actions, id, part, found]);
  const of = (sid: string) => services.find((s) => s.id === sid)?.name ?? sid;
  const chosen = part ? details?.measures.find((m) => m.name === measure) : undefined;
  const all = part
    ? { minutes: chosen?.values.map((_, i) => Math.round((i * chosen.step_seconds) / 6) / 10) ?? [], values: chosen?.values ?? [], unit: chosen?.unit ?? "%", normal: chosen?.normal ?? null }
    : { minutes: found?.chart.minutes ?? [], values: found?.chart.failing ?? [], unit: "%", normal: null };
  const from = back ? Math.max(0, (all.minutes.at(-1) ?? 0) - back) : 0, start = Math.max(0, all.minutes.findIndex((m) => m >= from));
  const shown = { minutes: all.minutes.slice(start).map((m) => Math.round((m - from) * 10) / 10), values: all.values.slice(start) };
  const events = found?.events.filter((e) => (!part || e.service === part) && e.minute >= from).map((e) => ({ ...e, minute: e.minute - from })) ?? [];
  const title = part ? `${MEASURES[measure]}, ${of(part)}` : "Customer requests that fail";
  return (
    <section className="card" id="trends">
      <div className="head"><h2>{title}</h2>{shown.minutes.length > 0 && <button className="link" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>{asTable ? "Show as chart" : "Show as table"}</button>}</div>
      <div className="filters">
        <select id="chart-part" aria-label="Part" value={part} onChange={(e) => setPart(e.target.value)}><option value="">All customers</option>{services.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        {part && <select id="chart-measure" aria-label="Measurement" value={measure} onChange={(e) => setMeasure(e.target.value)}>{Object.entries(MEASURES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}
        {minutes > 12 && <select id="chart-back" aria-label="How far back" value={back} onChange={(e) => setBack(Number(e.target.value))}><option value={0}>All {minutes} minutes</option>{[30, 10].filter((m) => m < minutes).map((m) => <option key={m} value={m}>Last {m} minutes</option>)}</select>}
      </div>
      {(part ? !details : !found) ? <div className="skeleton" /> : shown.minutes.length === 0 ? <p className="quiet">{part ? `${of(part)} sends no such measurement.` : "Add the measurements “requests” and “errors” to see this."}</p> : asTable ? (
        <div className="scroll" tabIndex={0} role="region" aria-label={`${title} as a table`}><table><thead><tr><th>Minute</th><th>{part ? MEASURES[measure] : "Failing"}</th></tr></thead><tbody>
          {shown.minutes.map((m, i) => <tr key={m}><td>{m}</td><td>{shown.values[i] === null ? "no reading" : `${shown.values[i]}${all.unit === "%" ? "%" : ` ${all.unit}`}`}</td></tr>)}
        </tbody></table></div>
      ) : (
        <>
          <LineChart minutes={shown.minutes} values={shown.values} unit={all.unit} label={title} normal={all.normal} marks={events} height={210} />
          {events.length > 0 && <p className="quiet small-text">Upright lines are changes: {events.slice(0, 3).map((e) => `minute ${Math.round(e.minute)}, ${of(e.service)}`).join("; ")}{events.length > 3 && ` and ${events.length - 3} more`}.</p>}
          {all.normal !== null && <p className="quiet small-text">The dashed line is {knows_normal ? "normal for this part" : "the start of this data, taken as normal"}.</p>}
        </>
      )}
    </section>
  );
}

function Dashboard({ actions }: { actions: Actions }) {
  const { company, busy, account, viewAs } = useStore();
  const fresh = useFresh(actions);
  const { found } = fresh;
  const [arranging, setArranging] = useState(false);
  const { name, minutes, ended_at, services, outlook, advice } = company!;
  const of = (sid: string) => services.find((s) => s.id === sid)?.name ?? sid;
  const bad = found?.states.filter((s) => s.health === "failing" || s.health === "slow") ?? [];
  const tight = found?.states.filter((s) => s.health === "strained") ?? [];
  const unseen = found?.states.filter((s) => s.health === "no_data" && !services.find((x) => x.id === s.service)?.external) ?? [];
  const silent = found?.states.filter((s) => healthOf(s) === "no_data").length ?? 0;
  const cost = found?.impact;
  const over = cost && bad.length === 0 && cost.ended_minute !== null;
  const works = cost && cost.requests > 0 ? 100 * (1 - cost.share) : null;
  const headline = !found ? "Reading your data" : bad.length > 0 ? `${bad.length} ${bad.length === 1 ? "part is" : "parts are"} in trouble` : tight.length > 0 ? `${tight.length} ${tight.length === 1 ? "part needs" : "parts need"} attention`
    : unseen.length > 0 ? "No trouble seen, but some parts send no data" : over ? "Working now, after trouble earlier" : "Everything measured is working";
  const tone = bad.length > 0 ? "bad" : tight.length + unseen.length > 0 || over ? "slow" : "good";
  const viewer = account?.role === "viewer";
  const look = <button id="investigate" className="main" disabled={busy || viewer} onClick={() => void actions.investigate()}>Find out what is wrong</button>;
  const widgets: Widget[] = [
    ...(viewAs === "business" && cost ? [{ id: "business", name: "Customers", size: 3 as const, view: (
        <section className="card" id="business">
          <h2>What it means for customers</h2>
          <p>{cost.failed ? `${cost.at_least ? "More than" : "About"} ${cost.failed.toLocaleString()} customer requests failed, which is ${(100 * cost.share).toFixed(1)}% of all requests in these ${minutes} minutes. It lasted ${cost.lasted_minutes < 1 ? "less than a minute" : `about ${Math.round(cost.lasted_minutes)} minutes`}${cost.ended_minute === null ? " and is still going on" : ""}.` : "No customer request failed in this data."}</p>
          {cost.failed > 0 && <p className="quiet">These are measured numbers. Investigate, then open the Impact tab to estimate the money involved.</p>}
        </section>
    ) }] : []),
    { id: "chart", name: "Chart", size: 2, view: <Chart key={company!.id} actions={actions} found={found} /> },
    { id: "attention", name: "Needs attention", size: 1, view: (
        <section className="card">
          <h2>Needs attention</h2>
          <ul className="attention">
            {bad.length > 0 && <li className="bad"><strong>Failing or slow now</strong><span>{bad.slice(0, 4).map((s) => of(s.service)).join(", ")}{bad.length > 4 && ` and ${bad.length - 4} more`}</span></li>}
            {over && <li className="slow"><strong>There was trouble earlier</strong><span>Minute {Math.round(cost.started_minute ?? 0)} to {Math.round(cost.ended_minute ?? 0)}. Investigate to learn what it was.</span></li>}
            {tight.length > 0 && <li className="slow"><strong>Nearly full, or reported by a team</strong><span>{tight.slice(0, 4).map((s) => of(s.service)).join(", ")}</span></li>}
            {unseen.length > 0 && <li className="unknown"><strong>No current data</strong><span>{unseen.slice(0, 4).map((s) => of(s.service)).join(", ")}. A problem can hide there.</span></li>}
            {outlook.slice(0, 3).map((w) => <li key={w.service + w.measure} className="slow"><strong>Coming up</strong><span>{w.text}</span></li>)}
            {advice.slice(0, 2).map((a) => <li key={a} className="unknown"><strong>For better answers</strong><span>{a}</span></li>)}
            {found && bad.length + tight.length + unseen.length + outlook.length + advice.length === 0 && !over && <li className="good"><strong>Nothing right now</strong></li>}
          </ul>
        </section>
    ) },
    { id: "map", name: "Map", size: 2, view: (
        <section className="card flush">
          <div className="head"><h2>Map</h2><button id="open-map" className="link" onClick={actions.map}>Open the map</button></div>
          <div className="preview"><MapView actions={actions} states={found?.states ?? []} /></div>
        </section>
    ) },
    { id: "recent", name: "Recent investigations", size: 1, view: <Recent actions={actions} /> },
    { id: "month", name: "Last 30 days", size: 3, view: <Month key={`m${company!.id}`} actions={actions} /> },
  ];
  return (
    <>
      <div className="title">
        <div>
          <h1>{name}</h1>
          <p className="quiet">{minutes} minutes of data, until {new Date(ended_at * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}{ago(ended_at) && ` (${ago(ended_at)})`}</p>
        </div>
        <div className="row">{look}{!company!.live && <button id="newer" onClick={actions.bring}>{company!.example ? "Use your own data" : "Add newer data"}</button>}<button id="arrange" aria-pressed={arranging} onClick={() => setArranging(!arranging)}>Arrange</button></div>
      </div>
      <Freshness {...fresh} />
      {fresh.failed && !company!.live && <p role="alert" className="alert">{fresh.failed}</p>}
      <ul className="kpis" aria-label="Key numbers" aria-busy={!found}>
        <li className={`card ${found ? tone : ""}`}><h2>Status</h2><strong className="words">{headline}</strong>{bad.length + tight.length > 0 && <button id="kpi-status" className="link" onClick={() => actions.list("trouble")}>See which</button>}</li>
        <li className="card"><h2>Requests that worked</h2><strong>{works === null ? "No data" : `${works >= 99.95 ? "100" : works.toFixed(1)}%`}</strong><span>in these {minutes} minutes</span></li>
        <li className="card"><h2>Failed requests</h2><strong>{cost ? `${cost.at_least && cost.failed ? "Over " : ""}${cost.failed.toLocaleString()}` : "–"}</strong><span>{cost?.failed ? `of ${cost.requests.toLocaleString()} from customers` : "from customers"}</span></li>
        <li className="card"><h2>Parts</h2><strong>{services.length}</strong><span>{!found ? "" : silent ? `${services.length - silent} measured, ${silent} without health data` : "all measured"}</span><button id="kpi-parts" className="link" onClick={() => actions.list("all")}>See all</button></li>
      </ul>
      <Widgets all={widgets} actions={actions} arranging={arranging} onDone={() => setArranging(false)} />
    </>
  );
}

/** The long view in one line, once there is one. */
function Month({ actions }: { actions: Actions }) {
  const id = useStore((s) => s.company?.id ?? "");
  const [sum, setSum] = useState<LongSum | null>(null);
  useEffect(() => { let mine = true; actions.backend.trends(id, 30, "").then((t) => { if (mine) setSum(t.total); }, () => undefined); return () => { mine = false; }; }, [actions, id]);
  const has = sum && sum.measured_hours > 0 && sum.share !== null;
  return (
    <section className="card">
      <div className="head"><h2>Last 30 days</h2><button id="open-trends" className="link" onClick={() => actions.page("trends")}>Open the charts</button></div>
      <p>{has ? `${(100 * (1 - sum.share!)).toFixed(2)}% of customer requests worked, and ${sum.trouble_hours} ${sum.trouble_hours === 1 ? "hour" : "hours"} had trouble. Based on ${sum.measured_hours} measured ${sum.measured_hours === 1 ? "hour" : "hours"}.` : <span className="quiet">No history yet. Connect live monitoring, or upload data regularly.</span>}</p>
    </section>
  );
}

function Recent({ actions }: { actions: Actions }) {
  const [found, setFound] = useState<History | null>(null);
  useEffect(() => { actions.backend.history().then(setFound, () => undefined); }, [actions]);
  return (
    <section className="card">
      <div className="head"><h2>Recent investigations</h2>{found && found.past.length > 5 && <button className="link" onClick={() => actions.page("history")}>See all</button>}</div>
      {found?.past.length === 0 && <p className="quiet">None yet. They will show up here.</p>}
      <ul className="past">{found?.past.slice(0, 5).map((m) => <li key={m.incident}><small>{m.place || "Practice shop"}</small><Past memory={m} actions={actions} /></li>)}</ul>
    </section>
  );
}

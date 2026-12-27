import { create } from "zustand";
import type { Backend } from "./api";
import type {
  Account, Company, Diagnosis, Evidence, Health, Insight, JoinForm, Memory, Options, Outcome, Reply, SavedSet, Scenario, Service, ServiceState, Shop, Started, Step, TeamUpdate,
} from "./types";

/** Where the full app lives. The demo points there. */
export const CODE = "https://github.com/Meer0711/Whydown";

export type Stage = "overview" | "choose" | "bring" | "ready" | "watching" | "answer" | "fixed" | "history" | "site" | "account" | "legal" | "trends" | "chat";
/** Who is looking: the same facts, with different things first. */
export type ViewAs = "simple" | "business" | "engineer";
export type Entry = { purpose: "join" | "start" | "confirm" | "reset"; token: string };

interface State {
  stage: Stage;
  shop: Shop | null;
  options: Options | null;
  company: Company | null; // null means the practice shop
  scenario: Scenario | null;
  incident: string | null;
  sample: string | null; // which made-up company this is, if any
  check: Check | null; // the problem whose fix is being checked
  viewAs: ViewAs;
  technical: boolean; // show the engineer's details everywhere
  listed: "all" | "trouble" | null; // open the map as a list, perhaps filtered
  sets: SavedSet[]; // this workspace's saved data
  past: Memory[]; // recent answers, for the alerts
  entry: Entry | null; // from a link in an email or an invitation
  newcomer: boolean; // pressed "Create a free account"
  account: Account | null;
  insight: Insight | null;
  moment: number | null; // the point in the replay; null means now
  talk: { question: string; reply: Reply }[];
  health: Record<string, Health>;
  steps: Step[];
  selected: string | null;
  problem: string | null;
  busy: boolean;
}

/** What was wrong before the fix. The next investigation is compared with it. */
export interface Check { incident: string | null; headline: string; service: string | null; cause: string }
/** Is the earlier problem gone, and is it safe to call it done? A different problem now, or missing data, is not done. */
export const compared = (d: Diagnosis, check: Check) => {
  const same = d.service === check.service && d.cause === check.cause, over = d.ended_minute !== null;
  return { same, gone: !same || over, done: same ? over : d.cause === "healthy" && d.strength === "strong" };
};

/** Small conveniences for this browser. Private windows may refuse them, and nothing depends on them. */
export const saved = {
  get(key: string) { try { return localStorage.getItem(`whydown-${key}`); } catch { return null; } },
  set(key: string, value: string) { try { localStorage.setItem(`whydown-${key}`, value); } catch { /* not kept */ } },
};
export interface Recent { id: string; name: string }
export const recents = (): Recent[] => { try { return JSON.parse(saved.get("companies") ?? "[]") as Recent[]; } catch { return []; } };
const forget = (id: string) => saved.set("companies", JSON.stringify(recents().filter((r) => r.id !== id)));

const viewNow = (): ViewAs => { const v = saved.get("view"); return v === "business" || v === "engineer" ? v : "simple"; };
/** Parts that send nothing useful look like any other part, so they are named here once, for every screen. */
export const healthOf = (s: ServiceState): Health => (s.unsure ? "no_data" : s.health);

const EMPTY = { scenario: null, incident: null, health: {}, steps: [], selected: null, problem: null, busy: false, insight: null, moment: null, talk: [] };
export const useStore = create<State>(() => ({
  stage: "overview", shop: null, options: null, company: null, sample: null, check: null, viewAs: viewNow(), technical: viewNow() === "engineer", listed: null, sets: [], past: [], entry: null, newcomer: false, account: null, ...EMPTY,
}));

/** How long each kind of step stays on screen, so people can read along. The server is far faster. */
export const PACE: Record<Step["kind"], number> = {
  look: 2600, inspect: 900, found: 2100, cleared: 1000, verdict: 0, error: 0,
};

/** Connects the screen to a backend. Holds the only timers in the app. */
export function createActions(backend: Backend) {
  let waiting: Step[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  let hurry = false; // the person asked for the answer, so nothing is played slowly any more
  let stop = () => undefined as void;
  let run = 0;
  const set = useStore.setState;
  const fail = (error: unknown) =>
    set({ problem: error instanceof Error ? error.message : "Something went wrong. Try again.", busy: false });

  function show(step: Step) {
    set((s) => ({
      steps: [...s.steps, step],
      stage: step.kind === "verdict" ? "answer" : s.stage,
      problem: step.kind === "error" ? step.plain : s.problem,
    }));
    if (step.kind === "verdict") { void look(); void close(); }
  }
  /** The answer never waits for its extras, and stands on its own if they fail. */
  async function look() {
    const { incident } = useStore.getState(), mine = run;
    if (!incident) return;
    try {
      const insight = await backend.insight(incident);
      if (mine === run) set({ insight });
    } catch { /* the tabs that need it say so */ }
  }
  /** Once fresh data shows that a fix worked, nobody has to close the old incident by hand. */
  async function close() {
    const { check, steps } = useStore.getState(), d = diagnosisOf(steps);
    if (!d || !check?.incident || backend.recorded || !compared(d, check).done) return;
    try { await backend.follow_up(check.incident, "done"); } catch { return; /* guests have nothing to close */ }
    void refreshSets();
  }
  function play() {
    const next = waiting.shift();
    if (!next) { timer = undefined; return; }
    show(next);
    timer = setTimeout(play, PACE[next.kind]);
  }
  function halt() {
    run += 1;
    stop();
    clearTimeout(timer);
    timer = undefined;
    waiting = [];
  }

  /** Starts or reopens an investigation, whatever it is about, and plays its steps. */
  async function begin(
    open: () => Promise<{ incident: Started; company: Company | null }>, scenario: Scenario | null = null, quick = false,
  ) {
    halt();
    hurry = quick;
    const mine = run;
    set({ ...EMPTY, scenario, busy: true });
    try {
      const { incident, company } = await open();
      if (mine !== run) return; // the person already picked something else
      set({
        stage: "watching", incident: incident.id, busy: false, company,
        health: Object.fromEntries(incident.states.map((s) => [s.service, healthOf(s)])),
      });
      if (!backend.recorded) link(`#incident-${incident.id}`);
      stop = backend.follow(
        incident.id,
        (step) => {
          // Step 1 again means another worker took over and started from the beginning.
          if (step.seq === 1 && useStore.getState().steps.length + waiting.length > 0) {
            waiting = [];
            set({ steps: [], stage: "watching" });
          }
          waiting.push(step);
          if (hurry) show(waiting.shift()!);
          else if (timer === undefined) play();
        },
        () => {
          const { steps } = useStore.getState();
          if (![...steps, ...waiting].some((s) => s.kind === "verdict" || s.kind === "error"))
            fail(new Error("The connection was lost. Go back and try again."));
        },
      );
    } catch (error) { if (mine === run) fail(error); }
  }

  async function take(load: () => Promise<Company>, sample: string | null = null) {
    halt();
    const mine = run;
    set({ problem: null, busy: true });
    try {
      const company = await load();
      if (mine !== run) return false;
      set({ ...EMPTY, company, sample, stage: "overview", listed: null });
      void refreshSets();
      saved.set("companies", JSON.stringify([{ id: company.id, name: company.name }, ...recents().filter((r) => r.id !== company.id)].slice(0, 5)));
      return true;
    } catch (error) { if (mine === run) fail(error); return false; }
  }

  /** Quietly keeps the lists in the menu and the alerts fresh. Nothing depends on them. */
  async function refreshSets() {
    const { account } = useStore.getState();
    if (backend.recorded || (account?.accounts && !account.signed_in)) { set({ sets: [], past: [] }); return; }
    const [sets, history] = await Promise.allSettled([account?.accounts ? backend.saved() : Promise.resolve([]), backend.history()]);
    if (sets.status === "fulfilled") set({ sets: sets.value });
    if (history.status === "fulfilled") set({ past: history.value.past });
  }
  const page = (stage: Stage) => { halt(); set({ newcomer: false }); link(stage === "legal" ? "#privacy" : ""); set({ ...EMPTY, stage, listed: null }); };
  /** The map shows how each part is doing, also before anyone investigates. */
  async function colour() {
    const { company } = useStore.getState(), mine = run;
    if (!company) return;
    try {
      const { states } = await backend.overview(company.id);
      if (mine === run && useStore.getState().stage === "ready") set({ health: Object.fromEntries(states.map((s) => [s.service, healthOf(s)])) });
    } catch { /* the map still works without colours */ }
  }
  const reopen = (id: string, quick: boolean) => begin(async () => {
    const incident = await backend.incident(id);
    return { incident, company: incident.company ? await backend.company(incident.company) : null };
  }, null, quick);
  async function enter(sign: () => Promise<Account>) {
    const mine = run;
    set({ busy: true, problem: null });
    try {
      const account = await sign();
      const known = account.signed_in || account.check_email ? account : { ...(await backend.account.me()) };
      const { company } = useStore.getState();
      set({ account: account.check_email ? { ...useStore.getState().account!, check_email: true } : known, entry: null, options: await backend.options(), busy: false });
      if (!account.signed_in && !account.check_email && company && !company.example) set({ company: null, sample: null });
      void refreshSets();
      if (mine === run) { link(""); set({ stage: account.signed_in ? "overview" : "account" }); }
    } catch (error) { fail(error); }
  }

  return {
    backend,
    async load() {
      set({ problem: null });
      try {
        const [shop, options, account] = await Promise.all([backend.shop(), backend.options(), backend.account.me()]);
        set({ shop, options, account });
      } catch (error) { fail(error); return; }
      const linked = /^#incident-([0-9a-f]{32})$/.exec(location.hash)?.[1];
      const entry = /^#(join|start|confirm|reset)-([\w-]+)$/.exec(location.hash);
      void refreshSets();
      if (location.hash === "#privacy") set({ stage: "legal" });
      else if (entry) {
        set({ entry: { purpose: entry[1] as Entry["purpose"], token: entry[2]! }, stage: "account" });
        if (entry[1] === "confirm") await enter(() => backend.account.confirm(entry[2]!));
      }
      else if (linked && !backend.recorded) await reopen(linked, false);
      else if (!backend.recorded && recents()[0] && !(useStore.getState().account?.accounts && !useStore.getState().account?.signed_in)) {
        const { id } = recents()[0]!; // carry on where this browser left off
        try { set({ company: await backend.company(id) }); } catch { forget(id); }
      }
    },
    start(scenario: Scenario) {
      set({ scenario, company: null, sample: null, check: null });
      return begin(async () => ({ incident: await backend.start(scenario.id), company: null }), scenario);
    },
    /** Company data belongs to a workspace, so with accounts turned on people sign in first. */
    bring() {
      const { account } = useStore.getState();
      page(account?.accounts && !account.signed_in ? "account" : "bring");
    },
    page,
    /** The map: of this company, or of the practice shop. */
    map() { page(useStore.getState().company ? "ready" : "choose"); void colour(); },
    practice() { page("choose"); set({ company: null, sample: null, check: null }); },
    open(id: string) { return take(() => backend.company(id)); },
    viewAs(viewAs: ViewAs) { saved.set("view", viewAs); set({ viewAs, technical: viewAs === "engineer" }); },
    /** The map as a list, so a number on the overview leads to the parts behind it. */
    list(listed: "all" | "trouble") { page("ready"); set({ listed }); void colour(); },
    refreshSets,
    /** The newest picture of a live system. Keeps the screen as it is while loading. */
    async renew() {
      const { company } = useStore.getState();
      if (!company) return null;
      const [fresh, overview] = await Promise.all([backend.company(company.id), backend.overview(company.id)]);
      if (useStore.getState().company?.id !== company.id) return null;
      if (company.live) set({ company: fresh });
      return overview;
    },
    /** After the fix: fresh data for the same company, looked at straight away and compared. */
    async checkFix(load: () => Promise<Company>, sample: string | null = null) {
      const { steps, incident } = useStore.getState(), d = diagnosisOf(steps);
      if (!d || !(await take(load, sample))) return;
      set({ check: { incident, headline: d.headline, service: d.service, cause: d.cause } });
      const { company } = useStore.getState();
      if (company) await begin(async () => ({ incident: await backend.startCompany(company.id), company }));
    },
    reopen: (id: string) => reopen(id, true),
    login: (email: string, password: string) => enter(() => backend.account.login(email, password)),
    join: (form: JoinForm) => enter(() => backend.account.join(form)),
    logout: () => enter(() => backend.account.logout()),
    choosePassword: (token: string, password: string) => enter(() => backend.account.reset(token, password)),
    erase: (password: string) => enter(async () => { const gone = await backend.account.erase(password); saved.set("companies", "[]"); return gone; }),
    endDevices: () => enter(() => backend.account.endDevices()),
    signUp() { page("account"); set({ entry: null, newcomer: true }); set((s) => ({ account: s.account ? { ...s.account, check_email: false } : null })); },
    replay(moment: number | null) { set({ moment }); },
    async ask(question: string) {
      const { incident } = useStore.getState(), mine = run;
      if (!incident) return;
      set({ busy: true, problem: null });
      try {
        const reply = await backend.ask(incident, question);
        if (mine === run) set((s) => ({ talk: [...s.talk, { question, reply }], busy: false }));
      } catch (error) { if (mine === run) fail(error); }
    },
    async judge(outcome: Outcome) {
      const { incident, insight } = useStore.getState();
      if (!incident || !insight) return;
      set({ busy: true, problem: null });
      try { set({ insight: { ...insight, outcome: await backend.judge(incident, outcome) }, busy: false }); } catch (error) { fail(error); }
    },
    async removeCompany() {
      const { company } = useStore.getState();
      if (!company) return;
      set({ busy: true, problem: null });
      try { await backend.removeCompany(company.id); forget(company.id); page("bring"); set({ company: null, sample: null }); void refreshSets(); } catch (error) { fail(error); }
    },
    openSample(id: string) { set({ check: null }); return take(() => backend.sample(id), id); },
    openFiles(files: Record<string, string>, name: string) { set({ check: null }); return take(() => backend.files(files, name)); },
    async changePart(part: Service) {
      const { company } = useStore.getState();
      if (!company) return;
      set({ busy: true, problem: null });
      try { set({ company: await backend.changePart(company, part), busy: false }); } catch (error) { fail(error); }
    },
    /** True when it was saved, so the form knows whether to close. */
    async addUpdate(update: TeamUpdate) {
      const { company } = useStore.getState();
      if (!company) return false;
      set({ busy: true, problem: null });
      try {
        const changed = await backend.addUpdate(company, update);
        halt();
        set({ ...EMPTY, company: changed, stage: "ready", selected: update.service });
        void colour();
        return true;
      } catch (error) { fail(error); return false; }
    },
    investigate() {
      set({ check: null });
      const { company } = useStore.getState();
      if (company?.live) return this.investigateLive();
      return company ? begin(async () => ({ incident: await backend.startCompany(company.id), company })) : Promise.resolve();
    },
    investigateLive() {
      return begin(async () => {
        const incident = await backend.startLive();
        return { incident, company: await backend.company(incident.company) };
      });
    },
    skip() {
      hurry = true;
      clearTimeout(timer);
      timer = undefined;
      for (const step of waiting.splice(0)) show(step);
    },
    async approve() {
      const { incident } = useStore.getState();
      if (!incident) return;
      set({ busy: true, problem: null });
      try { await backend.approve(incident); set((s) => ({ stage: "fixed", health: s.company ? s.health : {}, selected: null, busy: false })); }
      catch (error) { fail(error); }
    },
    /** Back to the start of the same subject: this company, or the practice shop. */
    reset() { halt(); link(""); set((s) => ({ ...EMPTY, stage: s.company ? "ready" : "choose" })); void colour(); },
    home() { page("overview"); },
    select(id: string | null) { set({ selected: id }); },
  };
}
/** Lets people reload the page or share the investigation they are looking at. */
const link = (hash: string) => history.replaceState(null, "", hash || location.pathname + location.search);

export type Actions = ReturnType<typeof createActions>;

export const diagnosisOf = (steps: Step[]) => steps.findLast((s) => s.diagnosis)?.diagnosis ?? null;
export const evidenceOf = (steps: Step[]): Evidence[] => steps.flatMap((s) => s.evidence);
export const lookingAt = (steps: Step[]) => steps.findLast((s) => s.service)?.service ?? null;

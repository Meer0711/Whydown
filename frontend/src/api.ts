import type {
  AboutSite, Account, Activity, ChatStart, Company, Device, Feedback, Follow, GivenFeedback, History, Insight, JoinForm, LiveForm, LiveFound, LiveState, Memory, Options, Outcome, Overview, PartDetails, Person, Reply, Role, SavedSet, Service, Shop, SiteReport,
  Started, Step, TeamUpdate, Trends, Turn, WidgetPlace,
} from "./types";

/** Everything the screen needs from the outside. The live server and the demo both implement it. */
export interface Backend {
  readonly recorded: boolean;
  shop(): Promise<Shop>;
  start(scenario: string): Promise<Started>;
  /** Calls `onStep` in order, then `onEnd`. Returns a function that stops listening. */
  follow(id: string, onStep: (s: Step) => void, onEnd: () => void): () => void;
  approve(id: string): Promise<void>;

  options(): Promise<Options>;
  sample(id: string): Promise<Company>;
  files(files: Record<string, string>, name: string): Promise<Company>;
  company(id: string): Promise<Company>;
  changePart(company: Company, part: Service): Promise<Company>;
  addUpdate(company: Company, update: TeamUpdate): Promise<Company>;
  startCompany(id: string): Promise<Started>;
  startLive(): Promise<Started & { company: string }>;
  incident(id: string): Promise<Started & { company: string | null }>;
  removeCompany(id: string): Promise<void>;
  overview(company: string): Promise<Overview>;
  /** The details of one part, as an investigation saw it or as the company data shows it. */
  part(from: { incident: string | null; company: string | null }, part: string): Promise<PartDetails>;

  insight(id: string): Promise<Insight>;
  ask(id: string, question: string): Promise<Reply>;
  judge(id: string, outcome: Outcome): Promise<Memory>;
  report(id: string, kind: "html" | "md" | "csv"): Promise<string>;
  history(): Promise<History>;
  follow_up(id: string, state: Follow, owner?: string): Promise<Memory>;
  saved(): Promise<SavedSet[]>;
  about(): Promise<AboutSite>;
  feedback(said: Feedback): Promise<unknown>;
  readFeedback(): Promise<GivenFeedback[]>;
  live: LiveApi;
  trends(company: string, days: number, part: string): Promise<Trends>;
  trendsExample(days: number, part: string): Promise<Trends>;
  layout(): Promise<WidgetPlace[] | null>;
  saveLayout(widgets: WidgetPlace[]): Promise<unknown>;
  chat: ChatApi;
  checkSite(address: string): Promise<SiteReport>;
  account: AccountApi;
}

export interface ChatApi {
  start(company: string): Promise<ChatStart>;
  ask(body: { question: string; company: string | null; chat: string | null }): Promise<{ chat: string | null; turn: Turn }>;
  read(id: string): Promise<Turn[]>;
  drop(id: string): Promise<void>;
}

export interface LiveApi {
  read(): Promise<LiveState>;
  test(form: LiveForm): Promise<LiveFound>;
  save(form: LiveForm): Promise<LiveState>;
  newKey(): Promise<{ key: string }>;
  hello(): Promise<{ sent: boolean }>;
  drop(): Promise<LiveState>;
}

export interface AccountApi {
  confirm(token: string): Promise<Account>;
  forgot(email: string): Promise<{ status: string }>;
  reset(token: string, password: string): Promise<Account>;
  devices(): Promise<Device[]>;
  endDevices(): Promise<Account>;
  erase(password: string): Promise<Account>;
  me(): Promise<Account>;
  login(email: string, password: string): Promise<Account>;
  join(form: JoinForm): Promise<Account>;
  logout(): Promise<Account>;
  changePassword(old: string, fresh: string): Promise<Account>;
  people(): Promise<Person[]>;
  invite(role: Role): Promise<{ link: string }>;
  setRole(id: string, role: Role): Promise<Person[]>;
  remove(id: string): Promise<Person[]>;
  activity(): Promise<Activity[]>;
}

async function reach(path: string, init?: RequestInit): Promise<Response> {
  let reply: Response;
  try {
    reply = await fetch(path, init);
  } catch {
    throw new Error("Cannot reach the server. Check that it is running, then try again.");
  }
  if (!reply.ok) {
    const body = (await reply.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : "The server could not do that. Try again.");
  }
  return reply;
}

const request = async <T,>(path: string, init?: RequestInit) => (await (await reach(path, init)).json()) as T;

const send = <T,>(method: string, path: string, body: unknown) =>
  request<T>(path, {
    method, headers: { "Content-Type": "application/json", "Idempotency-Key": newKey() }, body: JSON.stringify(body),
  });

const RETRIES = 6;

/** randomUUID only exists on secure pages, so a phone opening http://192.168.x.x needs another way. */
const newKey = () => Array.from(crypto.getRandomValues(new Uint32Array(4)), (n) => n.toString(16)).join("-");

export const liveBackend: Backend = {
  recorded: false,
  shop: () => request("/api/shop"),
  start: (scenario) =>
    request("/api/incidents", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": newKey() },
      body: JSON.stringify({ scenario, seed: Math.floor(Math.random() * 100_000) }),
    }),
  follow(id, onStep, onEnd) {
    let source: EventSource, retry: ReturnType<typeof setTimeout> | undefined;
    let tries = 0, last: [number, number] = [0, 0];
    const stop = () => { clearTimeout(retry); source.close(); };
    const connect = () => {
      source = new EventSource(`/api/incidents/${id}/steps`);
      source.onmessage = (e) => {
        tries = 0;
        // Ids look like "attempt-step". A new connection replays from the start, so skip what was seen.
        const [attempt = 0, seq = 0] = e.lastEventId.split("-").map(Number);
        if (attempt < last[0] || (attempt === last[0] && seq <= last[1])) return;
        last = [attempt, seq];
        onStep(JSON.parse(e.data as string) as Step);
      };
      source.addEventListener("end", () => { stop(); onEnd(); });
      source.onerror = () => {
        // The browser reconnects after short drops. After a refusal it gives up, so try again here.
        if (source.readyState !== EventSource.CLOSED) { if (++tries > RETRIES) { stop(); onEnd(); } return; }
        if (++tries > RETRIES) onEnd();
        else retry = setTimeout(connect, 500 * 2 ** (tries - 1));
      };
    };
    connect();
    return stop;
  },
  approve: async (id) => { await request(`/api/incidents/${id}/approve`, { method: "POST" }); },

  options: () => request("/api/options"),
  sample: (id) => request(`/api/companies/samples/${id}`, { method: "POST" }),
  files: (files, name) => send("POST", "/api/companies/files", { files, name }),
  company: (id) => request(`/api/companies/${id}`),
  changePart: (company, { id, name, kind, role }) =>
    send("PATCH", `/api/companies/${company.id}/parts/${id.split("/").map(encodeURIComponent).join("/")}`, { name, kind, role }),
  addUpdate: (company, update) => send("POST", `/api/companies/${company.id}/updates`, update),
  startCompany: (company) => send("POST", "/api/incidents", { company }),
  startLive: () => request("/api/live/investigate", { method: "POST" }),
  incident: (id) => request(`/api/incidents/${id}`),
  removeCompany: async (id) => { await reach(`/api/companies/${id}`, { method: "DELETE" }); },

  overview: (id) => request(`/api/companies/${id}/overview`),
  part: ({ incident, company }, part) =>
    request(incident ? `/api/incidents/${incident}/parts/${part}` : `/api/companies/${company}/parts/${part}`),
  insight: (id) => request(`/api/incidents/${id}/insight`),
  ask: (id, question) => send("POST", `/api/incidents/${id}/ask`, { question }),
  judge: (id, outcome) => send("POST", `/api/incidents/${id}/outcome`, outcome),
  report: async (id, kind) => (await reach(`/api/incidents/${id}/report.${kind}`)).text(),
  history: () => request("/api/history"),
  follow_up: (id, state, owner) => send("POST", `/api/incidents/${id}/follow`, { state, owner }),
  saved: () => request("/api/companies"),
  about: () => request("/api/about"),
  feedback: (said) => send("POST", "/api/feedback", said),
  readFeedback: () => request("/api/feedback"),
  trends: (company, days, part) => request(`/api/companies/${company}/trends?days=${days}&part=${encodeURIComponent(part)}`),
  trendsExample: (days, part) => request(`/api/trends/example?days=${days}&part=${encodeURIComponent(part)}`),
  layout: async () => (await request<{ widgets: WidgetPlace[] | null }>("/api/account/layout")).widgets,
  saveLayout: (widgets) => send("PUT", "/api/account/layout", { widgets }),
  chat: {
    start: (company) => request(`/api/chat/start?company=${company}`),
    ask: (body) => send("POST", "/api/chat", body),
    read: (id) => request(`/api/chat/${id}`),
    drop: async (id) => { await reach(`/api/chat/${id}`, { method: "DELETE" }); },
  },
  live: {
    read: () => request("/api/live"),
    test: (form) => send("POST", "/api/live/test", form),
    save: (form) => send("PUT", "/api/live", form),
    newKey: () => send("POST", "/api/live/key", {}),
    hello: () => send("POST", "/api/live/hello", {}),
    drop: () => request("/api/live", { method: "DELETE" }),
  },
  checkSite: (address) => send("POST", "/api/site-check", { address }),
  account: {
    me: () => request("/api/account"),
    confirm: (token) => send("POST", "/api/account/confirm", { token }),
    forgot: (email) => send("POST", "/api/account/forgot", { email }),
    reset: (token, password) => send("POST", "/api/account/reset", { token, password }),
    devices: () => request("/api/account/devices"),
    endDevices: () => send("POST", "/api/account/devices/end", {}),
    erase: (password) => send("POST", "/api/account/delete", { password }),
    login: (email, password) => send("POST", "/api/account/login", { email, password }),
    join: (form) => send("POST", "/api/account/join", form),
    logout: () => send("POST", "/api/account/logout", {}),
    changePassword: (old, fresh) => send("POST", "/api/account/password", { old, new: fresh }),
    people: () => request("/api/account/people"),
    invite: (role) => send("POST", "/api/account/invites", { role }),
    setRole: (id, role) => send("PATCH", `/api/account/people/${id}`, { role }),
    remove: (id) => request(`/api/account/people/${id}`, { method: "DELETE" }),
    activity: () => request("/api/account/activity"),
  },
};

interface Run { states: Started["states"]; steps: Step[]; insight: Insight; asked: Record<string, Reply>; report: string; talk: Record<string, Omit<Turn, "question" | "at">>; overview: Overview; parts: Record<string, PartDetails> }
interface Recording {
  shop: Shop; runs: Record<string, Run>; options: Options; companies: Record<string, Run & { company: Company }>; trends: Record<string, Trends>;
}

export function recordedBackend(recording: Recording): Backend {
  const NEEDS_APP = "This demo has no server. Reading your own data works in the full app.";
  const off = async (): Promise<never> => { throw new Error(NEEDS_APP); };
  const past: Memory[] = []; // this page forgets it all when it is closed
  const find = (id: string): Run => {
    const run = recording.runs[id] ?? recording.companies[id];
    if (!run) throw new Error("There is no recording of that problem.");
    return run;
  };
  const sample = async (id: string) => {
    const found = recording.companies[id];
    if (!found) throw new Error(NEEDS_APP);
    return found.company;
  };
  return {
    recorded: true,
    shop: async () => recording.shop,
    start: async (scenario) => ({ id: scenario, states: find(scenario).states }),
    follow(id, onStep, onEnd) {
      const { steps, insight } = find(id);
      const d = steps.at(-1)?.diagnosis;
      if (d && !past.some((m) => m.incident === id))
        past.unshift({
          incident: id, at: Date.now() / 1000, place: recording.companies[id]?.company.name ?? "", service: d.service,
          headline: d.headline, strength: d.strength, right: insight.outcome?.right ?? null, fixed: null, actual: "", note: "", by: "",
        });
      for (const step of steps) onStep(step);
      onEnd();
      return () => undefined;
    },
    approve: async () => undefined,
    options: async () => recording.options,
    sample,
    company: sample,
    files: off,
    changePart: async (company, part) => ({
      ...company, services: company.services.map((s) => (s.id === part.id ? part : s)),
    }),
    addUpdate: off,
    startCompany: async (id) => ({ id, states: find(id).states }),
    startLive: off,
    incident: async (id) => ({ id, states: find(id).states, company: recording.companies[id] ? id : null }),
    removeCompany: async () => undefined,
    overview: async (id) => find(id).overview,
    part: async ({ incident, company }, part) => {
      const found = find(incident ?? company ?? "").parts[part];
      if (!found) throw new Error("There is no such part.");
      return found;
    },
    insight: async (id) => ({ ...find(id).insight, outcome: past.find((m) => m.incident === id && m.right !== null) ?? null }),
    ask: async (id, question) => {
      const reply = find(id).asked[question];
      if (!reply) throw new Error("This demo has no server, so it only knows the questions above. The full app answers your own.");
      return reply;
    },
    judge: async (id, outcome) => {
      const memory = past.find((m) => m.incident === id);
      if (!memory) throw new Error(NEEDS_APP);
      return Object.assign(memory, outcome);
    },
    report: async (id, kind) => (kind === "html" ? find(id).report : off()),
    history: async () => {
      const judged = past.filter((m) => m.right !== null);
      return { past: [...past], judged: judged.length, right: judged.filter((m) => m.right).length, by_strength: {} };
    },
    follow_up: async (id, state, owner) => {
      const memory = past.find((m) => m.incident === id);
      if (!memory) throw new Error(NEEDS_APP);
      return Object.assign(memory, { state, owner });
    },
    trends: async (_, days) => {
      const like = recording.trends[`${days} `]!; // the examples hold minutes, so there is no history to show
      const none = { requests: null, failed: null, share: null, latency: null, trouble_hours: 0, measured_hours: 0 };
      return { ...like, since: null, example: false, points: [], total: none, before: null, worst: [], incidents: [] };
    },
    trendsExample: async (days, part) => recording.trends[`${days} ${part}`]!,
    layout: async () => null,
    saveLayout: async () => undefined,
    chat: {
      start: async (id) => ({ ai: false, saved: false, suggestions: Object.keys(recording.companies[id]?.talk ?? {}), chats: [] }),
      ask: async ({ question, company }) => {
        const turn = recording.companies[company ?? ""]?.talk[question];
        if (!turn) throw new Error("This demo has no server, so it only knows the suggested questions. The full app answers your own.");
        return { chat: null, turn: { ...turn, links: turn.links.filter((l) => l.kind !== "incident"), question, at: Date.now() / 1000 } };
      },
      read: off, drop: off,
    },
    saved: async () => [],
    about: off, feedback: off, readFeedback: off,
    live: { read: off, test: off, save: off, newKey: off, hello: off, drop: off },
    checkSite: off,
    account: {
      me: async () => ({ accounts: false, signed_in: false }),
      confirm: off, forgot: off, reset: off, devices: off, endDevices: off, erase: off,
      login: off, join: off, logout: off, changePassword: off, people: off, invite: off, setRole: off, remove: off, activity: off,
    },
  };
}

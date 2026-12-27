// These mirror backend/whydown/domain/models.py.
export type Health = "ok" | "slow" | "strained" | "failing" | "no_data";
export interface Service { id: string; name: string; role: string; external: boolean; kind: string }
export interface Call { caller: string; callee: string; background: boolean }
export interface Scenario { id: string; title: string; story: string }
export interface Shop { services: Service[]; calls: Call[]; scenarios: Scenario[] }
export interface ServiceState { service: string; health: Health; error_rate: number; latency_ratio: number; silent_since: number | null; unsure?: boolean }
export interface Evidence { id: string; service: string; source: string; plain: string; technical: string; onset_minute: number | null }
export type Strength = "strong" | "some" | "weak";
export interface Fix { title: string; detail: string; risk: string }
export interface Finding {
  service: string; cause: string; headline: string; explanation: string; strength: Strength; evidence_ids: string[]; fix: Fix | null;
}
export interface Alternative { service: string; cause: string; headline: string; evidence_ids: string[]; against: string[] }
export interface Diagnosis {
  service: string | null; cause: string; strength: Strength; headline: string; explanation: string;
  evidence_ids: string[]; ruled_out: string[]; fix: Fix | null;
  prevent: string; other_causes: Finding[]; alternatives: Alternative[]; ended_minute: number | null; notes: string[];
}
export interface Step {
  seq: number; kind: "look" | "inspect" | "found" | "cleared" | "verdict" | "error";
  service: string | null; plain: string; evidence: Evidence[]; diagnosis: Diagnosis | null;
}
export interface Started { id: string; states: ServiceState[] }
export interface Warning { service: string; measure: string; text: string }
export interface Company {
  id: string; name: string; minutes: number; ended_at: number; services: Service[]; calls: Call[]; advice: string[]; outlook: Warning[];
  knows_normal?: boolean; live?: boolean; example?: boolean;
}
export interface TeamUpdate { service: string; kind: "stopped" | "slowed" | "note"; text: string; by: string }
export interface Sample { id: string; company: string; title: string; next?: string }
export interface Options { samples: Sample[]; live: string | null; kinds: string[] }

export interface Timeline {
  minutes: number[]; health: Record<string, string>; events: { minute: number; service: string; kind: string; text: string }[];
}
export interface Impact {
  failed: number; requests: number; share: number; started_minute: number | null; ended_minute: number | null; lasted_minutes: number;
  at_least: boolean; began_earlier: boolean; counted_at: string[];
  parts: { id: string; name: string; failed: number; worst: number }[];
}
export interface Memory {
  incident: string; at: number; place: string; service: string | null; headline: string; strength: Strength;
  right: boolean | null; fixed: boolean | null; actual: string; note: string; by: string;
  alarm?: boolean; state?: Follow; owner?: string;
}
export type Follow = "open" | "working" | "done";
/** Everything around the answer. It arrives a moment after the answer itself. */
export interface Insight {
  timeline: Timeline; impact: Impact; outlook: Warning[]; similar: Memory[]; outcome: Memory | null; suggestions: string[];
}
export interface Outcome { right: boolean; fixed: boolean | null; actual: string; note: string }
export interface Reply { text: string; evidence_ids: string[]; by: string }
export interface History { past: Memory[]; judged: number; right: number; by_strength: Partial<Record<Strength, { judged: number; right: number }>> }
export interface SiteReport { site: string; headline: string; checks: { name: string; ok: boolean | null; plain: string }[] }
export type Role = "viewer" | "editor" | "owner";
export interface Account {
  accounts: boolean; signed_in: boolean; setup?: boolean; code?: boolean; open?: boolean; mail?: boolean; check_email?: boolean; name?: string; role?: Role; workspace?: string;
}
export interface Person { id: string; name: string; email: string; role: Role }
export interface Activity { at: number; who: string; what: string }
export interface JoinForm { email: string; password: string; name: string; workspace: string; code: string; invite: string }

export interface TimedNote { minute: number; service: string; kind: string; text: string }
export interface Overview {
  states: ServiceState[]; impact: Impact; events: TimedNote[]; chart: { minutes: number[]; failing: (number | null)[] };
}
export interface Measure { name: string; unit: string; step_seconds: number; normal: number | null; values: (number | null)[] }
export interface PartDetails {
  measures: Measure[]; logs: { minute: number; level: string; message: string }[];
  changes: { minute: number; kind: string; text: string }[]; needs: string[]; needed_by: string[];
}

export interface SavedSet { id: string; name: string; at: number }
export interface Device { id: string; at: number; device: string; here: boolean }
export interface LiveForm {
  name: string; prometheus_url: string; loki_url: string; token: string | null; service_label: string; queries: Record<string, string>; notify_url: string | null;
}
export interface LiveState extends Partial<Omit<LiveForm, "token" | "notify_url">> {
  possible: boolean; connected: boolean; has_token?: boolean; has_channel?: boolean; key?: string | null;
}
export interface LiveFound { parts: number; links: number; names: string[]; advice: string[] }
export interface Feedback { stars: number | null; text: string; email: string; page: string }
export interface GivenFeedback { at: number; who: string; stars: number | null; text: string; page: string }
export interface AboutSite { operator: string; contact: string; keep_days: number; memory_days: number; trend_days: number; ai: boolean; accounts: boolean }

export interface WidgetPlace { id: string; size: 1 | 2 | 3; hidden: boolean }
export interface LongSum { requests: number | null; failed: number | null; share: number | null; latency: number | null; trouble_hours: number; measured_hours: number }
export interface Trends {
  days: number; bucket_hours: number; from: number; until: number; since: number | null; example: boolean; live: boolean; name?: string; parts?: { id: string; name: string }[];
  points: { at: number; failing: number | null; latency: number | null; per_minute: number | null; hours: number }[];
  total: LongSum; before: LongSum | null; worst: ({ id: string } & LongSum)[]; collecting: { done: number | null; problem: string } | null;
  incidents: { at: number; headline: string; incident: string | null }[];
}
export interface ChatLink { kind: "part" | "incident" | "page"; id: string; name: string }
export interface Turn { question: string; at: number; text: string; by: "ai" | "rules" | "none"; clues: string[]; links: ChatLink[] }
export interface ChatStart { ai: boolean; saved: boolean; suggestions: string[]; chats: { id: string; at: number; title: string }[] }

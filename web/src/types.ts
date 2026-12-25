// Shapes of the hub's GET routes (src/relic5/api.py). Optional fields are the ones a route may leave out; the UI shows
// "unknown" for those, never 0.

export interface JobEvent {
  job: string; verb: string; state: "start" | "progress" | "done" | "error" | "missed"; at: string;   // missed: a machine that was called did not come
  pid?: number; host?: string; message?: string | null; rc?: number | null;
  step?: string | null; line?: string | null;   // of a call to a machine: where its import is, and how it ended
  done?: number | null; total?: number | null; unit?: string | null; who?: string;
}

/** What a machine's last push and last sync check mean today: the hub's verdict (src/relic5/machines.py). */
export type MachineState = "mismatch" | "away" | "late" | "stale" | "ok" | "unknown";
export interface MachineFresh {
  newest_ts?: string; pushed_at?: string; lag_s?: number; push_age_s?: number; sync?: string;
  state?: MachineState; occasional?: boolean; sync_stale?: boolean; partial?: boolean;   // absent = false; a one-time import has no state
}

export interface Layer { rows: number; bytes: number; newest_ts?: string; pushed_at?: string }

export interface Version {
  machine: string; at: string; os?: string; "push-format"?: number;
  "relic-scan"?: string; "relic-extract"?: string; "relic5-push"?: string;
}

export interface Month { month: string; sealed: boolean; rows: { text: number; thinking: number; tools: number } }

/** What the hub still has to index and embed by itself (src/relic5/queuestate.py `view`). Times are UTC. */
export interface QueueLane {
  running: boolean; next_at: string | null; error: string | null;
  held?: string | null;   // why a run that is due does not begin yet
  last: { at: string; seconds: number; rc: number; texts?: number } | null;
}
export interface Queue {
  auto: boolean;   // the hub's own loop is on
  index: QueueLane & { months: string[]; also?: string[]; since: string | null };   // also: what waits and has no month (NOTES in Queue.tsx)
  embed: QueueLane & { pending: number | null; failed?: number; embedder: string | null };   // failed: texts that the embedder cannot do; not in pending
}

export interface Status {
  you: string; home: string; code: { name: string; version: string };
  layout?: { unit: string };
  watermarks: {
    index: { at: string | null; rows: number | null };
    fts: { at: string | null; rows: Record<string, number> };
    vectors: { at: string | null; pending: number | null; tables?: Record<string, number>; models?: Record<string, Record<string, { at: string; pending: number }>> };
  };
  queue?: Queue;   // a hub before #447 has none
  months: { total: number; sealed: number; open: string; list: Month[] };
  freshness: { machines: Record<string, MachineFresh>; fts?: { at: string; age_s: number }; vectors?: { at: string } };
  store: {
    parts: Record<string, Record<string, number>>; search: Record<string, number>; vectors: Record<string, number>;
    logs: number; search_total: number; total: number; manifests: number;
    disk: { total: number; used: number; free: number; free_pct: number };
    growth?: { per_day: number | null; since: string };
  };
  resources: {
    load: number[]; cpus: number; memory?: { total: number; available: number };
    process?: { rss: number; threads: number; open_files: number }; container?: { memory: number };
  };
  machines: Record<string, Record<string, Layer>>;
  versions: Record<string, Version>;
  rows: Record<string, number | null>;
  jobs: { running: JobEvent[]; recent: JobEvent[]; last_error: JobEvent | null };
  backup?: { at: string | null; bytes: number | null; message: string | null; age_s: number | null; host: string | null };
  memory?: Record<string, number>;
  copy?: { of: string; snapshot: string; at: string } | null;
  hub_machine?: string;   // the machine the hub runs on (white, m5)
  seal_days?: { month: string; state: "reconciled" | "sealing" | "blocked" | "open"; waiting: string[]; problems: string[];
                 fingerprint: string | null; reconciled_at: string | null; amendments: number; recap?: boolean }[];
  seals?: { machines: Record<string, { sealed: number; newest_sealed_at: string | null; resealed: number; months: string[] }>;
            verify: { at: string; checked: number; problems: string[] } | null };
  warnings: string[];
}

export interface Hit {
  uid: string; partition: string; session_uuid: string; role: string; ts: string; repo_key?: string;
  session_name?: string | null; title?: string | null; text_snippet: string; snippet_marks?: number[][] | null; score: number; layer: string;
  machines: string[]; link: string; matched?: string[] | null; home?: string | null; homes?: string[] | null; agent?: string | null;
  seq?: number | null; seq_link?: string | null;   // the message's place in its session: relic5://session/<sid>#<seq> (#353)
}

export interface HomeRow { machine: string; home: string | null; agent: string | null; user: string | null; kind: "user" | "extra" | "project" | "mirror" | "backup" | "export" | "unknown"; label: string; sessions: number; messages: number; first: string; last: string }

export interface Explain {
  query: string; tokens: string[]; layers: string[]; rows: number; phrase_rows: number | null; tokenizer: string; ms: number;
  terms: { token: string; rows: number; capped: boolean; idf: number | null }[];
}

export interface TraceRef { id: string; root: string; parent: string | null }
export interface SearchResult { older_hits?: number; trace?: TraceRef;
  hits: Hit[]; horizon: string; horizons_tried: string[]; searched_months: string[]; widened?: boolean; fallback?: string;
}

export interface Msg { ts: string; role: string; text: string; machines?: string[]; sid?: string; seq?: number | null; seq_link?: string | null; at_link?: string | null }
export interface ShowResult { before: Msg[]; target: Msg; after: Msg[]; link: string; seq_link?: string | null; at_link?: string | null; notes?: string[]; trace?: TraceRef }

export interface TailRow { ts_th?: string; machines?: string[]; role: string; session_name?: string; sid?: string; cat?: string; link?: string; text?: string; uid?: string }
export interface TailResult { rows: TailRow[]; newest?: string }

export interface QueryRow {
  id?: string; parent?: string | null; root?: string; n?: number;
  at: string; door: string; tool: string; query: string; client?: string; ms?: number; hits?: number | null;
  mode?: string | null; horizon?: string | null; vector?: boolean; error?: string | null; for_s?: number;
}
export interface Queries {
  running: QueryRow[]; last: QueryRow[]; per_hour: Record<string, { n: number; p50_ms: number; p95_ms: number }>;
  top: { query: string; n: number }[]; zero_hits: QueryRow[];
  searches?: { at: string; query: string; hits?: number | null; client?: string | null }[];
}

export interface TopHit { link: string; session?: string; repo?: string | null; role?: string; ts?: string; score?: number }
export interface TraceStep {
  id: string; parent: string | null; at: string; door?: string; client?: string; tool: string; query?: string;
  args?: Record<string, unknown>; hits?: number | null; ms?: number; mode?: string | null; error?: string | null; top?: TopHit[]; depth: number;
}
export interface FoundNote { at: string; client?: string; goal?: string; how?: string; found?: string; links?: string[] }
export interface TraceChain { root: string; id: string; steps: TraceStep[]; found: FoundNote[]; searches: number; opened: number; first: string; last: string }
export interface ChainRow { root: string; steps: number; searches: number; opened: number; query: string | null; first: string; last: string; clients: string[]; goal: string | null; found: string | null }
export interface AccessPage { rows: QueryRow[]; total: number; next_before: number | null }
export interface AskedStats {
  hours: { hour: string; n: number; searches: number; zero: number; p50_ms: number | null; p95_ms: number | null }[];
  window_h: number; calls: number; searches: number; zero: number; zero_share: number | null;
  by_client: { client: string; n: number }[]; by_tool: { tool: string; n: number }[];
}
export interface SavedSearch {
  id: string; name: string; args: Record<string, unknown>; every: number; from: string | null; door?: string | null; created: string;
  runs: number; last_run: string | null; last_hits: number | null; last_new: number | null; last_record: string | null; last_error?: string | null; seen: number;
}

export interface EvalRow {
  file: string; method: string; n: number; "recall@10": number; "precision@10": number; mrr: number;
  p50_ms: number; p95_ms: number; misses?: string[]; at: string;
}

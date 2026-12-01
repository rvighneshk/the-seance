/** Types for the recorded demo data. Field names match scripts/export_demo_data.py and the real events.jsonl files. */

export type Outcome = "succeeded" | "partial" | "failed";
export type BootKind = "exec" | "http";

export interface FinalFailure {
  primary_cause: string;
  evidence: string | null;
  fingerprint: string;
}

/** One entry of index.json, also the content of <tomb>/summary.json. */
export interface TombSummary {
  id: string;
  name: string;
  repo: string;
  url: string;
  sha: string;
  last_commit: string | null;
  outcome: Outcome;
  kind: BootKind | null;
  label: string;
  reason: string | null;
  attempts: number;
  fixers: Array<string | null>;
  duration_s: number | null;
  cause_of_death: string | null;
  score: number | null;
  final_failure: FinalFailure | null;
  has_autopsy: boolean;
  /** Set by the exporter. Absent in older recordings. */
  has_llm?: boolean;
  mode?: string;
  files_changed?: number;
  llm_calls?: number;
  llm_calls_ok?: number;
}

export interface BuildSummary {
  install_exit: number;
  compile_exit: number;
  timed_out: boolean;
  duration_s: number;
}

export interface AttemptSummary {
  number: number;
  fixer_id: string;
  patch_fingerprint: string;
  build: BuildSummary;
  progress: boolean;
}

export interface Recipe {
  pip_preinstall: string[];
  pip_flags: string[];
  base_image: string;
  [key: string]: unknown;
}

export interface BootSummary {
  kind: BootKind;
  ok: boolean;
  status?: string;
  detail?: string | null;
  url?: string | null;
  log_tail?: string[];
}

/** Content of result.json (or its `result` member, the export script tolerates both). */
export interface RitualResult {
  outcome: Outcome;
  reason: string | null;
  smoke_kind?: BootKind;
  attempts: AttemptSummary[];
  tried?: Array<{ fixer_id: string; failure_fingerprint: string }>;
  recipe?: Recipe;
  final_failure?: FinalFailure | null;
  duration_s?: number;
  boot?: BootSummary | null;
}

/** Autopsy report: shape is owned by the autopsy module, so only a loose contract is declared here. */
export type AutopsyReport = Record<string, unknown>;

// ---- Ritual events ----

export interface BuildResultEvent {
  type: "build.result";
  attempt: number;
  install_exit: number;
  compile_exit: number;
  timed_out: boolean;
  duration_s: number;
  primary_cause: string | null;
  failure_fingerprint: string | null;
}

export interface ProgressChangedEvent {
  type: "progress.changed";
  attempt: number;
  progress: boolean;
  previous_fingerprint: string | null;
  failure_fingerprint: string | null;
  reverted: boolean;
}

export interface FixerSelectedEvent {
  type: "fixer.selected";
  fixer_id: string;
  failure_fingerprint: string | null;
}

export interface AttemptStartedEvent {
  type: "attempt.started";
  attempt: number;
  fixer_id: string;
}

export interface PatchAppliedEvent {
  type: "patch.applied";
  attempt: number;
  fixer_id: string;
  description: string;
  evidence: string | null;
  patch_fingerprint: string;
  files: string[];
  pip_preinstall: string[];
  pip_flags: string[];
}

export interface PatchNoopEvent {
  type: "patch.noop";
  fixer_id: string;
  failure_fingerprint: string | null;
  reason: string;
  detail: string | null;
}

export interface BootStartedEvent {
  type: "boot.started";
  kind: BootKind;
  command: string;
  url_path: string;
  boot_timeout_s: number;
}

export interface BootResultEvent {
  type: "boot.result";
  kind: BootKind;
  ok: boolean;
  http_status: number | null;
  timed_out: boolean;
  duration_s: number;
  log_tail: string[];
}

export interface RitualFinishedEvent {
  type: "ritual.finished";
  result: RitualResult;
}

/** Any event type this viewer does not render (build.log, clone.done, report.ready, ...). */
export interface UnknownEvent {
  type: "unknown";
  rawType: string;
  raw: Record<string, unknown>;
}

export type KnownRitualEvent =
  | BuildResultEvent
  | ProgressChangedEvent
  | FixerSelectedEvent
  | AttemptStartedEvent
  | PatchAppliedEvent
  | PatchNoopEvent
  | BootStartedEvent
  | BootResultEvent
  | RitualFinishedEvent;

export type RitualEvent = KnownRitualEvent | UnknownEvent;

export const KNOWN_EVENT_TYPES: ReadonlySet<string> = new Set([
  "build.result",
  "progress.changed",
  "fixer.selected",
  "attempt.started",
  "patch.applied",
  "patch.noop",
  "boot.started",
  "boot.result",
  "ritual.finished",
]);

import type { BootKind, RitualEvent, RitualResult } from "./types";

export interface PatchInfo {
  description: string;
  evidence: string | null;
  files: string[];
  pipPreinstall: string[];
  pipFlags: string[];
}

export interface BuildInfo {
  installExit: number;
  compileExit: number;
  timedOut: boolean;
  durationS: number;
  primaryCause: string | null;
}

export interface AttemptBlock {
  number: number;
  fixerId: string;
  /** Fingerprint of the failure this fixer was chosen for (from fixer.selected). */
  failureFingerprint: string | null;
  patch: PatchInfo | null;
  build: BuildInfo | null;
  /** null when no progress.changed event was recorded for the attempt. */
  progress: boolean | null;
  reverted: boolean;
  /** No progress because the patch moved the build back to an earlier stage (new failure, still reverted). */
  regressed: boolean;
  /** The smoke test that ran after this attempt's build, when install and compile passed. */
  smoke: { kind: BootKind; ok: boolean } | null;
}

/** A fixer that matched but produced no patch, so no attempt was made. */
export interface NoopBlock {
  fixerId: string;
  reason: string;
  detail: string | null;
}

export interface BootBlock {
  kind: BootKind;
  command: string | null;
  ok: boolean | null; // null: started but no result recorded
  httpStatus: number | null;
  timedOut: boolean;
  durationS: number | null;
  logTail: string[];
}

export interface Timeline {
  attempts: AttemptBlock[];
  noops: NoopBlock[];
  boot: BootBlock | null;
  outcome: RitualResult | null;
}

/** Turn the flat event stream into attempt blocks, then an optional boot block and the final outcome. */
export function groupAttempts(events: readonly RitualEvent[]): Timeline {
  const attempts = new Map<number, AttemptBlock>();
  const noops: NoopBlock[] = [];
  let boot = null as BootBlock | null;
  let outcome: RitualResult | null = null;
  // fixer.selected arrives before attempt.started; remember the latest one per fixer.
  const selected = new Map<string, string | null>();
  let lastBuilt: AttemptBlock | null = null; // the attempt whose build ran last (a smoke test follows it)

  const block = (number: number, fixerId: string): AttemptBlock => {
    let b = attempts.get(number);
    if (!b) {
      b = {
        number,
        fixerId,
        failureFingerprint: selected.get(fixerId) ?? null,
        patch: null,
        build: null,
        progress: null,
        reverted: false,
        regressed: false,
        smoke: null,
      };
      attempts.set(number, b);
    }
    return b;
  };

  for (const e of events) {
    switch (e.type) {
      case "fixer.selected":
        selected.set(e.fixer_id, e.failure_fingerprint ?? null);
        break;
      case "attempt.started":
        block(e.attempt, e.fixer_id);
        break;
      case "patch.applied":
        block(e.attempt, e.fixer_id).patch = {
          description: e.description,
          evidence: e.evidence ?? null,
          files: e.files ?? [],
          pipPreinstall: e.pip_preinstall ?? [],
          pipFlags: e.pip_flags ?? [],
        };
        break;
      case "build.result": {
        const b = attempts.get(e.attempt);
        if (b) {
          b.build = {
            installExit: e.install_exit,
            compileExit: e.compile_exit,
            timedOut: e.timed_out,
            durationS: e.duration_s,
            primaryCause: e.primary_cause ?? null,
          };
        }
        lastBuilt = b ?? null;
        break;
      }
      case "progress.changed": {
        const b = attempts.get(e.attempt);
        if (b) {
          b.progress = e.progress;
          b.reverted = e.reverted;
          b.regressed = !e.progress && e.previous_fingerprint !== e.failure_fingerprint;
        }
        break;
      }
      case "patch.noop":
        noops.push({ fixerId: e.fixer_id, reason: e.reason, detail: e.detail ?? null });
        break;
      case "boot.started":
        boot = {
          kind: e.kind,
          command: e.command,
          ok: null,
          httpStatus: null,
          timedOut: false,
          durationS: null,
          logTail: [],
        };
        break;
      case "boot.result":
        if (lastBuilt && lastBuilt.smoke === null) lastBuilt.smoke = { kind: e.kind, ok: e.ok };
        boot = {
          kind: e.kind,
          command: boot?.command ?? null,
          ok: e.ok,
          httpStatus: e.http_status ?? null,
          timedOut: e.timed_out,
          durationS: e.duration_s,
          logTail: e.log_tail ?? [],
        };
        break;
      case "ritual.finished":
        outcome = e.result;
        break;
      case "unknown":
        break;
    }
  }

  return {
    attempts: [...attempts.values()].sort((a, b) => a.number - b.number),
    noops,
    boot,
    outcome,
  };
}

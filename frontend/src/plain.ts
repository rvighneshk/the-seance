import type { AutopsyReport, RitualEvent, TombSummary } from "./types";
import type { Timeline } from "./timeline";

const CAUSES: Record<string, string> = {
  "native-build-failure":
    "A dependency has to compile native code, and the compiler, headers or system libraries it needs are missing.",
  "packaging-breakage":
    "The project's packaging uses setuptools features or metadata that current tooling no longer accepts.",
  "python2-syntax": "The code is written in Python 2 and does not parse under Python 3.",
  "dead-vcs-dependency":
    "A dependency is pulled from a version-control repository (for example Mercurial) that can no longer be installed from.",
  "undeclared-build-dependency": "Installing needs a build-time package that the project never declared.",
  "package-not-found": "A pinned package or version can no longer be found in the package index.",
};

export function causePlain(cause: string | null): string {
  if (!cause) return "The cause of death was not recorded.";
  return CAUSES[cause] ?? `Recorded as "${cause}"; no plain-language description is available for it.`;
}

/** First YYYY-MM-DD of an ISO timestamp, read from the string so time zones cannot shift it. */
export function commitDate(lastCommit: string | null): string {
  return /^\d{4}-\d{2}-\d{2}/.exec(lastCommit ?? "")?.[0] ?? "unknown";
}

export function isGithubRepoUrl(url: string): boolean {
  return /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/?$/.test(url);
}

export interface AutopsyView {
  score: number | null;
  grade: string | null;
  explanation: string | null;
  signals: Array<{ cause: string; evidence: string[] }>;
  daysDead: number | null;
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

/** Read autopsy.json defensively; the report may be the document itself or wrapped as {report: ...}. */
export function readAutopsy(raw: AutopsyReport | null): AutopsyView | null {
  if (!raw) return null;
  const doc = isRecord(raw.report) ? raw.report : raw;
  const signals: AutopsyView["signals"] = [];
  if (Array.isArray(doc.signals)) {
    for (const s of doc.signals) {
      if (!isRecord(s) || typeof s.cause !== "string") continue;
      const evidence = Array.isArray(s.evidence) ? s.evidence.filter((e): e is string => typeof e === "string") : [];
      signals.push({ cause: s.cause, evidence });
    }
  }
  return {
    score: typeof doc.score === "number" ? doc.score : null,
    grade: typeof doc.grade === "string" ? doc.grade : null,
    explanation: typeof doc.score_explanation === "string" ? doc.score_explanation : null,
    signals,
    daysDead: typeof doc.days_dead === "number" ? doc.days_dead : null,
  };
}

/** One evidence line for the coroner's report: autopsy first, then the classifier event, then the first patch. */
export function evidenceLine(
  autopsy: AutopsyView | null,
  events: readonly RitualEvent[],
  timeline: Timeline,
  summary: TombSummary,
): string | null {
  const fromAutopsy = autopsy?.signals.find((s) => s.evidence.length > 0)?.evidence[0];
  if (fromAutopsy) return fromAutopsy;
  for (const e of events) {
    if (e.type === "unknown" && e.rawType === "classify.done" && Array.isArray(e.raw.signals)) {
      for (const s of e.raw.signals) {
        if (isRecord(s) && Array.isArray(s.evidence) && typeof s.evidence[0] === "string") return s.evidence[0];
      }
    }
  }
  return timeline.attempts.find((a) => a.patch?.evidence)?.patch?.evidence ?? summary.final_failure?.evidence ?? null;
}

/** What the outcome means, in plain words, for each recorded kind of result. */
export function outcomeMeaning(summary: TombSummary, bootStarted: boolean): string {
  const reason = summary.reason ?? "no reason was recorded";
  if (summary.outcome === "succeeded") {
    if (summary.kind === "exec") {
      return "The project installs, compiles and passes an import smoke test; this does not mean an app was served.";
    }
    if (summary.kind === "http") {
      return "The project installs and compiles, and the app started in the sandbox and answered an HTTP request.";
    }
    return "The recorded run succeeded, but the kind of boot check was not recorded.";
  }
  if (summary.outcome === "partial") {
    const where = bootStarted ? "the boot check" : "the boot step, which never started";
    return `The project installs and compiles, but the ritual stopped at ${where}. Why: ${reason}.`;
  }
  return `The ritual ended without a working build. Stop reason: ${reason}.`;
}

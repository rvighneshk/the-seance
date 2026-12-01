import { splitDiff } from "./diff";
import type { Outcome, TombSummary } from "./types";

const RANK: Record<Outcome, number> = { failed: 0, partial: 1, succeeded: 2 };

export type Winner = "seance" | "llm" | "tie";

/** Who got further, judged only by the outcome. Ties are not broken by speed or size. */
export function compareOutcomes(seance: Outcome, llm: Outcome): Winner {
  const a = RANK[seance] ?? 0;
  const b = RANK[llm] ?? 0;
  return a > b ? "seance" : b > a ? "llm" : "tie";
}

export function verdict(seance: TombSummary, llm: TombSummary): string {
  const w = compareOutcomes(seance.outcome, llm.outcome);
  if (w === "seance") return "The Séance's deterministic fixers got further than the LLM on this tomb.";
  if (w === "llm") return "The LLM got further than the deterministic fixers on this tomb.";
  return `Both runs ended the same way: ${seance.label}.`;
}

export interface SideFacts {
  attempts: number;
  filesChanged: number | null;
  fixers: string[];
}

/** Files changed: the exporter's count, else counted from the diff, else unknown. */
export function filesChanged(summary: TombSummary, patch: string | null): number | null {
  if (typeof summary.files_changed === "number") return summary.files_changed;
  return patch === null ? null : splitDiff(patch).length;
}

export function sideFacts(summary: TombSummary, patch: string | null): SideFacts {
  return {
    attempts: summary.attempts,
    filesChanged: filesChanged(summary, patch),
    fixers: summary.fixers.filter((f): f is string => typeof f === "string"),
  };
}

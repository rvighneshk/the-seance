import type { Outcome, TombSummary } from "./types";

const OUTCOME_RANK: Record<Outcome, number> = { succeeded: 0, partial: 1, failed: 2 };

/** Resurrected first, then partial, then stayed dead. Ties keep alphabetical order. Does not mutate. */
export function sortTombs(tombs: readonly TombSummary[]): TombSummary[] {
  const rank = (t: TombSummary): number => OUTCOME_RANK[t.outcome] ?? 3;
  return [...tombs].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
}

/** Year of the last commit, read from the string so time zones cannot shift it. */
export function deadSinceYear(lastCommit: string | null): string | null {
  const m = /^(\d{4})-/.exec(lastCommit ?? "");
  return m?.[1] ?? null;
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "duration unknown";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)} min ${whole % 60} s`;
}

export function formatAttempts(n: number): string {
  return n === 1 ? "1 attempt" : `${n} attempts`;
}

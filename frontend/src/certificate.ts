import { deadSinceYear } from "./format";
import type { Timeline } from "./timeline";
import type { TombSummary } from "./types";

export interface Fix {
  fixer: string;
  description: string | null;
}

export interface Certificate {
  title: string;
  name: string;
  yearsDead: number | null;
  yearsText: string;
  fixes: Fix[];
  label: string;
  text: string;
}

/** Certificates exist for resurrected and partial tombs only. */
export const hasCertificate = (t: TombSummary): boolean => t.outcome === "succeeded" || t.outcome === "partial";

export function fixesFrom(timeline: Timeline, summary: TombSummary): Fix[] {
  const fromEvents = timeline.attempts.map((a) => ({ fixer: a.fixerId, description: a.patch?.description ?? null }));
  if (fromEvents.length > 0) return fromEvents;
  return summary.fixers.filter((f): f is string => typeof f === "string").map((f) => ({ fixer: f, description: null }));
}

export function buildCertificate(tomb: TombSummary, fixes: Fix[], nowYear: number): Certificate {
  const year = deadSinceYear(tomb.last_commit);
  const yearsDead = year === null ? null : Math.max(0, nowYear - Number(year));
  const yearsText =
    yearsDead === null ? "unknown" : `${yearsDead} ${yearsDead === 1 ? "year" : "years"} (last commit ${year})`;
  const title = tomb.outcome === "succeeded" ? "Certificate of Resurrection" : "Certificate of Partial Resurrection";
  const lines = [
    title.toUpperCase(),
    "",
    `Project: ${tomb.name} (${tomb.repo})`,
    `Pinned commit: ${tomb.sha}`,
    `Dead for: ${yearsText}`,
    "Fixes applied:",
    ...(fixes.length > 0
      ? fixes.map((f) => `- ${f.fixer}${f.description ? `: ${f.description}` : ""}`)
      : ["- none recorded"]),
    `Outcome: ${tomb.label}`,
    "",
    `Credit: ${tomb.repo} and its original authors. Source: ${tomb.url}`,
    "Recorded by The Séance.",
  ];
  return { title, name: tomb.name, yearsDead, yearsText, fixes, label: tomb.label, text: lines.join("\n") };
}

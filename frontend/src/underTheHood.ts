import { DATA_ROOT, DataError, fetchJson } from "./data";

export interface SpecProgress {
  done: number;
  total: number;
}

export interface Stats {
  note?: string;
  backend?: {
    test_functions?: number;
    property_tests?: number;
    golden_log_fixtures?: number;
  };
  kiro?: {
    specs?: Record<string, SpecProgress>;
    spec_tasks_done?: number;
    spec_tasks_total?: number;
    steering_docs?: number;
    hooks?: number;
    journal_entries?: number;
    credits_recorded?: number;
  };
}

export interface Lesson {
  title: string;
  what_happened: string;
  why_it_matters: string;
  kiro_feature: string;
}

export const fetchStats = (): Promise<Stats> => fetchJson<Stats>(`${DATA_ROOT}/stats.json`);

/**
 * The spec calls the file lessons.json; the exporter currently writes lesson.json.
 * Try the documented name first and fall back only when it is absent.
 */
export async function fetchLessons(): Promise<Lesson[]> {
  let doc: unknown;
  try {
    doc = await fetchJson<unknown>(`${DATA_ROOT}/lessons.json`);
  } catch (err) {
    if (!(err instanceof DataError) || (err.kind !== "not-found" && err.kind !== "invalid-json")) throw err;
    doc = await fetchJson<unknown>(`${DATA_ROOT}/lesson.json`);
  }
  if (!Array.isArray(doc)) throw new DataError("invalid-json", `${DATA_ROOT}/lessons.json`, "lessons.json is not a list");
  return doc as Lesson[];
}

export interface StatCard {
  label: string;
  value: string;
}

const fmt = (n: number | undefined, digits = 0): string =>
  typeof n === "number" ? n.toLocaleString("en-US", { maximumFractionDigits: digits }) : "unknown";

/** The nine headline numbers, in display order. Missing fields read "unknown", never 0. */
export function statCards(stats: Stats): StatCard[] {
  const k = stats.kiro ?? {};
  const b = stats.backend ?? {};
  const done = k.spec_tasks_done;
  const total = k.spec_tasks_total;
  return [
    {
      label: "Spec tasks done",
      value: typeof done === "number" && typeof total === "number" ? `${done} of ${total}` : "unknown",
    },
    { label: "Spec folders", value: k.specs ? String(Object.keys(k.specs).length) : "unknown" },
    { label: "Steering docs", value: fmt(k.steering_docs) },
    { label: "Hooks", value: fmt(k.hooks) },
    { label: "Property tests", value: fmt(b.property_tests) },
    { label: "Golden log fixtures", value: fmt(b.golden_log_fixtures) },
    { label: "Test functions", value: fmt(b.test_functions) },
    { label: "Journal entries", value: fmt(k.journal_entries) },
    { label: "Credits recorded", value: fmt(k.credits_recorded, 2) },
  ];
}

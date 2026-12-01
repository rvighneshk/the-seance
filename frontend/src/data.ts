import {
  KNOWN_EVENT_TYPES,
  type AutopsyReport,
  type KnownRitualEvent,
  type Recipe,
  type RitualEvent,
  type RitualResult,
  type TombSummary,
} from "./types";

/** Relative on purpose: the build must work from any static host path. */
export const DATA_ROOT = "demo-data";

export type DataErrorKind = "not-found" | "http" | "network" | "invalid-json";

export class DataError extends Error {
  readonly kind: DataErrorKind;
  readonly url: string;
  readonly status: number | null;

  constructor(kind: DataErrorKind, url: string, message: string, status: number | null = null) {
    super(message);
    this.name = "DataError";
    this.kind = kind;
    this.url = url;
    this.status = status;
  }
}

async function fetchRaw(url: string): Promise<string> {
  let response: Response;
  try {
    response = await fetch(url);
  } catch (err) {
    const why = err instanceof Error ? err.message : String(err);
    throw new DataError("network", url, `Could not reach ${url}: ${why}`);
  }
  if (response.status === 404) {
    throw new DataError("not-found", url, `Not found: ${url}`, 404);
  }
  if (!response.ok) {
    throw new DataError("http", url, `Request for ${url} failed with HTTP ${response.status}`, response.status);
  }
  return response.text();
}

export async function fetchText(url: string): Promise<string> {
  return fetchRaw(url);
}

export async function fetchJson<T>(url: string): Promise<T> {
  const body = await fetchRaw(url);
  try {
    return JSON.parse(body) as T;
  } catch {
    throw new DataError("invalid-json", url, `${url} is not valid JSON`);
  }
}

/** Resolve an optional file: a 404 means "not recorded" and yields null; other errors still throw. */
async function optional<T>(load: () => Promise<T>): Promise<T | null> {
  try {
    return await load();
  } catch (err) {
    if (err instanceof DataError && err.kind === "not-found") return null;
    throw err;
  }
}

/**
 * Parse events.jsonl. Lines that are blank, not JSON, or not a JSON object (plain log text,
 * truncated lines) are skipped. Event types the viewer does not know become UnknownEvent.
 */
export function parseEventsJsonl(text: string): RitualEvent[] {
  const events: RitualEvent[] = [];
  for (const line of text.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed.startsWith("{")) continue;
    let value: unknown;
    try {
      value = JSON.parse(trimmed);
    } catch {
      continue;
    }
    if (typeof value !== "object" || value === null || Array.isArray(value)) continue;
    const raw = value as Record<string, unknown>;
    const type = typeof raw.type === "string" ? raw.type : "";
    if (KNOWN_EVENT_TYPES.has(type)) {
      events.push(raw as unknown as KnownRitualEvent);
    } else {
      events.push({ type: "unknown", rawType: type, raw });
    }
  }
  return events;
}

export const tombFileUrl = (id: string, file: string): string => `${DATA_ROOT}/${encodeURIComponent(id)}/${file}`;
const tombUrl = tombFileUrl;

export const fetchIndex = (): Promise<TombSummary[]> => fetchJson<TombSummary[]>(`${DATA_ROOT}/index.json`);

export const fetchSummary = (id: string): Promise<TombSummary> => fetchJson<TombSummary>(tombUrl(id, "summary.json"));

/** result.json may be the result itself or wrapped as {result: ...}. */
export async function fetchResult(id: string): Promise<RitualResult> {
  const doc = await fetchJson<RitualResult | { result: RitualResult }>(tombUrl(id, "result.json"));
  return "result" in doc ? doc.result : doc;
}

export async function fetchEvents(id: string): Promise<RitualEvent[]> {
  return parseEventsJsonl(await fetchText(tombUrl(id, "events.jsonl")));
}

export const fetchPatch = (id: string): Promise<string> => fetchText(tombUrl(id, "patch.diff"));

export const fetchChangelog = (id: string): Promise<string> => fetchText(tombUrl(id, "changelog.md"));

export const fetchRecipe = (id: string): Promise<Recipe> => fetchJson<Recipe>(tombUrl(id, "recipe.json"));

/** autopsy.json is optional (summary.has_autopsy); returns null when it was not recorded. */
export const fetchAutopsy = (id: string): Promise<AutopsyReport | null> =>
  optional(() => fetchJson<AutopsyReport>(tombUrl(id, "autopsy.json")));


/** The recorded LLM-only run of the same tomb (comparison view). */
export interface LlmSide {
  summary: TombSummary;
  /** null when llm/patch.diff was not recorded. */
  patch: string | null;
}

export async function fetchLlmSide(id: string): Promise<LlmSide> {
  const summary = await fetchJson<TombSummary>(tombUrl(id, "llm/summary.json"));
  const patch = await optional(() => fetchText(tombUrl(id, "llm/patch.diff")));
  return { summary, patch };
}

export interface TombData {
  summary: TombSummary;
  events: RitualEvent[];
  /** null when patch.diff was not recorded. */
  patch: string | null;
  /** null when autopsy.json was not recorded. */
  autopsy: AutopsyReport | null;
  /** Present when the summary says an LLM run was recorded and it could be read. */
  llm?: LlmSide | null;
  /** Why the LLM side could not be read, if it was expected. */
  llmError?: string | null;
}

/** Everything the tomb page needs. summary.json and events.jsonl are required; the rest is optional. */
export async function loadTomb(id: string): Promise<TombData> {
  // Only request autopsy.json when the summary says it exists. Static/dev servers with an SPA
  // fallback answer a missing file with index.html (HTTP 200), which is not valid JSON.
  const summary = await fetchSummary(id);
  const [events, patch, autopsy] = await Promise.all([
    fetchEvents(id),
    optional(() => fetchPatch(id)),
    summary.has_autopsy ? fetchAutopsy(id) : Promise.resolve(null),
  ]);
  let llm: LlmSide | null = null;
  let llmError: string | null = null;
  if (summary.has_llm) {
    try {
      llm = await fetchLlmSide(id);
    } catch (err) {
      llmError = err instanceof Error ? err.message : String(err);
    }
  }
  return { summary, events, patch, autopsy, llm, llmError };
}

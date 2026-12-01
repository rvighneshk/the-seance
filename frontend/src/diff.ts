/** Helpers for reading the combined patch.diff. */

export interface FileDiff {
  path: string;
  text: string;
  lines: number;
}

/** Split a unified git diff into one entry per file. Text before the first "diff --git" is dropped. */
export function splitDiff(patch: string): FileDiff[] {
  if (!patch.trim()) return [];
  const out: FileDiff[] = [];
  for (const chunk of patch.split(/^(?=diff --git )/m)) {
    if (!chunk.startsWith("diff --git ")) continue;
    const firstLine = chunk.split(/\r?\n/, 1)[0] ?? "";
    const m = /^diff --git a\/(.+) b\/(.+)$/.exec(firstLine);
    const path = m?.[2] ?? firstLine.slice("diff --git ".length);
    const text = chunk.replace(/\r?\n$/, "");
    out.push({ path, text, lines: text.split(/\r?\n/).length });
  }
  return out;
}

/** The sections of the combined diff that touch the given paths, in diff order. */
export function diffForFiles(files: readonly FileDiff[], paths: readonly string[]): FileDiff[] {
  const wanted = new Set(paths);
  return files.filter((f) => wanted.has(f.path));
}

export interface Excerpt {
  lines: string[];
  total: number;
  truncated: boolean;
}

/** At most `max` lines of the given file diffs, with the true total so the UI can say what was cut. */
export function excerpt(files: readonly FileDiff[], max: number): Excerpt {
  const all = files.flatMap((f) => f.text.split(/\r?\n/));
  return { lines: all.slice(0, max), total: all.length, truncated: all.length > max };
}

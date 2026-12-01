import { describe, expect, it } from "vitest";
import gargoylePatch from "./__fixtures__/gargoyle.patch.diff?raw";
import indexFixture from "./__fixtures__/index.json";
import { diffForFiles, excerpt, splitDiff } from "./diff";
import { causePlain, commitDate, isGithubRepoUrl, outcomeMeaning, readAutopsy } from "./plain";
import type { TombSummary } from "./types";

const base = (indexFixture as unknown as TombSummary[])[0]!;
const make = (over: Partial<TombSummary>): TombSummary => ({ ...base, ...over });

describe("outcomeMeaning", () => {
  it("exec success", () => {
    expect(outcomeMeaning(make({ outcome: "succeeded", kind: "exec" }), true)).toBe(
      "The project installs, compiles and passes an import smoke test; this does not mean an app was served.",
    );
  });

  it("http success", () => {
    expect(outcomeMeaning(make({ outcome: "succeeded", kind: "http" }), true)).toMatch(/answered an HTTP request/);
  });

  it("success with unrecorded kind makes no claim about what was verified", () => {
    expect(outcomeMeaning(make({ outcome: "succeeded", kind: null }), false)).toMatch(/not recorded/);
  });

  it("partial names where it stopped and why", () => {
    const s = make({ outcome: "partial", reason: "exec smoke failed" });
    expect(outcomeMeaning(s, true)).toBe(
      "The project installs and compiles, but the ritual stopped at the boot check. Why: exec smoke failed.",
    );
    expect(outcomeMeaning(s, false)).toMatch(/never started/);
  });

  it("failed gives the stop reason, or says none was recorded", () => {
    expect(outcomeMeaning(make({ outcome: "failed", reason: "no fixer left" }), false)).toMatch(/Stop reason: no fixer left/);
    expect(outcomeMeaning(make({ outcome: "failed", reason: null }), false)).toMatch(/no reason was recorded/);
  });
});

describe("plain helpers", () => {
  it("describes known causes and admits unknown ones", () => {
    expect(causePlain("python2-syntax")).toMatch(/Python 2/);
    expect(causePlain("mystery")).toContain('"mystery"');
    expect(causePlain(null)).toMatch(/not recorded/);
  });

  it("reads dates and validates GitHub URLs", () => {
    expect(commitDate("2016-02-23T13:56:10-08:00")).toBe("2016-02-23");
    expect(commitDate(null)).toBe("unknown");
    expect(isGithubRepoUrl("https://github.com/disqus/gargoyle")).toBe(true);
    expect(isGithubRepoUrl("javascript:alert(1)")).toBe(false);
    expect(isGithubRepoUrl("https://evil.example/github.com/a/b")).toBe(false);
  });

  it("readAutopsy ignores malformed fields", () => {
    expect(readAutopsy(null)).toBeNull();
    expect(readAutopsy({ score: "high", signals: [1, { cause: 3 }, { cause: "x", evidence: ["a", 2] }] })).toEqual({
      score: null,
      grade: null,
      explanation: null,
      signals: [{ cause: "x", evidence: ["a"] }],
      daysDead: null,
    });
  });
});

describe("diff helpers", () => {
  const files = splitDiff(gargoylePatch);

  it("splits a combined diff by file", () => {
    expect(files.map((f) => f.path)).toEqual([
      "example_project/settings.py",
      "gargoyle/__init__.py",
      "gargoyle/conditions.py",
      "gargoyle/nexus_modules.py",
    ]);
    expect(files[0]!.text.startsWith("diff --git")).toBe(true);
  });

  it("selects sections by path and truncates with an honest total", () => {
    const some = diffForFiles(files, ["gargoyle/conditions.py", "nope.py"]);
    expect(some.map((f) => f.path)).toEqual(["gargoyle/conditions.py"]);
    const ex = excerpt(files, 5);
    expect(ex.lines).toHaveLength(5);
    expect(ex.truncated).toBe(true);
    expect(ex.total).toBe(files.reduce((n, f) => n + f.lines, 0));
  });

  it("returns nothing for an empty diff", () => {
    expect(splitDiff("")).toEqual([]);
    expect(splitDiff("  \n")).toEqual([]);
  });
});

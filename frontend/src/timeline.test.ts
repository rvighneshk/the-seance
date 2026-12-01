import { describe, expect, it } from "vitest";
import { parseEventsJsonl } from "./data";
import { groupAttempts } from "./timeline";
import gargoyle from "./__fixtures__/gargoyle.events.jsonl?raw";
import openData from "./__fixtures__/open-data-catalog.events.jsonl?raw";
import userena from "./__fixtures__/django-userena.events.jsonl?raw";

const timeline = (text: string) => groupAttempts(parseEventsJsonl(text));

describe("groupAttempts on real recordings", () => {
  it("django-userena: two attempts, boot succeeded, outcome succeeded", () => {
    const t = timeline(userena);
    expect(t.attempts.map((a) => [a.number, a.fixerId])).toEqual([
      [1, "relax-pins"],
      [2, "py2to3"],
    ]);
    const first = t.attempts[0]!;
    expect(first.patch?.description).toBe("Remove upper bound/exact pin of django-guardian in setup.py");
    expect(first.patch?.evidence).toContain("use_2to3 is invalid");
    expect(first.patch?.files).toEqual(["setup.py"]);
    expect(first.build).toMatchObject({ installExit: 0, compileExit: 1, timedOut: false, primaryCause: "python2-syntax" });
    expect(first.build?.durationS).toBeCloseTo(123.43, 1);
    expect(first.progress).toBe(true);
    expect(first.failureFingerprint).toMatch(/^[0-9a-f]{64}$/);
    expect(t.boot).toMatchObject({ kind: "exec", ok: true, timedOut: false, logTail: ["userena imported"] });
    expect(t.boot?.command).toContain("userena");
    expect(t.outcome?.outcome).toBe("succeeded");
  });

  it("django-userena: attempt 2 has no progress event and a clean build", () => {
    const second = timeline(userena).attempts[1]!;
    expect(second.progress).toBeNull();
    expect(second.build).toMatchObject({ installExit: 0, compileExit: 0, primaryCause: null });
  });

  it("gargoyle: single attempt, boot failed, partial outcome", () => {
    const t = timeline(gargoyle);
    expect(t.attempts).toHaveLength(1);
    expect(t.attempts[0]).toMatchObject({ fixerId: "py2to3", progress: null });
    expect(t.attempts[0]!.patch?.files).toHaveLength(4);
    expect(t.boot).toMatchObject({ kind: "exec", ok: false });
    expect(t.boot!.logTail.length).toBeGreaterThan(0);
    expect(t.outcome?.outcome).toBe("partial");
  });

  it("open-data-catalog: three failed attempts, a no-op fixer, no boot block", () => {
    const t = timeline(openData);
    expect(t.attempts.map((a) => a.fixerId)).toEqual(["replace-vcs-dep", "relax-pins", "rename-package"]);
    expect(t.attempts.every((a) => a.build?.installExit === 1)).toBe(true);
    expect(t.attempts.every((a) => a.progress === true)).toBe(true);
    expect(t.noops).toEqual([{ fixerId: "relax-pins", reason: "no-patch", detail: null }]);
    expect(t.boot).toBeNull();
    expect(t.outcome?.outcome).toBe("failed");
  });
});

describe("groupAttempts edge cases", () => {
  it("returns an empty timeline for no events", () => {
    expect(groupAttempts([])).toEqual({ attempts: [], noops: [], boot: null, outcome: null });
  });

  it("keeps a started boot with no result as pending", () => {
    const t = timeline('{"type":"boot.started","kind":"http","command":"run","url_path":"/","boot_timeout_s":5}');
    expect(t.boot).toMatchObject({ kind: "http", ok: null, command: "run" });
  });

  it("creates a block from patch.applied when attempt.started is missing, in attempt order", () => {
    const patch = (n: number) =>
      `{"type":"patch.applied","attempt":${n},"fixer_id":"f${n}","description":"d${n}","evidence":null,"patch_fingerprint":"p","files":[],"pip_preinstall":[],"pip_flags":[]}`;
    const t = timeline([patch(2), patch(1)].join("\n"));
    expect(t.attempts.map((a) => a.number)).toEqual([1, 2]);
  });
});

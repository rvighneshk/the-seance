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

describe("groupAttempts with smoke-stage attempts (loop R7.4)", () => {
  const ev = (o: object) => JSON.stringify(o);
  const fp = (c: string) => c.repeat(64);
  const lines = [
    ev({ type: "fixer.selected", fixer_id: "py2to3", failure_fingerprint: fp("a") }),
    ev({ type: "attempt.started", attempt: 1, fixer_id: "py2to3" }),
    ev({ type: "build.result", attempt: 1, install_exit: 0, compile_exit: 0, timed_out: false, duration_s: 1, primary_cause: null, failure_fingerprint: null }),
    ev({ type: "boot.started", kind: "exec", command: "python -c 'import gargoyle'", url_path: "", boot_timeout_s: 60 }),
    ev({ type: "boot.result", kind: "exec", ok: false, http_status: null, timed_out: false, duration_s: 1, log_tail: ["ImportError: get_cache"] }),
    ev({ type: "progress.changed", attempt: 1, progress: true, previous_fingerprint: fp("a"), failure_fingerprint: fp("b"), reverted: false }),
    ev({ type: "fixer.selected", fixer_id: "llm-patch", failure_fingerprint: fp("b") }),
    ev({ type: "attempt.started", attempt: 2, fixer_id: "llm-patch" }),
    ev({ type: "build.result", attempt: 2, install_exit: 0, compile_exit: 0, timed_out: false, duration_s: 1, primary_cause: null, failure_fingerprint: null }),
    ev({ type: "boot.started", kind: "exec", command: "python -c 'import gargoyle'", url_path: "", boot_timeout_s: 60 }),
    ev({ type: "boot.result", kind: "exec", ok: false, http_status: null, timed_out: false, duration_s: 1, log_tail: ["ImportError: get_cache"] }),
    ev({ type: "progress.changed", attempt: 2, progress: false, previous_fingerprint: fp("b"), failure_fingerprint: fp("b"), reverted: true }),
    ev({ type: "attempt.started", attempt: 3, fixer_id: "llm-patch" }),
    ev({ type: "build.result", attempt: 3, install_exit: 1, compile_exit: 0, timed_out: false, duration_s: 1, primary_cause: "package-not-found", failure_fingerprint: fp("c") }),
    ev({ type: "progress.changed", attempt: 3, progress: false, previous_fingerprint: fp("b"), failure_fingerprint: fp("c"), reverted: true }),
  ];
  const t = timeline(lines.join("\n"));

  it("attaches each smoke test to the attempt whose build preceded it", () => {
    expect(t.attempts.map((a) => a.smoke)).toEqual([{ kind: "exec", ok: false }, { kind: "exec", ok: false }, null]);
  });

  it("marks a reverted patch with a new failure as a regression", () => {
    expect(t.attempts.map((a) => a.regressed)).toEqual([false, false, true]);
  });

  it("keeps the last boot as the boot block", () => {
    expect(t.boot).toMatchObject({ kind: "exec", ok: false, logTail: ["ImportError: get_cache"] });
  });
});

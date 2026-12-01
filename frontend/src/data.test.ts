import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DataError,
  fetchAutopsy,
  fetchIndex,
  fetchJson,
  fetchResult,
  fetchText,
  parseEventsJsonl,
} from "./data";
import userena from "./__fixtures__/django-userena.events.jsonl?raw";

function mockFetch(impl: (url: string) => Response | Promise<Response>) {
  const fn = vi.fn((input: RequestInfo | URL) => Promise.resolve(impl(String(input))));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("parseEventsJsonl", () => {
  it("keeps JSON events and skips plain log text, blanks and broken lines", () => {
    const text = [
      '{"type": "fixer.selected", "fixer_id": "relax-pins", "failure_fingerprint": "abc"}',
      "Collecting django==1.4",
      "",
      "   ",
      '{"type": "build.result", "attempt": 1, "install_exit": 0',
      "[1, 2, 3]",
      '"just a string"',
      '{"type": "patch.noop", "fixer_id": "x", "reason": "no-patch", "detail": null}\r',
    ].join("\n");
    const events = parseEventsJsonl(text);
    expect(events.map((e) => e.type)).toEqual(["fixer.selected", "patch.noop"]);
  });

  it("maps unrecognised event types to the unknown fallback", () => {
    const events = parseEventsJsonl('{"type": "clone.done", "sha": "1"}\n{"no": "type"}');
    expect(events).toEqual([
      { type: "unknown", rawType: "clone.done", raw: { type: "clone.done", sha: "1" } },
      { type: "unknown", rawType: "", raw: { no: "type" } },
    ]);
  });

  it("handles CRLF input and a real recording", () => {
    const events = parseEventsJsonl(userena.replace(/\n/g, "\r\n"));
    expect(events.some((e) => e.type === "ritual.finished")).toBe(true);
    expect(events.some((e) => e.type === "unknown")).toBe(true);
  });

  it("returns an empty list for empty input", () => {
    expect(parseEventsJsonl("")).toEqual([]);
  });
});

describe("fetch helpers", () => {
  it("returns parsed JSON on success and uses relative URLs", async () => {
    const fn = mockFetch(() => new Response(JSON.stringify([{ id: "a" }]), { status: 200 }));
    const index = await fetchIndex();
    expect(index).toEqual([{ id: "a" }]);
    const url = String(fn.mock.calls[0]?.[0]);
    expect(url).toBe("demo-data/index.json");
  });

  it("returns text on success", async () => {
    mockFetch(() => new Response("hello", { status: 200 }));
    await expect(fetchText("demo-data/x/changelog.md")).resolves.toBe("hello");
  });

  it("raises a not-found DataError on 404", async () => {
    mockFetch(() => new Response("nope", { status: 404 }));
    await expect(fetchJson("demo-data/missing.json")).rejects.toMatchObject({
      name: "DataError",
      kind: "not-found",
      status: 404,
      url: "demo-data/missing.json",
    });
  });

  it("raises an http DataError on other failures", async () => {
    mockFetch(() => new Response("boom", { status: 500 }));
    const err = await fetchText("demo-data/x").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(DataError);
    expect(err).toMatchObject({ kind: "http", status: 500 });
  });

  it("raises an invalid-json DataError when the body does not parse", async () => {
    mockFetch(() => new Response("<html>not json</html>", { status: 200 }));
    await expect(fetchIndex()).rejects.toMatchObject({ kind: "invalid-json" });
  });

  it("raises a network DataError when fetch itself rejects", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("offline")));
    await expect(fetchIndex()).rejects.toMatchObject({ kind: "network" });
  });

  it("unwraps a {result: ...} result.json", async () => {
    mockFetch(() => new Response(JSON.stringify({ result: { outcome: "failed", attempts: [] } }), { status: 200 }));
    await expect(fetchResult("t")).resolves.toMatchObject({ outcome: "failed" });
  });

  it("treats a missing autopsy.json as null but still reports bad JSON", async () => {
    mockFetch(() => new Response("", { status: 404 }));
    await expect(fetchAutopsy("t")).resolves.toBeNull();
    mockFetch(() => new Response("{oops", { status: 200 }));
    await expect(fetchAutopsy("t")).rejects.toMatchObject({ kind: "invalid-json" });
  });
});

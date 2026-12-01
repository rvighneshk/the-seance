import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseEventsJsonl } from "../data";
import { groupAttempts } from "../timeline";
import userenaRaw from "../__fixtures__/django-userena.events.jsonl?raw";
import gargoyleRaw from "../__fixtures__/gargoyle.events.jsonl?raw";
import openDataRaw from "../__fixtures__/open-data-catalog.events.jsonl?raw";
import gargoylePatch from "../__fixtures__/gargoyle.patch.diff?raw";
import { buildSteps, RitualReplay, STEP_MS } from "./RitualReplay";

const userena = groupAttempts(parseEventsJsonl(userenaRaw));
const gargoyle = groupAttempts(parseEventsJsonl(gargoyleRaw));
const openData = groupAttempts(parseEventsJsonl(openDataRaw));

const blocks = () => screen.queryAllByRole("article");
const tick = (ms: number) => act(() => void vi.advanceTimersByTime(ms));
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

function stubReducedMotion(matches: boolean) {
  vi.stubGlobal(
    "matchMedia",
    (query: string) => ({
      matches,
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    }),
  );
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("buildSteps", () => {
  it("makes one step per attempt, then the boot check", () => {
    expect(buildSteps(userena).map((s) => s.key)).toEqual(["attempt-1", "attempt-2", "boot"]);
  });

  it("adds a step for fixers that produced no patch", () => {
    expect(buildSteps(openData).map((s) => s.key)).toEqual(["attempt-1", "attempt-2", "attempt-3", "noops"]);
  });
});

describe("RitualReplay blocks", () => {
  beforeEach(() => {
    render(<RitualReplay timeline={gargoyle} patch={gargoylePatch} />);
    click("Show all");
  });

  it("shows fixer, evidence, patch description, build result and progress", () => {
    const [attempt] = blocks();
    const a = within(attempt!);
    expect(a.getByText("py2to3")).toBeInTheDocument();
    expect(a.getByText(/Error compiling/)).toBeInTheDocument();
    expect(a.getByText(/Convert Python 2 syntax to Python 3 with lib2to3 in 4 file/)).toBeInTheDocument();
    expect(a.getByText(/install exit 0 · compile exit 0 · 39\.2 s/)).toBeInTheDocument();
    expect(a.getByText(/The build is clean/)).toBeInTheDocument();
  });

  it("puts flavour text above the real output", () => {
    const [attempt] = blocks();
    const flavor = within(attempt!).getByText(/The ritual calls on py2to3/);
    const evidence = within(attempt!).getByText(/Error compiling/);
    expect(flavor).toHaveClass("flavor");
    expect(flavor.compareDocumentPosition(evidence) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(evidence.tagName).toBe("PRE");
  });

  it("collapses the diff until asked, then shows only that attempt's files", () => {
    const toggle = screen.getByRole("button", { name: /show diff \(4 files/i });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText("Diff")).toBeNull();
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByLabelText("Diff")).toHaveTextContent("except ImportError as e:");
    fireEvent.click(toggle);
    expect(screen.queryByLabelText("Diff")).toBeNull();
  });

  it("shows the boot step as failed", () => {
    const boot = blocks().at(-1)!;
    expect(within(boot).getByText(/Boot check \(exec\)/)).toBeInTheDocument();
    expect(within(boot).getByText(/failed/)).toBeInTheDocument();
  });
});

describe("RitualReplay block variants", () => {
  it("flags a patch without diff data and shows no-progress or progress verdicts", () => {
    render(<RitualReplay timeline={openData} patch={null} />);
    click("Show all");
    expect(screen.getAllByText(/patch\.diff was not recorded/)).toHaveLength(3);
    expect(screen.getAllByText(/Progress: the failure changed/)).toHaveLength(3);
    expect(screen.getByText(/relax-pins: no-patch/)).toBeInTheDocument();
  });

  it("reports an empty ritual", () => {
    render(<RitualReplay timeline={{ attempts: [], noops: [], boot: null, outcome: null }} patch={null} />);
    expect(screen.getByText(/No ritual attempts were recorded/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Play" })).toBeNull();
  });

  it("labels the log as a polite live region", () => {
    render(<RitualReplay timeline={userena} patch={null} />);
    const log = screen.getByRole("log", { name: /ritual replay log/i });
    expect(log).toHaveAttribute("aria-live", "polite");
  });
});

describe("RitualReplay player", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    render(<RitualReplay timeline={userena} patch={null} />);
  });

  it("starts empty and invites the user to begin", () => {
    expect(blocks()).toHaveLength(0);
    expect(screen.getByText(/Press Play or Step/)).toBeInTheDocument();
  });

  it("plays: reveals the first block at once, then one per interval, then stops", () => {
    click("Play");
    expect(blocks()).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
    tick(STEP_MS - 1);
    expect(blocks()).toHaveLength(1);
    tick(1);
    expect(blocks()).toHaveLength(2);
    tick(STEP_MS);
    expect(blocks()).toHaveLength(3);
    expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
    tick(STEP_MS * 5);
    expect(blocks()).toHaveLength(3);
    expect(screen.getByText("Revealed 3 of 3")).toBeInTheDocument();
  });

  it("pauses", () => {
    click("Play");
    tick(STEP_MS);
    expect(blocks()).toHaveLength(2);
    click("Pause");
    tick(STEP_MS * 5);
    expect(blocks()).toHaveLength(2);
  });

  it("steps one block at a time and disables Step at the end", () => {
    click("Step");
    expect(blocks()).toHaveLength(1);
    click("Step");
    click("Step");
    expect(blocks()).toHaveLength(3);
    expect(screen.getByRole("button", { name: "Step" })).toBeDisabled();
  });

  it("step pauses a running replay", () => {
    click("Play");
    click("Step");
    expect(blocks()).toHaveLength(2);
    tick(STEP_MS * 3);
    expect(blocks()).toHaveLength(2);
  });

  it.each([
    ["2x", 2],
    ["4x", 4],
  ])("speed %s shortens the interval", (name, factor) => {
    click(name);
    expect(screen.getByRole("button", { name })).toHaveAttribute("aria-pressed", "true");
    click("Play");
    tick(STEP_MS / factor - 1);
    expect(blocks()).toHaveLength(1);
    tick(1);
    expect(blocks()).toHaveLength(2);
  });

  it("restarts from the beginning and can play again after finishing", () => {
    click("Show all");
    expect(blocks()).toHaveLength(3);
    click("Restart");
    expect(blocks()).toHaveLength(0);
    click("Show all");
    click("Play");
    expect(blocks()).toHaveLength(1);
  });
});

describe("RitualReplay with prefers-reduced-motion", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    stubReducedMotion(true);
    render(<RitualReplay timeline={userena} patch={null} />);
  });

  it("shows every block at once and offers no timed player", () => {
    expect(blocks()).toHaveLength(3);
    expect(screen.getByText(/Reduced motion is on/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Play" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Step" })).toBeNull();
  });

  it("keeps the log content readable", () => {
    expect(screen.getByRole("log")).toHaveTextContent("Attempt 2: py2to3");
  });
});

describe("RitualReplay without reduced motion preference", () => {
  it("uses the player when matchMedia reports no preference", () => {
    stubReducedMotion(false);
    render(<RitualReplay timeline={userena} patch={null} />);
    expect(blocks()).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
  });
});

describe("smoke-stage wording", () => {
  it("explains a reverted smoke-stage patch and a regression", () => {
    const base = { failureFingerprint: null, patch: null, progress: false, reverted: true } as const;
    const ok = { installExit: 0, compileExit: 0, timedOut: false, durationS: 1, primaryCause: null };
    const bad = { installExit: 1, compileExit: 0, timedOut: false, durationS: 1, primaryCause: "package-not-found" };
    const timeline = {
      attempts: [
        { ...base, number: 1, fixerId: "llm-patch", build: ok, regressed: false, smoke: { kind: "exec" as const, ok: false } },
        { ...base, number: 2, fixerId: "llm-patch", build: bad, regressed: true, smoke: null },
      ],
      noops: [],
      boot: null,
      outcome: null,
    };
    render(<RitualReplay timeline={timeline} patch={null} />);
    click("Show all");
    expect(screen.getByText(/the build passes, but the smoke test fails the same way/)).toBeInTheDocument();
    expect(screen.getByText(/this patch broke an earlier stage/)).toBeInTheDocument();
    expect(screen.getByText(/Smoke test \(exec\): failed/)).toBeInTheDocument();
  });
});
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import indexFixture from "../__fixtures__/index.json";
import userenaRaw from "../__fixtures__/django-userena.events.jsonl?raw";
import gargoyleRaw from "../__fixtures__/gargoyle.events.jsonl?raw";
import openDataRaw from "../__fixtures__/open-data-catalog.events.jsonl?raw";
import pyechartsRaw from "../__fixtures__/pyecharts-app.events.jsonl?raw";
import { DataError, parseEventsJsonl, type TombData } from "../data";
import type { TombSummary } from "../types";
import { SCORE_NOTE } from "../components/AutopsySection";
import { TombPage } from "./TombPage";

const tombs = indexFixture as unknown as TombSummary[];
const RAW: Record<string, string> = {
  "django-userena": userenaRaw,
  gargoyle: gargoyleRaw,
  "open-data-catalog": openDataRaw,
  "pyecharts-app": pyechartsRaw,
};

function tombData(id: string, extra: Partial<TombData> = {}): TombData {
  return {
    summary: tombs.find((t) => t.id === id)!,
    events: parseEventsJsonl(RAW[id]!),
    patch: null,
    autopsy: null,
    ...extra,
  };
}

function renderTomb(id: string, extra: Partial<TombData> = {}) {
  return render(<TombPage id={id} load={() => Promise.resolve(tombData(id, extra))} nowYear={2026} />);
}

function stubClipboard(writeText: (t: string) => Promise<void>) {
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("TombPage sections", () => {
  it("renders the four sections for a partial tomb", async () => {
    renderTomb("gargoyle");
    expect(await screen.findByRole("heading", { level: 1, name: "gargoyle" })).toBeInTheDocument();
    for (const name of [/autopsy/i, "The Ritual", "Outcome", "Certificate"]) {
      expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: /back to the graveyard/i })).toHaveAttribute("href", "#/");
  });

  it("shows a loading status, then an error for an unknown tomb", async () => {
    const load = () => Promise.reject(new DataError("not-found", "demo-data/x/summary.json", "Not found: demo-data/x/summary.json", 404));
    render(<TombPage id="x" load={load} />);
    expect(screen.getByRole("status")).toHaveTextContent(/opening the tomb/i);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent('There is no recorded tomb called "x".');
    expect(alert).toHaveTextContent("Not found: demo-data/x/summary.json");
  });

  it("shows a generic error for other failures", async () => {
    render(<TombPage id="x" load={() => Promise.reject(new DataError("invalid-json", "u", "u is not valid JSON"))} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("This tomb could not be opened.");
  });
});

describe("Autopsy section", () => {
  it("explains the cause, evidence, last commit, repo link and pinned commit", async () => {
    renderTomb("gargoyle");
    const section = (await screen.findByRole("heading", { name: /autopsy/i })).closest("section")!;
    const s = within(section);
    expect(s.getByText("python2-syntax")).toBeInTheDocument();
    expect(s.getByText(/written in Python 2/)).toBeInTheDocument();
    expect(s.getByText(/multiple exception types must be parenthesized/)).toBeInTheDocument();
    expect(s.getByText("2016-02-23")).toBeInTheDocument();
    expect(s.getByRole("link", { name: "disqus/gargoyle" })).toHaveAttribute("href", "https://github.com/disqus/gargoyle");
    const sha = tombs.find((t) => t.id === "gargoyle")!.sha;
    expect(s.getByRole("link", { name: sha })).toHaveAttribute("href", `https://github.com/disqus/gargoyle/tree/${sha}`);
  });

  it("handles a missing autopsy.json: no score, no signals, no estimate caption", async () => {
    renderTomb("gargoyle", { autopsy: null });
    const section = (await screen.findByRole("heading", { name: /autopsy/i })).closest("section")!;
    expect(within(section).getByText(/No autopsy report was recorded/)).toBeInTheDocument();
    expect(within(section).queryByText(/estimated before the Ritual/)).toBeNull();
    expect(within(section).queryByRole("heading", { name: "Signals" })).toBeNull();
  });

  it("shows score (captioned as an estimate) and signals when autopsy.json exists", async () => {
    renderTomb("gargoyle", {
      autopsy: {
        score: 80,
        grade: "GOOD",
        score_explanation: "base=80 (GOOD) +10 (runnable) -10 (stale: 3933 days)",
        signals: [{ cause: "python2-syntax", evidence: ["SyntaxError: boom"] }],
      },
    });
    const section = (await screen.findByRole("heading", { name: /autopsy/i })).closest("section")!;
    const s = within(section);
    expect(s.getByText("80")).toBeInTheDocument();
    expect(s.getByText("estimated before the Ritual")).toBeInTheDocument();
    expect(s.getByText(SCORE_NOTE)).toBeInTheDocument();
    expect(s.getByText(/base=80 \(GOOD\)/)).toBeInTheDocument();
    expect(s.getByRole("heading", { name: "Signals" })).toBeInTheDocument();
    expect(s.getAllByText("SyntaxError: boom").length).toBeGreaterThan(0);
  });

  it("accepts an autopsy wrapped as {report: ...}", async () => {
    renderTomb("gargoyle", { autopsy: { report: { score: 55, signals: [] } } });
    expect(await screen.findByText("55")).toBeInTheDocument();
    expect(screen.getByText("estimated before the Ritual")).toBeInTheDocument();
  });
});

describe("Outcome section", () => {
  const outcome = async (id: string, extra: Partial<TombData> = {}) => {
    renderTomb(id, extra);
    return within((await screen.findByRole("heading", { name: "Outcome" })).closest("section")!);
  };

  it("exec success: full label and the honest meaning", async () => {
    const o = await outcome("django-userena");
    expect(o.getByText("Resurrected (library: install, compile, import smoke test)")).toBeInTheDocument();
    expect(
      o.getByText("The project installs, compiles and passes an import smoke test; this does not mean an app was served."),
    ).toBeInTheDocument();
    expect(o.queryByRole("heading", { name: /boot log/i })).toBeNull();
  });

  it("partial after a failed boot: where it stopped, why, and the boot log tail", async () => {
    const o = await outcome("gargoyle");
    expect(o.getByText("Partially resurrected (installs and compiles)")).toBeInTheDocument();
    expect(o.getByText(/stopped at the boot check/)).toBeInTheDocument();
    expect(o.getAllByText(/cannot import name 'get_cache'/).length).toBeGreaterThan(0);
    expect(o.getByRole("heading", { name: /boot log/i })).toBeInTheDocument();
    expect(o.getByLabelText("Boot log tail")).toHaveTextContent("Traceback");
  });

  it("partial where the boot never ran", async () => {
    const o = await outcome("pyecharts-app");
    expect(o.getByText(/boot step, which never started/)).toBeInTheDocument();
    expect(o.getAllByText(/boot not configured for this tomb/).length).toBeGreaterThan(0);
    expect(o.queryByRole("heading", { name: /boot log/i })).toBeNull();
  });

  it("failed: the label and the stop reason", async () => {
    const o = await outcome("open-data-catalog");
    expect(o.getByText("Stayed dead")).toBeInTheDocument();
    expect(o.getByText(/The ritual ended without a working build\. Stop reason: no fixer left/)).toBeInTheDocument();
  });

  it("offers downloads with relative URLs", async () => {
    const o = await outcome("gargoyle");
    for (const f of ["patch.diff", "changelog.md", "recipe.json"]) {
      const link = o.getByRole("link", { name: f });
      expect(link).toHaveAttribute("href", `demo-data/gargoyle/${f}`);
      expect(link).toHaveAttribute("download", f);
    }
  });

  it("notes an empty patch.diff", async () => {
    const o = await outcome("pyecharts-app", { patch: "" });
    expect(o.getByText(/patch\.diff is empty/)).toBeInTheDocument();
  });
});

describe("Certificate", () => {
  it("appears for resurrected and partial tombs with years dead, fixes and the full label", async () => {
    renderTomb("django-userena");
    const card = within(await screen.findByRole("group", { name: /certificate of resurrection for django-userena/i }));
    expect(card.getByText("10 years (last commit 2016)")).toBeInTheDocument();
    expect(card.getByText("relax-pins")).toBeInTheDocument();
    expect(card.getByText("py2to3")).toBeInTheDocument();
    expect(card.getByText("Resurrected (library: install, compile, import smoke test)")).toBeInTheDocument();
  });

  it("titles a partial certificate honestly", async () => {
    renderTomb("gargoyle");
    expect(await screen.findByRole("group", { name: /certificate of partial resurrection/i })).toBeInTheDocument();
  });

  it("is absent for a tomb that stayed dead", async () => {
    renderTomb("open-data-catalog");
    await screen.findByRole("heading", { name: "Outcome" });
    expect(screen.queryByRole("heading", { name: "Certificate" })).toBeNull();
    expect(screen.queryByRole("button", { name: /copy certificate/i })).toBeNull();
  });

  it("copies a plain-text version to the clipboard", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    stubClipboard(writeText);
    renderTomb("django-userena");
    fireEvent.click(await screen.findByRole("button", { name: /copy certificate as text/i }));
    await waitFor(() => expect(screen.getByText("Copied to the clipboard.")).toBeInTheDocument());
    const text = (writeText.mock.calls[0] as unknown as [string])[0];
    expect(text).toContain("CERTIFICATE OF RESURRECTION");
    expect(text).toContain("Project: django-userena");
    expect(text).toContain("- py2to3: ");
    expect(text).toContain("Outcome: Resurrected (library: install, compile, import smoke test)");
    expect(text).not.toMatch(/<[a-z]+/);
  });

  it("falls back to selectable text when the clipboard is unavailable", async () => {
    stubClipboard(() => Promise.reject(new Error("denied")));
    renderTomb("gargoyle");
    fireEvent.click(await screen.findByRole("button", { name: /copy certificate as text/i }));
    const box = await screen.findByLabelText("Certificate text");
    expect((box as HTMLTextAreaElement).value).toContain("CERTIFICATE OF PARTIAL RESURRECTION");
    expect(screen.getByText(/Could not copy automatically/)).toBeInTheDocument();
  });
});

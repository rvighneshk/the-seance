import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { compareOutcomes, filesChanged, verdict } from "../compare";
import type { TombData } from "../data";
import indexFixture from "../__fixtures__/index.json";
import type { TombSummary } from "../types";
import { TombPage } from "./TombPage";

const base = (indexFixture as unknown as TombSummary[]).find((t) => t.id === "gargoyle")!;
const llmSummary: TombSummary = {
  ...base,
  outcome: "failed",
  label: "Stayed dead",
  attempts: 3,
  fixers: ["llm-patch", "llm-patch", "llm-patch"],
  mode: "llm-only",
  files_changed: 2,
  llm_calls: 3,
  llm_calls_ok: 2,
  reason: "no fixer left (tried: llm-patch)",
};
const patchText = "diff --git a/requirements.txt b/requirements.txt\n--- a/requirements.txt\n+++ b/requirements.txt\n@@ -1 +1 @@\n-Django==1.4\n+Django==1.11.29\n";

function data(extra: Partial<TombData>): TombData {
  return { summary: { ...base, has_llm: true, files_changed: 1 }, events: [], patch: patchText, autopsy: null, ...extra };
}

describe("comparison", () => {
  it("ranks outcomes without breaking ties", () => {
    expect(compareOutcomes("partial", "failed")).toBe("seance");
    expect(compareOutcomes("failed", "succeeded")).toBe("llm");
    expect(compareOutcomes("partial", "partial")).toBe("tie");
  });

  it("verdict names the side that got further, or says both ended the same way", () => {
    expect(verdict(base, llmSummary)).toMatch(/deterministic fixers got further/);
    expect(verdict(llmSummary, base)).toMatch(/LLM got further/);
    expect(verdict(base, base)).toContain(base.label);
  });

  it("counts files from the exporter, else from the diff, else unknown", () => {
    expect(filesChanged({ ...base, files_changed: 5 }, null)).toBe(5);
    expect(filesChanged({ ...base, files_changed: undefined }, patchText)).toBe(1);
    expect(filesChanged({ ...base, files_changed: undefined }, null)).toBeNull();
  });
});

describe("ComparisonSection on the tomb page", () => {
  it("shows both sides with outcomes, facts, model calls and patches", async () => {
    render(<TombPage id="gargoyle" load={() => Promise.resolve(data({ llm: { summary: llmSummary, patch: patchText } }))} nowYear={2026} />);
    const section = await screen.findByRole("region", { name: "The Séance vs the LLM" });
    expect(within(section).getByText(/deterministic fixers got further/)).toBeInTheDocument();
    const seance = within(section).getByRole("article", { name: "The Séance" });
    const llm = within(section).getByRole("article", { name: "LLM only" });
    expect(within(seance).getByText(base.label)).toBeInTheDocument();
    expect(within(llm).getByText("Stayed dead")).toBeInTheDocument();
    expect(within(llm).getByText("3 sent, 2 usable")).toBeInTheDocument();
    expect(within(llm).getByText("llm-patch, llm-patch, llm-patch")).toBeInTheDocument();
    expect(within(seance).queryByText("Model calls")).toBeNull();
    expect(within(llm).getByLabelText("Patch from LLM only")).toHaveTextContent("+Django==1.11.29");
    expect(within(section).getByText(/model output varies between runs/)).toBeInTheDocument();
  });

  it("is absent when no LLM run was recorded", async () => {
    render(<TombPage id="gargoyle" load={() => Promise.resolve(data({}))} nowYear={2026} />);
    await screen.findByRole("heading", { name: "Outcome" });
    expect(screen.queryByRole("region", { name: "The Séance vs the LLM" })).toBeNull();
  });

  it("says so, with the reason, when the LLM run could not be read", async () => {
    render(<TombPage id="gargoyle" load={() => Promise.resolve(data({ llm: null, llmError: "Not found: demo-data/gargoyle/llm/summary.json" }))} nowYear={2026} />);
    const section = await screen.findByRole("region", { name: "The Séance vs the LLM" });
    expect(within(section).getByRole("alert")).toHaveTextContent("Not found: demo-data/gargoyle/llm/summary.json");
  });

  it("handles an LLM run with no patch", async () => {
    render(<TombPage id="gargoyle" load={() => Promise.resolve(data({ llm: { summary: llmSummary, patch: null } }))} nowYear={2026} />);
    const llm = await screen.findByRole("article", { name: "LLM only" });
    expect(within(llm).getByText("No patch was recorded.")).toBeInTheDocument();
  });
});

import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "../App";
import { DataError } from "../data";
import { parseHash } from "../router";
import { statCards, type Lesson, type Stats } from "../underTheHood";
import { PIPELINE, UnderTheHood } from "./UnderTheHood";

const stats: Stats = {
  note: "Counted from files.",
  backend: { test_functions: 745, property_tests: 75, golden_log_fixtures: 13 },
  kiro: {
    specs: { a: { done: 1, total: 2 }, b: { done: 2, total: 3 }, c: { done: 3, total: 4 } },
    spec_tasks_done: 67,
    spec_tasks_total: 88,
    steering_docs: 5,
    hooks: 1,
    journal_entries: 51,
    credits_recorded: 113.95,
  },
};
const lessons: Lesson[] = [
  { title: "First", what_happened: "It broke.", why_it_matters: "Matters one.", kiro_feature: "Specs" },
  { title: "Second", what_happened: "It healed.", why_it_matters: "Matters two.", kiro_feature: "Agent hooks" },
];
const missing = (name: string) => () => Promise.reject(new DataError("not-found", name, `Not found: ${name}`, 404));

describe("UnderTheHood", () => {
  it("renders the stat numbers and the approximate caption", async () => {
    render(<UnderTheHood loadStats={() => Promise.resolve(stats)} loadLessons={() => Promise.resolve(lessons)} />);
    expect(await screen.findByText("67 of 88")).toBeInTheDocument();
    for (const v of ["3", "5", "1", "75", "13", "745", "51", "113.95"]) {
      expect(screen.getAllByText(v).length).toBeGreaterThan(0);
    }
    expect(screen.getByText(/Counted from files\. These numbers are approximate/)).toBeInTheDocument();
  });

  it("renders one card per lesson with its Kiro feature tag", async () => {
    render(<UnderTheHood loadStats={() => Promise.resolve(stats)} loadLessons={() => Promise.resolve(lessons)} />);
    const cards = await screen.findAllByRole("article");
    expect(cards).toHaveLength(2);
    expect(within(cards[1]!).getByRole("heading", { name: "Second" })).toBeInTheDocument();
    expect(within(cards[1]!).getByText("It healed.", { exact: false })).toBeInTheDocument();
    expect(within(cards[1]!).getByText("Matters two.", { exact: false })).toBeInTheDocument();
    expect(within(cards[1]!).getByText("Agent hooks")).toBeInTheDocument();
  });

  it("explains a missing stats.json and lessons.json and still shows the static sections", async () => {
    render(<UnderTheHood loadStats={missing("stats.json")} loadLessons={missing("lessons.json")} />);
    const alerts = await screen.findAllByRole("alert");
    expect(alerts).toHaveLength(2);
    expect(alerts[0]).toHaveTextContent("stats.json");
    expect(alerts[1]).toHaveTextContent("lessons.json");
    expect(screen.getByRole("heading", { name: "Honest limits" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "How it stays safe" })).toBeInTheDocument();
  });

  it("gives every diagram step visible text, in order", () => {
    render(<UnderTheHood loadStats={() => new Promise(() => {})} loadLessons={() => new Promise(() => {})} />);
    const steps = within(screen.getByRole("list", { name: "Pipeline" })).getAllByRole("listitem");
    expect(steps).toHaveLength(5);
    expect(PIPELINE.map((s) => s.name)).toEqual(["Summon", "Autopsy", "Ritual", "Smoke test", "Artifacts"]);
    steps.forEach((li, i) => {
      expect(within(li).getByRole("heading", { name: PIPELINE[i]!.name })).toBeInTheDocument();
      expect(li.textContent!.length).toBeGreaterThan(PIPELINE[i]!.name.length + 10);
    });
  });

  it("marks the page as current and links to the graveyard and the repository", () => {
    render(<UnderTheHood loadStats={() => new Promise(() => {})} loadLessons={() => new Promise(() => {})} />);
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Under the hood" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Graveyard" })).toHaveAttribute("href", "#/");
    expect(within(nav).getByRole("link", { name: /github/i }).getAttribute("href")).toMatch(/^https:\/\/github\.com\//);
  });
});

describe("routing and helpers", () => {
  it("parses #/under-the-hood", () => {
    expect(parseHash("#/under-the-hood")).toEqual({ name: "under-the-hood" });
    expect(parseHash("#/under-the-hood/")).toEqual({ name: "under-the-hood" });
  });

  it("App shows the page when the hash is #/under-the-hood", () => {
    window.location.hash = "#/under-the-hood";
    render(<App />);
    expect(screen.getByRole("heading", { level: 1, name: "Under the hood" })).toBeInTheDocument();
    window.location.hash = "";
  });

  it("statCards reports unknown instead of zero for missing fields", () => {
    const cards = statCards({});
    expect(cards).toHaveLength(9);
    expect(cards.every((c) => c.value === "unknown")).toBe(true);
  });
});

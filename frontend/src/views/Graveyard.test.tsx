import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import indexFixture from "../__fixtures__/index.json";
import { DataError } from "../data";
import { deadSinceYear, formatAttempts, formatDuration, sortTombs } from "../format";
import type { TombSummary } from "../types";
import { Graveyard, SCOPE_NOTE, TAGLINE } from "./Graveyard";

const tombs = indexFixture as unknown as TombSummary[];
const ok = (data: TombSummary[]) => () => Promise.resolve(data);

describe("Graveyard", () => {
  it("shows the header, tagline and honest scope note", async () => {
    render(<Graveyard load={ok(tombs)} />);
    expect(screen.getByRole("heading", { level: 1, name: "The Séance" })).toBeInTheDocument();
    expect(screen.getByText(TAGLINE)).toBeInTheDocument();
    expect(screen.getByText(SCOPE_NOTE)).toBeInTheDocument();
    expect(await screen.findAllByRole("article")).toHaveLength(tombs.length);
  });

  it("shows a loading status first", () => {
    render(<Graveyard load={() => new Promise(() => {})} />);
    expect(screen.getByRole("status")).toHaveTextContent(/raising the tombstones/i);
  });

  it("orders resurrected, then partial, then stayed dead", async () => {
    render(<Graveyard load={ok(tombs)} />);
    const cards = await screen.findAllByRole("article");
    const names = cards.map((c) => within(c).getByRole("heading").textContent);
    expect(names).toEqual(["django-userena", "gargoyle", "pyecharts-app", "channels-example", "Open-Data-Catalog"]);
  });

  it("shows each outcome label in full", async () => {
    render(<Graveyard load={ok(tombs)} />);
    await screen.findAllByRole("article");
    expect(screen.getByText("Resurrected (library: install, compile, import smoke test)")).toBeInTheDocument();
    expect(screen.getAllByText("Partially resurrected (installs and compiles)")).toHaveLength(2);
    expect(screen.getAllByText("Stayed dead")).toHaveLength(2);
  });

  it("renders year, cause, fixer chips, attempts, duration and a link on a card", async () => {
    render(<Graveyard load={ok(tombs)} />);
    const cards = await screen.findAllByRole("article");
    const userena = cards[0]!;
    expect(within(userena).getByText("dead since 2016")).toBeInTheDocument();
    expect(within(userena).getByText(/packaging-breakage/)).toBeInTheDocument();
    const chips = within(within(userena).getByRole("list", { name: /fixers applied/i })).getAllByRole("listitem");
    expect(chips.map((c) => c.textContent)).toEqual(["relax-pins", "py2to3"]);
    expect(within(userena).getByText("2 attempts · 4 min 19 s")).toBeInTheDocument();
    const link = within(userena).getByRole("link", { name: /visit the tomb\s+of\s+django-userena/i });
    expect(link).toHaveAttribute("href", "#/tomb/django-userena");
  });

  it("gives every card a link to its own tomb", async () => {
    render(<Graveyard load={ok(tombs)} />);
    await screen.findAllByRole("article");
    const hrefs = within(screen.getByRole("list", { name: "Tombs" })).getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(hrefs.sort()).toEqual(tombs.map((t) => `#/tomb/${t.id}`).sort());
  });

  it("marks outcomes with an icon as well as colour", async () => {
    const { container } = render(<Graveyard load={ok(tombs)} />);
    await screen.findAllByRole("article");
    const icons = [...container.querySelectorAll(".badge__icon")].map((i) => i.getAttribute("data-outcome"));
    expect(container.querySelectorAll(".badge__icon svg")).toHaveLength(5);
    expect(icons).toEqual(["succeeded", "partial", "partial", "failed", "failed"]);
  });

  it("shows an error state with the reason", async () => {
    const load = () => Promise.reject(new DataError("not-found", "demo-data/index.json", "Not found: demo-data/index.json", 404));
    render(<Graveyard load={load} />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The graveyard could not be opened.");
    expect(alert).toHaveTextContent("Not found: demo-data/index.json");
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("shows an empty state when index.json has no tombs", async () => {
    render(<Graveyard load={ok([])} />);
    expect(await screen.findByText(/graveyard is empty/i)).toBeInTheDocument();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("handles a tomb with no fixers and no last commit", async () => {
    const bare = { ...tombs[0]!, fixers: [], last_commit: null, cause_of_death: null, duration_s: null, attempts: 1 };
    render(<Graveyard load={ok([bare])} />);
    const card = await screen.findByRole("article");
    expect(within(card).getByText("no fixers applied")).toBeInTheDocument();
    expect(within(card).getByText("dead since an unknown year")).toBeInTheDocument();
    expect(within(card).getByText("1 attempt · duration unknown")).toBeInTheDocument();
  });
});

describe("format helpers", () => {
  it("reads the year without time zone shifts", () => {
    expect(deadSinceYear("2014-01-01T00:30:00+14:00")).toBe("2014");
    expect(deadSinceYear(null)).toBeNull();
  });

  it("formats durations and attempts", () => {
    expect(formatDuration(50.56)).toBe("50.6 s");
    expect(formatDuration(258.9)).toBe("4 min 19 s");
    expect(formatAttempts(1)).toBe("1 attempt");
  });

  it("sortTombs does not mutate its input", () => {
    const copy = [...tombs];
    sortTombs(tombs);
    expect(tombs).toEqual(copy);
  });
});

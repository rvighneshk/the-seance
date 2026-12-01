import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { GRAVEYARD_HREF, parseHash, tombHref, useHashRoute } from "./router";

afterEach(() => {
  window.location.hash = "";
});

describe("parseHash", () => {
  it.each(["", "#", "#/", "/"])("maps %j to the graveyard", (hash) => {
    expect(parseHash(hash)).toEqual({ name: "graveyard" });
  });

  it("maps #/tomb/<id> to a tomb route", () => {
    expect(parseHash("#/tomb/gargoyle")).toEqual({ name: "tomb", id: "gargoyle" });
    expect(parseHash("#/tomb/gargoyle/")).toEqual({ name: "tomb", id: "gargoyle" });
  });

  it("decodes percent-encoded ids", () => {
    expect(parseHash("#/tomb/a%20b")).toEqual({ name: "tomb", id: "a b" });
  });

  it.each(["#/tomb", "#/tomb/", "#/tomb/a/b", "#/nope", "#/tomb/%E0%A4%A"])("maps %j to not-found", (hash) => {
    expect(parseHash(hash)).toEqual({ name: "not-found", hash });
  });

  it("round-trips hrefs built by tombHref", () => {
    for (const id of ["gargoyle", "a b", "x/y"]) {
      expect(parseHash(tombHref(id))).toEqual({ name: "tomb", id });
    }
    expect(parseHash(GRAVEYARD_HREF)).toEqual({ name: "graveyard" });
  });
});

describe("useHashRoute", () => {
  it("follows hashchange events", () => {
    window.location.hash = "#/tomb/gargoyle";
    const { result } = renderHook(() => useHashRoute());
    expect(result.current).toEqual({ name: "tomb", id: "gargoyle" });

    act(() => {
      window.location.hash = "#/";
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(result.current).toEqual({ name: "graveyard" });
  });
});

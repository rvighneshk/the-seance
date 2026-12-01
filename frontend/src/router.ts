import { useMemo, useSyncExternalStore } from "react";

export type Route =
  | { name: "graveyard" }
  | { name: "tomb"; id: string }
  | { name: "under-the-hood" }
  | { name: "not-found"; hash: string };

export const GRAVEYARD_HREF = "#/";
export const UNDER_THE_HOOD_HREF = "#/under-the-hood";
export const tombHref = (id: string): string => `#/tomb/${encodeURIComponent(id)}`;

/** Parse a location hash such as "", "#/", "#/tomb/gargoyle". */
export function parseHash(hash: string): Route {
  const path = hash.replace(/^#/, "");
  if (path === "" || path === "/") return { name: "graveyard" };
  const parts = path.replace(/^\//, "").replace(/\/$/, "").split("/");
  if (parts.length === 1 && parts[0] === "under-the-hood") return { name: "under-the-hood" };
  if (parts.length === 2 && parts[0] === "tomb" && parts[1]) {
    try {
      return { name: "tomb", id: decodeURIComponent(parts[1]) };
    } catch {
      // malformed percent-encoding falls through to not-found
    }
  }
  return { name: "not-found", hash };
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

const getHash = (): string => window.location.hash;

export function useHashRoute(): Route {
  const hash = useSyncExternalStore(subscribe, getHash, () => "");
  return useMemo(() => parseHash(hash), [hash]);
}

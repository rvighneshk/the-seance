import { useEffect, useMemo, useState } from "react";
import { GhostIcon } from "../components/icons";
import { SiteNav } from "../components/SiteNav";
import { TombCard } from "../components/TombCard";
import { DataError, fetchIndex } from "../data";
import { sortTombs } from "../format";
import type { TombSummary } from "../types";

type State =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; tombs: TombSummary[] };

export const TAGLINE = "Summon dead repos back to life";
export const SCOPE_NOTE = "Recorded runs on curated tombs; run the Ritual locally for live mode.";

function describeError(err: unknown): string {
  if (err instanceof DataError) return err.message;
  return err instanceof Error ? err.message : String(err);
}

export function Graveyard({ load = fetchIndex }: { load?: () => Promise<TombSummary[]> }) {
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    load().then(
      (tombs) => {
        if (cancelled) return;
        if (!Array.isArray(tombs)) {
          setState({ status: "error", message: "demo-data/index.json is not a list of tombs" });
        } else {
          setState({ status: "ready", tombs });
        }
      },
      (err: unknown) => {
        if (!cancelled) setState({ status: "error", message: describeError(err) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [load]);

  const sorted = useMemo(() => (state.status === "ready" ? sortTombs(state.tombs) : []), [state]);

  return (
    <>
      <header className="site-header">
        <SiteNav current="graveyard" />
        <GhostIcon className="ghost-float" />
        <h1 className="site-header__title">The Séance</h1>
        <p className="site-header__tagline">{TAGLINE}</p>
        <p className="site-header__note">{SCOPE_NOTE}</p>
      </header>
      <main id="main" className="graveyard" aria-labelledby="graveyard-heading">
        <h2 id="graveyard-heading" className="visually-hidden">
          The Graveyard
        </h2>
        {state.status === "loading" && (
          <p role="status" className="notice">
            Raising the tombstones…
          </p>
        )}
        {state.status === "error" && (
          <div role="alert" className="notice notice--error">
            <p>The graveyard could not be opened.</p>
            <p className="notice__detail">{state.message}</p>
          </div>
        )}
        {state.status === "ready" && sorted.length === 0 && (
          <p role="status" className="notice">
            The graveyard is empty. No recorded tombs were found in index.json.
          </p>
        )}
        {state.status === "ready" && sorted.length > 0 && (
          <ul className="tomb-grid" aria-label="Tombs">
            {sorted.map((t) => (
              <li key={t.id}>
                <TombCard tomb={t} />
              </li>
            ))}
          </ul>
        )}
      </main>
    </>
  );
}

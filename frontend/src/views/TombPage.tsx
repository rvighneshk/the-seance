import { useEffect, useMemo, useState } from "react";
import { AutopsySection } from "../components/AutopsySection";
import { CertificateCard } from "../components/CertificateCard";
import { OutcomeSection } from "../components/OutcomeSection";
import { RitualReplay } from "../components/RitualReplay";
import { fixesFrom, hasCertificate } from "../certificate";
import { DataError, loadTomb, type TombData } from "../data";
import { evidenceLine, readAutopsy } from "../plain";
import { ArrowLeftIcon } from "../components/icons";
import { ComparisonSection } from "../components/ComparisonSection";
import { SiteNav } from "../components/SiteNav";
import { GRAVEYARD_HREF } from "../router";
import { groupAttempts } from "../timeline";

type State =
  | { status: "loading" }
  | { status: "error"; message: string; notFound: boolean }
  | { status: "ready"; data: TombData };

export function TombPage({
  id,
  load = loadTomb,
  nowYear,
}: {
  id: string;
  load?: (id: string) => Promise<TombData>;
  nowYear?: number;
}) {
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    load(id).then(
      (data) => {
        if (!cancelled) setState({ status: "ready", data });
      },
      (err: unknown) => {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : String(err);
        setState({ status: "error", message, notFound: err instanceof DataError && err.kind === "not-found" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [id, load]);

  return (
    <>
      <header className="site-header site-header--compact">
        <SiteNav current="tomb" />
        <p>
          <a className="back-link" href={GRAVEYARD_HREF}>
            <ArrowLeftIcon /> Back to the graveyard
          </a>
        </p>
        {state.status === "ready" && <h1 className="site-header__title">{state.data.summary.name}</h1>}
      </header>
      <main id="main" className="graveyard tomb-page">
        {state.status === "loading" && (
          <p role="status" className="notice">
            Opening the tomb…
          </p>
        )}
        {state.status === "error" && (
          <div role="alert" className="notice notice--error">
            <p>{state.notFound ? `There is no recorded tomb called "${id}".` : "This tomb could not be opened."}</p>
            <p className="notice__detail">{state.message}</p>
          </div>
        )}
        {state.status === "ready" && <TombBody data={state.data} nowYear={nowYear} />}
      </main>
    </>
  );
}

function TombBody({ data, nowYear }: { data: TombData; nowYear?: number }) {
  const { summary, events, patch, autopsy } = data;
  const timeline = useMemo(() => groupAttempts(events), [events]);
  const autopsyView = useMemo(() => readAutopsy(autopsy), [autopsy]);
  const evidence = useMemo(
    () => evidenceLine(autopsyView, events, timeline, summary),
    [autopsyView, events, timeline, summary],
  );
  return (
    <>
      <AutopsySection summary={summary} autopsy={autopsyView} evidence={evidence} />
      <section aria-labelledby="ritual-heading" className="panel">
        <h2 id="ritual-heading">The Ritual</h2>
        <RitualReplay timeline={timeline} patch={patch} />
      </section>
      <OutcomeSection summary={summary} timeline={timeline} patch={patch} />
      {(data.llm || data.llmError) && (
        <ComparisonSection seance={summary} seancePatch={patch} llm={data.llm ?? null} error={data.llmError ?? null} />
      )}
      {hasCertificate(summary) && (
        <CertificateCard tomb={summary} fixes={fixesFrom(timeline, summary)} nowYear={nowYear} />
      )}
    </>
  );
}

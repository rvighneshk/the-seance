import { useEffect, useState } from "react";
import { SiteNav } from "../components/SiteNav";
import { fetchLessons, fetchStats, statCards, type Lesson, type Stats } from "../underTheHood";

type Load<T> = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: T };

function useLoad<T>(load: () => Promise<T>): Load<T> {
  const [state, setState] = useState<Load<T>>({ status: "loading" });
  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    load().then(
      (data) => {
        if (!cancelled) setState({ status: "ready", data });
      },
      (err: unknown) => {
        if (!cancelled) setState({ status: "error", message: err instanceof Error ? err.message : String(err) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [load]);
  return state;
}

export interface PipelineStep {
  name: string;
  text: string;
}

export const PIPELINE: PipelineStep[] = [
  { name: "Summon", text: "Pick a curated repository, pinned to an exact commit." },
  { name: "Autopsy", text: "Read the first failing build and name the cause of death." },
  { name: "Ritual", text: "Fix, rebuild, repeat: apply one small patch, rebuild, and stop when nothing improves." },
  { name: "Smoke test", text: "Boot the app, or import the library, inside the container." },
  { name: "Artifacts", text: "Patch, changelog and certificate, labelled with what was verified." },
];

export const SAFETY: string[] = [
  "Builds run only in Docker, with all capabilities dropped, CPU, memory and process limits, and no secrets.",
  "The host only edits text files. It never runs code from a cloned repository.",
  "Git is never run inside a cloned repository.",
  "LLM use is optional, off by default, and never enabled on the hosted site.",
];

export const LIMITS: string[] = [
  "Curated tombs only. Arbitrary repositories are not run on the hosted site.",
  "This viewer shows recorded runs, not live ones.",
  "Each outcome label names what was verified, for example a library import rather than a booted app.",
  "Some tombs stay partially resurrected or dead.",
];

function Arrow() {
  return (
    <svg className="pipeline__arrow" viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false">
      <path d="M12 3v14m0 0l-5-5m5 5l5-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Message({ what, message }: { what: string; message: string }) {
  return (
    <div role="alert" className="notice notice--error">
      <p>{what}</p>
      <p className="notice__detail">{message}</p>
    </div>
  );
}

export function UnderTheHood({
  loadStats = fetchStats,
  loadLessons = fetchLessons,
}: {
  loadStats?: () => Promise<Stats>;
  loadLessons?: () => Promise<Lesson[]>;
}) {
  const stats = useLoad(loadStats);
  const lessons = useLoad(loadLessons);

  return (
    <>
      <header className="site-header site-header--compact">
        <SiteNav current="under-the-hood" />
        <h1 className="site-header__title">Under the hood</h1>
      </header>
      <main id="main" className="graveyard hood">
        <section aria-labelledby="hood-what">
          <h2 id="hood-what">What this project does</h2>
          <ol className="pipeline" aria-label="Pipeline">
            {PIPELINE.map((step, i) => (
              <li key={step.name} className="pipeline__step">
                {i > 0 && <Arrow />}
                <div className="pipeline__box">
                  <h3 className="pipeline__name">{step.name}</h3>
                  <p>{step.text}</p>
                </div>
              </li>
            ))}
          </ol>
          <p>Every repository runs only inside a locked-down container.</p>
          <p>Every result names what was verified, so a library that only imported is never called a running app.</p>
        </section>

        <section aria-labelledby="hood-safe">
          <h2 id="hood-safe">How it stays safe</h2>
          <ul className="hood__list">
            {SAFETY.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="hood-kiro">
          <h2 id="hood-kiro">Built with Kiro</h2>
          {stats.status === "loading" && (
            <p role="status" className="notice">
              Counting the candles...
            </p>
          )}
          {stats.status === "error" && <Message what="The Kiro numbers are not available (stats.json)." message={stats.message} />}
          {stats.status === "ready" && (
            <>
              <ul className="stat-grid">
                {statCards(stats.data).map((c) => (
                  <li key={c.label} className="stat-card">
                    <span className="stat-card__value">{c.value}</span>
                    <span className="stat-card__label">{c.label}</span>
                  </li>
                ))}
              </ul>
              <p className="hood__caption">
                {stats.data.note ? `${stats.data.note} ` : ""}These numbers are approximate.
              </p>
            </>
          )}
        </section>

        <section aria-labelledby="hood-lessons">
          <h2 id="hood-lessons">What testing taught us</h2>
          {lessons.status === "loading" && (
            <p role="status" className="notice">
              Reading the lessons...
            </p>
          )}
          {lessons.status === "error" && <Message what="The lessons are not available (lessons.json)." message={lessons.message} />}
          {lessons.status === "ready" && lessons.data.length === 0 && <p className="notice">No lessons were recorded.</p>}
          {lessons.status === "ready" && lessons.data.length > 0 && (
            <ul className="lesson-grid">
              {lessons.data.map((l) => (
                <li key={l.title}>
                  <article className="lesson-card">
                    <h3>{l.title}</h3>
                    <p>
                      <strong>What happened.</strong> {l.what_happened}
                    </p>
                    <p>
                      <strong>Why it matters.</strong> {l.why_it_matters}
                    </p>
                    <p className="chips">
                      <span className="chip">{l.kiro_feature}</span>
                    </p>
                  </article>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section aria-labelledby="hood-limits">
          <h2 id="hood-limits">Honest limits</h2>
          <ul className="hood__list">
            {LIMITS.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </section>
      </main>
    </>
  );
}

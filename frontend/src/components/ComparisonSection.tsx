import { sideFacts, verdict } from "../compare";
import type { LlmSide } from "../data";
import { formatAttempts, formatDuration } from "../format";
import type { TombSummary } from "../types";

function Side({
  title,
  note,
  summary,
  patch,
  extra,
}: {
  title: string;
  note: string;
  summary: TombSummary;
  patch: string | null;
  extra?: string;
}) {
  const facts = sideFacts(summary, patch);
  return (
    <article className="compare__side" aria-label={title}>
      <h3>{title}</h3>
      <p className="muted small">{note}</p>
      <p className={`outcome outcome--${summary.outcome}`}>{summary.label}</p>
      <dl className="facts">
        <dt>Attempts</dt>
        <dd>
          {formatAttempts(facts.attempts)} in {formatDuration(summary.duration_s)}
        </dd>
        <dt>Files changed</dt>
        <dd>{facts.filesChanged ?? "unknown"}</dd>
        <dt>Fixers used</dt>
        <dd>{facts.fixers.length > 0 ? facts.fixers.join(", ") : "none"}</dd>
        {extra !== undefined && (
          <>
            <dt>Model calls</dt>
            <dd>{extra}</dd>
          </>
        )}
        {summary.reason && (
          <>
            <dt>Reason</dt>
            <dd>
              <pre className="log">{summary.reason}</pre>
            </dd>
          </>
        )}
      </dl>
      {patch ? (
        <details>
          <summary>Show the patch</summary>
          <pre className="log diff__body" tabIndex={0} aria-label={`Patch from ${title}`}>
            {patch.split(/\r?\n/).map((line, i) => (
              <span key={i} className={line.startsWith("+") ? "diff__add" : line.startsWith("-") ? "diff__del" : undefined}>
                {line}
                {"\n"}
              </span>
            ))}
          </pre>
        </details>
      ) : (
        <p className="muted small">{patch === "" ? "No file edits were recorded." : "No patch was recorded."}</p>
      )}
    </article>
  );
}

export function ComparisonSection({
  seance,
  seancePatch,
  llm,
  error,
}: {
  seance: TombSummary;
  seancePatch: string | null;
  llm: LlmSide | null;
  error: string | null;
}) {
  return (
    <section aria-labelledby="compare-heading" className="panel compare">
      <h2 id="compare-heading">The Séance vs the LLM</h2>
      {llm === null ? (
        <div role="alert" className="notice notice--error">
          <p>The recorded LLM run could not be read.</p>
          {error && <p className="notice__detail">{error}</p>}
        </div>
      ) : (
        <>
          <p className="compare__verdict">{verdict(seance, llm.summary)}</p>
          <div className="compare__grid">
            <Side
              title="The Séance"
              note="Deterministic fixers first."
              summary={seance}
              patch={seancePatch}
            />
            <Side
              title="LLM only"
              note="Deterministic fixers switched off."
              summary={llm.summary}
              patch={llm.patch}
              extra={
                typeof llm.summary.llm_calls === "number"
                  ? `${llm.summary.llm_calls} sent, ${llm.summary.llm_calls_ok ?? 0} usable`
                  : "unknown"
              }
            />
          </div>
          <p className="muted small">
            Same repository, same pinned commit. Each side is one recorded run, and model output varies between runs.
            Outcome labels name what was verified, not how good the patch is.
          </p>
        </>
      )}
    </section>
  );
}

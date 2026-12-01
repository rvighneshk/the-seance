import { causePlain, commitDate, isGithubRepoUrl, type AutopsyView } from "../plain";
import type { TombSummary } from "../types";

/** The score is a prediction from the first failure only; the outcome is what actually happened. */
export const SCORE_NOTE =
  "Predicted from the first failure only: how fixable its cause usually is, whether the project can run, extra causes, and age. Later problems, such as an API removed from a dependency, only show up during the Ritual, so the outcome can differ.";

export function AutopsySection({
  summary,
  autopsy,
  evidence,
}: {
  summary: TombSummary;
  autopsy: AutopsyView | null;
  evidence: string | null;
}) {
  const linkable = isGithubRepoUrl(summary.url);
  const base = summary.url.replace(/\/$/, "");
  return (
    <section aria-labelledby="autopsy-heading" className="panel">
      <h2 id="autopsy-heading">Autopsy: the coroner's report</h2>
      <dl className="facts">
        <dt>Cause of death</dt>
        <dd>
          <code>{summary.cause_of_death ?? "unknown"}</code>
          <br />
          {causePlain(summary.cause_of_death)}
        </dd>
        <dt>Evidence</dt>
        <dd>{evidence ? <pre className="log">{evidence}</pre> : "No evidence line was recorded."}</dd>
        <dt>Last commit</dt>
        <dd>{commitDate(summary.last_commit)}</dd>
        <dt>Repository</dt>
        <dd>
          {linkable ? (
            <a href={summary.url} rel="noopener noreferrer">
              {summary.repo}
            </a>
          ) : (
            summary.repo
          )}
        </dd>
        <dt>Pinned commit</dt>
        <dd>
          {linkable ? (
            <a href={`${base}/tree/${summary.sha}`} rel="noopener noreferrer" className="mono">
              {summary.sha}
            </a>
          ) : (
            <span className="mono">{summary.sha}</span>
          )}
        </dd>
      </dl>
      {autopsy ? (
        <>
          <h3>Resurrectability</h3>
          {autopsy.score !== null ? (
            <>
              <p>
                <strong className="score">{autopsy.score}</strong>
                {autopsy.grade ? ` (${autopsy.grade})` : ""} <em>estimated before the Ritual</em>
              </p>
              <p className="muted small">{SCORE_NOTE}</p>
            </>
          ) : (
            <p className="muted">The autopsy has no score.</p>
          )}
          {autopsy.explanation && <p className="mono small">{autopsy.explanation}</p>}
          {autopsy.signals.length > 0 && (
            <>
              <h3>Signals</h3>
              <ul className="signals">
                {autopsy.signals.map((s, i) => (
                  <li key={`${s.cause}-${i}`}>
                    <code>{s.cause}</code>
                    {s.evidence.length > 0 && <pre className="log">{s.evidence.slice(0, 3).join("\n")}</pre>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      ) : (
        <p className="muted">No autopsy report was recorded for this tomb, so there is no resurrectability score.</p>
      )}
    </section>
  );
}

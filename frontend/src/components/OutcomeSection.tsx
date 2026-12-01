import { tombFileUrl } from "../data";
import { outcomeMeaning } from "../plain";
import type { Timeline } from "../timeline";
import type { TombSummary } from "../types";

const TAIL_LINES = 30;

export function OutcomeSection({
  summary,
  timeline,
  patch,
}: {
  summary: TombSummary;
  timeline: Timeline;
  patch: string | null;
}) {
  const boot = timeline.boot;
  const bootTail = timeline.outcome?.boot?.log_tail ?? boot?.logTail ?? [];
  const bootFailed = boot?.ok === false || timeline.outcome?.boot?.ok === false;
  const download = (file: string) => (
    <li>
      <a href={tombFileUrl(summary.id, file)} download={file}>
        {file}
      </a>
    </li>
  );
  return (
    <section aria-labelledby="outcome-heading" className="panel">
      <h2 id="outcome-heading">Outcome</h2>
      <p className={`outcome outcome--${summary.outcome}`}>{summary.label}</p>
      <dl className="facts">
        <dt>Reason</dt>
        <dd>{summary.reason ? <pre className="log">{summary.reason}</pre> : "No reason was recorded."}</dd>
        <dt>What this means</dt>
        <dd>{outcomeMeaning(summary, boot !== null)}</dd>
      </dl>
      {summary.outcome === "failed" && summary.final_failure?.evidence && (
        <>
          <h3>Last failure</h3>
          <pre className="log">{summary.final_failure.evidence}</pre>
        </>
      )}
      {bootFailed && bootTail.length > 0 && (
        <>
          <h3>Boot log (last {Math.min(TAIL_LINES, bootTail.length)} lines)</h3>
          <pre className="log" tabIndex={0} aria-label="Boot log tail">
            {bootTail.slice(-TAIL_LINES).join("\n")}
          </pre>
        </>
      )}
      <h3>Downloads</h3>
      <ul className="downloads">
        {download("patch.diff")}
        {download("changelog.md")}
        {download("recipe.json")}
      </ul>
      {patch === "" && (
        <p className="muted small">patch.diff is empty: no file edits were recorded. See recipe.json for the pip options.</p>
      )}
    </section>
  );
}

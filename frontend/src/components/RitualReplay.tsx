import { useEffect, useMemo, useState } from "react";
import { diffForFiles, excerpt, splitDiff, type FileDiff } from "../diff";
import { formatDuration } from "../format";
import { usePrefersReducedMotion } from "../hooks";
import type { AttemptBlock, BootBlock, NoopBlock, Timeline } from "../timeline";

export const STEP_MS = 1500;
export const SPEEDS = [1, 2, 4] as const;
export type Speed = (typeof SPEEDS)[number];
const DIFF_LINE_CAP = 300;

export type Step =
  | { kind: "attempt"; key: string; block: AttemptBlock }
  | { kind: "noops"; key: string; noops: NoopBlock[] }
  | { kind: "boot"; key: string; boot: BootBlock };

/** One replay step per attempt, then one for fixers that produced no patch, then the boot check. */
export function buildSteps(t: Timeline): Step[] {
  const steps: Step[] = t.attempts.map((block) => ({ kind: "attempt", key: `attempt-${block.number}`, block }));
  if (t.noops.length > 0) steps.push({ kind: "noops", key: "noops", noops: t.noops });
  if (t.boot) steps.push({ kind: "boot", key: "boot", boot: t.boot });
  return steps;
}

function DiffView({ files, label }: { files: FileDiff[]; label: string }) {
  const [open, setOpen] = useState(false);
  const id = `diff-${label}`;
  const view = useMemo(() => (open ? excerpt(files, DIFF_LINE_CAP) : null), [open, files]);
  const total = files.reduce((n, f) => n + f.lines, 0);
  return (
    <div className="diff">
      <button
        type="button"
        className="btn btn--small"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
      >
        {open ? "Hide diff" : `Show diff (${files.length} ${files.length === 1 ? "file" : "files"}, ${total} lines)`}
      </button>
      <div id={id}>
        {view && (
          <>
            <p className="muted small">
              Taken from the combined patch.diff, so a file may also include edits from other attempts.
            </p>
            <pre className="log diff__body" tabIndex={0} aria-label="Diff">
              {view.lines.map((line, i) => (
                <span
                  key={i}
                  className={line.startsWith("+") ? "diff__add" : line.startsWith("-") ? "diff__del" : undefined}
                >
                  {line}
                  {"\n"}
                </span>
              ))}
            </pre>
            {view.truncated && (
              <p className="muted small">
                Showing the first {DIFF_LINE_CAP} of {view.total} lines. Download patch.diff for the rest.
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function BuildLine({ block }: { block: AttemptBlock }) {
  const b = block.build;
  if (!b) return <p className="muted">No build result was recorded for this attempt.</p>;
  const clean = b.installExit === 0 && b.compileExit === 0 && !b.timedOut;
  return (
    <>
      <p className={`build ${clean ? "build--ok" : "build--bad"}`}>
        <span aria-hidden="true">{clean ? "✓" : "✕"} </span>
        <span className="mono">
          install exit {b.installExit} · compile exit {b.compileExit} · {formatDuration(b.durationS)}
        </span>
        {b.timedOut && <strong> · timed out</strong>}
      </p>
      <p className="muted small">
        {b.primaryCause ? `Remaining failure: ${b.primaryCause}` : "No build failure remains."}
      </p>
    </>
  );
}

function Progress({ block }: { block: AttemptBlock }) {
  const b = block.build;
  const clean = !!b && b.installExit === 0 && b.compileExit === 0 && !b.timedOut;
  let text: string;
  let cls = "progress--none";
  if (block.progress === true) {
    text = "✓ Progress: the failure changed, so this patch moved the build forward.";
    cls = "progress--yes";
  } else if (block.progress === false && block.regressed) {
    text = "✕ No progress: this patch broke an earlier stage of the build.";
    cls = "progress--no";
  } else if (block.progress === false && block.smoke && clean) {
    text = "✕ No progress: the build passes, but the smoke test fails the same way.";
    cls = "progress--no";
  } else if (block.progress === false) {
    text = "✕ No progress: the same failure is still there.";
    cls = "progress--no";
  } else if (clean) {
    text = "✓ The build is clean.";
    cls = "progress--yes";
  } else {
    text = "– No progress verdict was recorded.";
  }
  return (
    <p className={`progress ${cls}`}>
      {text}
      {block.reverted && " The patch was reverted."}
    </p>
  );
}

function AttemptStep({ block, diffs }: { block: AttemptBlock; diffs: FileDiff[] | null }) {
  const patch = block.patch;
  const files = useMemo(() => (patch && diffs ? diffForFiles(diffs, patch.files) : []), [patch, diffs]);
  return (
    <article className="attempt" aria-label={`Attempt ${block.number}: ${block.fixerId}`}>
      <p className="flavor">The ritual calls on {block.fixerId}…</p>
      <h3 className="attempt__title">
        Attempt {block.number}: <code>{block.fixerId}</code>
      </h3>
      <h4 className="attempt__label">Why it was chosen</h4>
      <pre className="log">{patch?.evidence ?? "No evidence line was recorded."}</pre>
      <h4 className="attempt__label">Patch</h4>
      {patch ? (
        <>
          <p className="mono">{patch.description}</p>
          {patch.files.length > 0 && (
            <ul className="files mono">
              {patch.files.map((f) => (
                <li key={f}>{f}</li>
              ))}
            </ul>
          )}
          {patch.pipPreinstall.length > 0 && (
            <p className="mono small">pip preinstall: {patch.pipPreinstall.join(" ")}</p>
          )}
          {patch.pipFlags.length > 0 && <p className="mono small">pip flags: {patch.pipFlags.join(" ")}</p>}
          {patch.files.length === 0 ? (
            <p className="muted small">No file edits were recorded for this patch.</p>
          ) : diffs === null ? (
            <p className="muted small">patch.diff was not recorded, so there is no diff to show.</p>
          ) : files.length === 0 ? (
            <p className="muted small">The combined patch.diff has no section for these files.</p>
          ) : (
            <DiffView files={files} label={`attempt-${block.number}`} />
          )}
        </>
      ) : (
        <p className="muted">No patch was recorded for this attempt.</p>
      )}
      <h4 className="attempt__label">Build result</h4>
      <BuildLine block={block} />
      {block.smoke && (
        <p className={`build ${block.smoke.ok ? "build--ok" : "build--bad"}`}>
          <span aria-hidden="true">{block.smoke.ok ? "✓" : "✕"} </span>
          Smoke test ({block.smoke.kind}): {block.smoke.ok ? "passed" : "failed"}
        </p>
      )}
      <Progress block={block} />
    </article>
  );
}

function NoopsStep({ noops }: { noops: NoopBlock[] }) {
  return (
    <article className="attempt" aria-label="Fixers with nothing to offer">
      <p className="flavor">Some spirits stayed silent.</p>
      <h3 className="attempt__title">Fixers that produced no patch</h3>
      <ul className="mono">
        {noops.map((n, i) => (
          <li key={`${n.fixerId}-${i}`}>
            {n.fixerId}: {n.reason}
            {n.detail ? ` (${n.detail})` : ""}
          </li>
        ))}
      </ul>
    </article>
  );
}

function BootStep({ boot }: { boot: BootBlock }) {
  const status = boot.ok === null ? "no result recorded" : boot.ok ? "passed" : "failed";
  return (
    <article className="attempt" aria-label="Boot check">
      <p className="flavor">The ritual asks whether it breathes.</p>
      <h3 className="attempt__title">Boot check ({boot.kind})</h3>
      {boot.command && <pre className="log">{boot.command}</pre>}
      <p className={`build ${boot.ok ? "build--ok" : "build--bad"}`}>
        <span aria-hidden="true">{boot.ok ? "✓" : "✕"} </span>
        <span className="mono">
          {status}
          {boot.durationS !== null ? ` · ${formatDuration(boot.durationS)}` : ""}
          {boot.httpStatus !== null ? ` · HTTP ${boot.httpStatus}` : ""}
          {boot.timedOut ? " · timed out" : ""}
        </span>
      </p>
    </article>
  );
}

export function RitualReplay({
  timeline,
  patch,
  stepMs = STEP_MS,
}: {
  timeline: Timeline;
  /** Contents of patch.diff, or null if it was not recorded. */
  patch: string | null;
  stepMs?: number;
}) {
  const reduced = usePrefersReducedMotion();
  const steps = useMemo(() => buildSteps(timeline), [timeline]);
  const diffs = useMemo(() => (patch === null ? null : splitDiff(patch)), [patch]);
  const total = steps.length;
  const [shown, setShown] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<Speed>(1);

  useEffect(() => {
    if (!playing || reduced) return;
    if (shown >= total) {
      setPlaying(false);
      return;
    }
    const id = setTimeout(() => setShown((s) => Math.min(s + 1, total)), stepMs / speed);
    return () => clearTimeout(id);
  }, [playing, reduced, shown, speed, total, stepMs]);

  const visible = reduced ? total : shown;

  const onPlayPause = () => {
    if (playing) {
      setPlaying(false);
      return;
    }
    if (shown === 0 || shown >= total) setShown(Math.min(1, total));
    setPlaying(true);
  };
  const onStep = () => {
    setPlaying(false);
    setShown((s) => Math.min(s + 1, total));
  };
  const onRestart = () => {
    setPlaying(false);
    setShown(0);
  };
  const onShowAll = () => {
    setPlaying(false);
    setShown(total);
  };

  return (
    <div className="replay">
      {total === 0 ? (
        <p className="notice">No ritual attempts were recorded for this tomb.</p>
      ) : reduced ? (
        <p className="muted small">Reduced motion is on, so the whole ritual is shown at once.</p>
      ) : (
        <div className="player" role="group" aria-label="Ritual replay controls">
          <button type="button" className="btn" onClick={onPlayPause}>
            {playing ? "Pause" : "Play"}
          </button>
          <button type="button" className="btn" onClick={onStep} disabled={shown >= total}>
            Step
          </button>
          <button type="button" className="btn" onClick={onRestart} disabled={shown === 0}>
            Restart
          </button>
          <button type="button" className="btn" onClick={onShowAll} disabled={shown >= total}>
            Show all
          </button>
          <div className="player__speed" role="group" aria-label="Replay speed">
            {SPEEDS.map((s) => (
              <button key={s} type="button" className="btn" aria-pressed={speed === s} onClick={() => setSpeed(s)}>
                {s}x
              </button>
            ))}
          </div>
          <p className="muted small player__count">
            Revealed {visible} of {total}
          </p>
        </div>
      )}
      <div role="log" aria-live="polite" aria-label="Ritual replay log" className="replay__log">
        {total > 0 && visible === 0 && <p className="muted">Press Play or Step to begin the replay.</p>}
        <ol className="steps">
          {steps.slice(0, visible).map((s) => (
            <li key={s.key} className="step">
              {s.kind === "attempt" && <AttemptStep block={s.block} diffs={diffs} />}
              {s.kind === "noops" && <NoopsStep noops={s.noops} />}
              {s.kind === "boot" && <BootStep boot={s.boot} />}
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}

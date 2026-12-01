import { CheckIcon, HalfMoonIcon, SkullIcon } from "./icons";
import { deadSinceYear, formatAttempts, formatDuration } from "../format";
import { tombHref } from "../router";
import type { Outcome, TombSummary } from "../types";

const BADGE: Record<Outcome, { cls: string; Icon: (p: { className?: string }) => JSX.Element }> = {
  succeeded: { cls: "badge--alive", Icon: CheckIcon },
  partial: { cls: "badge--partial", Icon: HalfMoonIcon },
  failed: { cls: "badge--dead", Icon: SkullIcon },
};

export function TombCard({ tomb }: { tomb: TombSummary }) {
  const badge = BADGE[tomb.outcome] ?? BADGE.failed;
  const year = deadSinceYear(tomb.last_commit);
  const fixers = tomb.fixers.filter((f): f is string => typeof f === "string");
  const headingId = `tomb-${tomb.id}-name`;

  return (
    <article className="tomb-card" aria-labelledby={headingId}>
      <h2 id={headingId} className="tomb-card__name">
        {tomb.name}
      </h2>
      <p className="tomb-card__since">{year ? `dead since ${year}` : "dead since an unknown year"}</p>
      <p className="tomb-card__cause">
        <span className="tomb-card__term">Cause of death</span> {tomb.cause_of_death ?? "unknown"}
      </p>
      <p className={`badge ${badge.cls}`}>
        <span aria-hidden="true" className="badge__icon" data-outcome={tomb.outcome}>
          <badge.Icon />
        </span>
        <span className="badge__label">{tomb.label}</span>
      </p>
      <ul className="chips" aria-label={`Fixers applied to ${tomb.name}`}>
        {fixers.length > 0 ? (
          fixers.map((f, i) => (
            <li key={`${f}-${i}`} className="chip">
              {f}
            </li>
          ))
        ) : (
          <li className="chip chip--none">no fixers applied</li>
        )}
      </ul>
      <p className="tomb-card__meta">
        {formatAttempts(tomb.attempts)} · {formatDuration(tomb.duration_s)}
      </p>
      <a className="tomb-card__link" href={tombHref(tomb.id)}>
        Visit the tomb<span className="visually-hidden"> of {tomb.name}</span>
      </a>
    </article>
  );
}

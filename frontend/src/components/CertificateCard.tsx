import { useState } from "react";
import { buildCertificate, type Fix } from "../certificate";
import type { TombSummary } from "../types";

type CopyState = "idle" | "copied" | "failed";

export function CertificateCard({
  tomb,
  fixes,
  nowYear = new Date().getFullYear(),
}: {
  tomb: TombSummary;
  fixes: Fix[];
  nowYear?: number;
}) {
  const cert = buildCertificate(tomb, fixes, nowYear);
  const [copy, setCopy] = useState<CopyState>("idle");

  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(cert.text);
      setCopy("copied");
    } catch {
      setCopy("failed");
    }
  };

  return (
    <section aria-labelledby="certificate-heading" className="panel">
      <h2 id="certificate-heading">Certificate</h2>
      <div className="certificate" role="group" aria-label={`${cert.title} for ${cert.name}`}>
        <p className="certificate__title">{cert.title}</p>
        <p className="certificate__name">{cert.name}</p>
        <dl className="facts">
          <dt>Dead for</dt>
          <dd>{cert.yearsText}</dd>
          <dt>Fixes applied</dt>
          <dd>
            {cert.fixes.length > 0 ? (
              <ul>
                {cert.fixes.map((f, i) => (
                  <li key={`${f.fixer}-${i}`}>
                    <code>{f.fixer}</code>
                    {f.description ? `: ${f.description}` : ""}
                  </li>
                ))}
              </ul>
            ) : (
              "none recorded"
            )}
          </dd>
          <dt>Outcome</dt>
          <dd>{cert.label}</dd>
        </dl>
      </div>
      <p>
        <button type="button" className="btn" onClick={onCopy}>
          Copy certificate as text
        </button>
      </p>
      <p role="status" className="muted small">
        {copy === "copied" && "Copied to the clipboard."}
        {copy === "failed" && "Could not copy automatically. Select the text below instead."}
      </p>
      {copy === "failed" && (
        <textarea className="log" readOnly rows={10} value={cert.text} aria-label="Certificate text" />
      )}
    </section>
  );
}

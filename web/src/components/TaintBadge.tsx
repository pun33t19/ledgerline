import type { SessionTaint } from "../lib/taint";

/** Says when the protected session read untrusted content, and what that changed. */
export function TaintBadge({ taint }: { taint: SessionTaint | null }) {
  if (!taint) return null;
  return (
    <p className="mt-3 rounded-[var(--radius-card)] border border-guard/35 bg-guard-soft px-4 py-3 text-sm text-ink-2">
      <span className="font-medium text-guard">Session tainted</span> by{" "}
      <code className="measured text-ink">{taint.tool}</code>
      {taint.seq !== null && (
        <>
          {" "}
          at ledger entry <span className="measured text-ink">{taint.seq}</span>
        </>
      )}
      . From then on, damaging calls needed a person's approval.
    </p>
  );
}

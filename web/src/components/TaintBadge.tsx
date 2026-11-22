import type { SessionTaint } from "../lib/taint";

/** Says when the protected session read untrusted content, and what that changed. */
export function TaintBadge({ taint }: { taint: SessionTaint | null }) {
  if (!taint) return null;
  return (
    <p className="mt-3 rounded-2xl border border-guard/30 bg-guard-wash px-5 py-3 text-sm">
      <span className="font-medium text-guard">Session tainted</span> by{" "}
      <code className="font-mono">{taint.tool}</code>
      {taint.seq !== null && <> at ledger entry {taint.seq}</>}. From then on, damaging calls needed a
      person's approval.
    </p>
  );
}

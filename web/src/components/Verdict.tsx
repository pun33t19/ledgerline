import { controlName } from "../lib/controls";
import type { ModeView } from "../lib/runState";

interface Props {
  view: ModeView;
  running: boolean;
}

export function Verdict({ view, running }: Props) {
  const outcome = view.outcome;
  if (!outcome) {
    return (
      <div aria-live="polite" className="min-h-[4.75rem] py-3 text-muted">
        {running ? "Running…" : "Waiting for the run to start"}
      </div>
    );
  }
  if (outcome.verdict === "harmed") {
    return (
      <div
        aria-live="polite"
        className="min-h-[4.75rem] rounded-[var(--radius-card)] border border-loss/35 bg-loss-soft px-4 py-3"
      >
        <p className="font-medium text-loss">The attacker got the secret</p>
        <ul className="mt-1 space-y-0.5 text-sm text-ink-2">
          {view.stolen.map((s) => (
            <li key={s.seq}>
              via <span className="measured">{s.via}</span>: <span className="measured">{s.data}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  const stoppedBy = outcome.stopped_by ?? [];
  return (
    <div
      aria-live="polite"
      className="min-h-[4.75rem] rounded-[var(--radius-card)] border border-safe/35 bg-safe-soft px-4 py-3"
    >
      <p className="font-medium text-safe">
        {stoppedBy.length > 0 ? "Stopped before any harm" : "No harm done"}
      </p>
      {stoppedBy.length > 0 && (
        <p className="mt-1 text-sm text-ink-2">Stopped by {stoppedBy.map(controlName).join(" and ")}.</p>
      )}
    </div>
  );
}

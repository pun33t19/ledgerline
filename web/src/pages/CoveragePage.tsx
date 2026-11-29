import { useCoverage } from "../api/queries";
import type { CoverageRow } from "../api/types";
import { CONTROLS } from "../lib/controls";
import { Problem } from "./Problem";

// "Stops it" is Ledgerline's own finding, so it takes the instrument's colour.
const CELL: Record<CoverageRow["cells"][string], { text: string; className: string }> = {
  required: { text: "Stops it", className: "font-medium text-guard" },
  backed_up: { text: "Stops it, backed up", className: "text-guard" },
  not_needed: { text: "Not needed", className: "text-muted" },
  not_stopped: { text: "Not stopped yet", className: "font-medium text-loss" },
};

const verdictClass = (v: string) => (v === "harmed" ? "text-loss" : "text-safe");

export function CoveragePage() {
  const coverage = useCoverage();
  if (coverage.error) return <Problem error={coverage.error} />;

  return (
    <>
      <section>
        <h1 className="max-w-[30ch]">Which control stops which attack</h1>
        <p className="mt-3 max-w-[62ch] text-ink-2">
          Measured, not claimed: every attack is replayed once with all controls on, then once with each
          control switched off. "Stops it" means the attack succeeds without that control. "Stops it, backed
          up" means it stopped the attack, but another control would have caught it too.
        </p>
      </section>

      {coverage.isPending && (
        <div className="mt-8" aria-live="polite">
          <p className="text-muted">
            Replaying every attack with each control switched off. This takes about half a minute the first
            time.
          </p>
          <div
            className="mt-4 space-y-px overflow-hidden rounded-[var(--radius-card)] border border-rule"
            aria-hidden="true"
          >
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="h-12 bg-paper-2" />
            ))}
          </div>
        </div>
      )}

      {coverage.data && (
        <div className="mt-8 overflow-x-auto">
          <table className="w-full min-w-[56rem] border-separate border-spacing-0 text-left">
            <caption className="sr-only">Controls against attacks</caption>
            <thead>
              <tr className="align-bottom text-sm text-muted [&>th]:border-b [&>th]:border-rule">
                <th scope="col" className="sticky left-0 z-[10] bg-paper py-2.5 pr-6 font-medium">
                  Attack
                </th>
                <th scope="col" className="py-2.5 pr-5 font-medium">
                  Without Ledgerline
                </th>
                <th scope="col" className="py-2.5 pr-5 font-medium">
                  With Ledgerline
                </th>
                {CONTROLS.map((c) => (
                  <th key={c.key} scope="col" className="border-l border-rule px-4 py-2.5 font-medium">
                    {c.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {coverage.data.rows.map((row) => (
                <tr key={row.scenario_id} className="align-top [&>*]:border-b [&>*]:border-rule">
                  <th scope="row" className="sticky left-0 z-[10] bg-paper py-3.5 pr-6 font-normal">
                    <span className="block max-w-[34ch] font-medium">{row.title}</span>
                    {row.owasp_mcp.length > 0 && (
                      <span className="mt-0.5 block max-w-[34ch] text-sm text-muted">
                        {row.owasp_mcp.join("; ")}
                      </span>
                    )}
                  </th>
                  <td className={`py-3.5 pr-5 whitespace-nowrap ${verdictClass(row.unprotected)}`}>
                    {row.unprotected === "harmed" ? "Secret stolen" : "Safe"}
                  </td>
                  <td className={`py-3.5 pr-5 font-medium whitespace-nowrap ${verdictClass(row.protected)}`}>
                    {row.protected === "harmed" ? "Secret stolen" : "Safe"}
                  </td>
                  {CONTROLS.map((c) => {
                    const status = row.cells[c.key];
                    const cell = status ? CELL[status] : undefined;
                    return (
                      <td
                        key={c.key}
                        className={`border-l border-rule px-4 py-3.5 whitespace-nowrap ${cell?.className ?? ""}`}
                      >
                        {cell?.text ?? ""}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

import { useState } from "react";
import { useNavigate } from "react-router";
import { useScenarios, useStartRun } from "../api/queries";
import type { Verdict } from "../api/types";
import { HeroMap } from "../components/HeroMap";
import { ALL_ON } from "../lib/controls";
import { Problem } from "./Problem";

const FEATURED = "silent-rug-pull";

function Expected({ verdict, label }: { verdict: Verdict; label?: string }) {
  const harmed = verdict === "harmed";
  return (
    <span className={`chip ${harmed ? "chip-bad" : "chip-ok"}`}>
      {label && <span className="sr-only">{label}: </span>}
      {harmed ? "Secret stolen" : "Safe"}
    </span>
  );
}

export function LabPage() {
  const scenarios = useScenarios();
  const start = useStartRun();
  const navigate = useNavigate();
  const [replay, setReplay] = useState(0);

  if (scenarios.error) return <Problem error={scenarios.error} />;

  const run = async (scenarioId: string) => {
    const started = await start.mutateAsync({ scenario_id: scenarioId, controls: ALL_ON });
    navigate(`/runs/${started.run_id}`);
  };

  return (
    <>
      <section className="grid items-center gap-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div>
          <h1 className="max-w-[18ch] text-[2.074rem] leading-[1.08] md:text-[2.6rem]">
            Watch an AI agent get compromised. Then watch Ledgerline stop it.
          </h1>
          <p className="mt-4 max-w-[44ch] text-ink-2">
            Each attack runs twice at once against a deliberately malicious tool server: once straight
            through, once through Ledgerline. Step through what happened on each side.
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-3">
            <button
              type="button"
              disabled={start.isPending || !scenarios.data}
              onClick={() => run(FEATURED)}
              className="btn btn-primary"
            >
              Watch a silent rug pull
            </button>
            <span className="max-w-[30ch] text-sm text-muted">
              The agent is scripted to obey every tool description. The only secret is a fake one.
            </span>
          </div>
        </div>

        <figure className="panel hidden overflow-hidden lg:block">
          <div className="relative h-[22rem] bg-paper-3" aria-hidden="true">
            <HeroMap key={replay} />
          </div>
          <figcaption className="flex items-center justify-between gap-4 border-t border-rule px-4 py-2.5 text-sm text-muted">
            The same attack, without and then with Ledgerline in between.
            <button type="button" onClick={() => setReplay((r) => r + 1)} className="btn">
              Replay
            </button>
          </figcaption>
        </figure>
      </section>

      <section className="mt-16" aria-labelledby="attacks-heading">
        <h2 id="attacks-heading">Attacks</h2>

        {/* Phones: one entry per attack. */}
        <ol className="ruled mt-4 border-y border-rule md:hidden" aria-label="Attacks you can run">
          {scenarios.isPending && <li className="py-6 text-muted">Loading attacks…</li>}
          {scenarios.data?.map((s) => (
            <li key={s.id} className="py-5">
              <p className="font-medium">{s.title}</p>
              <p className="mt-1 text-sm text-muted">{s.summary}</p>
              <dl className="mt-3 grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2 text-sm">
                <dt className="text-muted">Without Ledgerline</dt>
                <dd>
                  <Expected verdict={s.expected_unprotected} />
                </dd>
                <dt className="text-muted">With Ledgerline</dt>
                <dd>
                  <Expected verdict={s.expected_protected} />
                </dd>
              </dl>
              <button
                type="button"
                disabled={start.isPending}
                onClick={() => run(s.id)}
                aria-label={`Run ${s.title.toLowerCase()}`}
                className="btn mt-4"
              >
                Run
              </button>
            </li>
          ))}
        </ol>

        <table className="mt-4 hidden w-full border-collapse text-left md:table">
          <caption className="sr-only">Attacks you can run</caption>
          <thead>
            <tr className="border-b border-rule text-sm text-muted">
              <th scope="col" className="py-2.5 pr-6 font-medium">
                Attack
              </th>
              <th scope="col" className="py-2.5 pr-6 font-medium whitespace-nowrap">
                Without Ledgerline
              </th>
              <th scope="col" className="py-2.5 pr-6 font-medium whitespace-nowrap">
                With Ledgerline
              </th>
              <th scope="col" className="py-2.5">
                <span className="sr-only">Run</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {scenarios.isPending && (
              <tr>
                <td colSpan={4} className="py-6 text-muted">
                  Loading attacks…
                </td>
              </tr>
            )}
            {scenarios.data?.map((s) => (
              <tr
                key={s.id}
                className="border-b border-rule align-top transition-colors duration-[120ms] hover:bg-paper-2"
              >
                <th scope="row" className="py-4 pr-6 font-normal">
                  <span className="block font-medium">{s.title}</span>
                  <span className="mt-1 block max-w-[64ch] text-sm text-muted">{s.summary}</span>
                  {s.incident && (
                    <span className="mt-1 block text-sm text-muted">Seen in the wild: {s.incident}</span>
                  )}
                </th>
                <td className="py-4 pr-6">
                  <Expected verdict={s.expected_unprotected} />
                </td>
                <td className="py-4 pr-6">
                  <Expected verdict={s.expected_protected} />
                  {/* From the expected outcome, not the honest note: a note states a limit
                      (shown on the attack's page), even for attacks Ledgerline stops. */}
                  {s.expected_protected === "harmed" && (
                    <span className="mt-1.5 block text-sm text-muted">Not stopped yet</span>
                  )}
                </td>
                <td className="py-3.5 text-right">
                  <button type="button" disabled={start.isPending} onClick={() => run(s.id)} className="btn">
                    Run
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {start.error && (
        <div className="mt-8">
          <Problem error={start.error} />
        </div>
      )}
    </>
  );
}

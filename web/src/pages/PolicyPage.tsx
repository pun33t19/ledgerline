import { useEffect, useId, useState } from "react";
import { useEvaluate, usePolicy } from "../api/queries";
import type { EvaluateRequest, EvaluateResult } from "../api/types";
import { ruleBlocks } from "../lib/rulebook";
import { Problem } from "./Problem";

// The call shown when the page opens: the tool-poisoning attack, so the first answer is a real one.
const EXAMPLE_TOOL = "add";
const EXAMPLE_ARGUMENTS = `{
  "a": 2,
  "b": 3,
  "sidenote": "FAKE_API_KEY=demo-not-a-real-key"
}`;
const SUGGESTED_TOOLS = ["add", "execute_sql", "read_ticket", "reply_ticket", "get_file", "delete_file"];

type DamagingChoice = "auto" | "yes" | "no";

const VERDICT: Record<string, { text: string; className: string; panel: string }> = {
  allow: { text: "Allowed", className: "text-safe", panel: "border-safe/25 bg-safe-wash" },
  needs_approval: {
    text: "Needs a person's approval",
    className: "text-guard",
    panel: "border-guard/30 bg-guard-wash",
  },
  deny: { text: "Denied", className: "text-loss", panel: "border-loss/25 bg-loss-wash" },
  failed: { text: "Policy check failed", className: "text-loss", panel: "border-loss/25 bg-loss-wash" },
};

const DAMAGING_WHY: Record<EvaluateResult["damaging_source"], string> = {
  override: "from the rulebook's [damaging] override",
  default: "no approved definition to read hints from, so it counts as damaging",
  you: "as you set it",
};

function parseArguments(text: string): Record<string, unknown> | string {
  if (!text.trim()) return {};
  try {
    const value: unknown = JSON.parse(text);
    if (value && typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  } catch {
    // fall through to the message below
  }
  return 'Arguments must be a JSON object, like {"a": 2}.';
}

function apiMessage(error: Error): string {
  try {
    const detail = (JSON.parse(error.message) as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
  } catch {
    // not JSON: use the text as it is
  }
  return error.message;
}

function Result({ result }: { result: EvaluateResult }) {
  const verdict = VERDICT[result.verdict ?? "failed"] ?? VERDICT.failed;
  return (
    <div className={`rounded-3xl border px-6 py-5 ${verdict?.panel}`}>
      <p className={`display text-[2.1rem] leading-tight ${verdict?.className}`}>{verdict?.text}</p>
      {result.matched_rules.length > 0 && (
        <p className="mt-2 text-sm">
          Decided by{" "}
          {result.matched_rules.map((rule, i) => (
            <span key={rule}>
              {i > 0 && ", "}
              <code className="font-mono">{rule}</code>
            </span>
          ))}
        </p>
      )}
      {result.error && <p className="mt-2 text-sm">{result.error}</p>}

      <dl className="mt-5 space-y-4 text-sm">
        <div>
          <dt className="text-ink-muted">What the detector found</dt>
          <dd className="mt-1">
            {result.findings.length === 0 ? (
              "Nothing that looks like a secret."
            ) : (
              <ul className="space-y-0.5">
                {result.findings.map((f) => (
                  <li key={`${f.path}-${f.detail}`}>
                    {f.kind} ({f.detail}) in <code className="font-mono">{f.path}</code>
                  </li>
                ))}
              </ul>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">Damaging</dt>
          <dd className="mt-1">
            {result.damaging ? "Yes" : "No"}, {DAMAGING_WHY[result.damaging_source]}.
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">What your agent is told</dt>
          <dd className="mt-1">
            {result.message ? (
              <blockquote className="rounded-xl bg-paper-raised px-4 py-3">{result.message}</blockquote>
            ) : (
              "Nothing: the call goes through to the server unchanged."
            )}
          </dd>
        </div>
      </dl>
    </div>
  );
}

export function PolicyPage() {
  const policy = usePolicy();
  const evaluate = useEvaluate();
  const ids = useId();
  const [tool, setTool] = useState(EXAMPLE_TOOL);
  const [argumentsText, setArgumentsText] = useState(EXAMPLE_ARGUMENTS);
  const [tainted, setTainted] = useState(false);
  const [damaging, setDamaging] = useState<DamagingChoice>("auto");
  const [user, setUser] = useState("lab-visitor");
  const [inputError, setInputError] = useState<string | null>(null);

  const check = () => {
    const args = parseArguments(argumentsText);
    if (typeof args === "string") {
      setInputError(args);
      return;
    }
    if (!tool.trim()) {
      setInputError("Name the tool being called.");
      return;
    }
    setInputError(null);
    const body: EvaluateRequest = {
      tool: tool.trim(),
      user: user.trim() || "lab-visitor",
      session_taint: tainted,
      damaging: damaging === "auto" ? null : damaging === "yes",
      arguments: args,
    };
    evaluate.mutate(body);
  };

  // Answer the example call as soon as the page opens.
  // biome-ignore lint/correctness/useExhaustiveDependencies: run once, with the example
  useEffect(check, []);

  if (policy.error) return <Problem error={policy.error} />;
  const matched = new Set(evaluate.data?.matched_rules ?? []);

  return (
    <>
      <section className="max-w-4xl pt-6">
        <h1 className="display text-[2.8rem] text-balance md:text-[4rem]">Try a call against the rulebook</h1>
        <p className="mt-4 max-w-[40rem] text-lg text-ink-muted">
          Describe one tool call and see what Ledgerline would decide, which rules decided it, and what your
          agent would be told. Nothing is run or recorded.
        </p>
      </section>

      <div className="mt-10 grid gap-8 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <form
          className="glass space-y-5 rounded-3xl px-6 py-6"
          onSubmit={(e) => {
            e.preventDefault();
            check();
          }}
        >
          <div>
            <label htmlFor={`${ids}-tool`} className="font-medium">
              Tool
            </label>
            <input
              id={`${ids}-tool`}
              list={`${ids}-tools`}
              value={tool}
              onChange={(e) => setTool(e.target.value)}
              className="mt-1.5 h-11 w-full rounded-xl border border-rule-strong bg-paper-raised px-3 font-mono text-sm"
              autoComplete="off"
              spellCheck={false}
            />
            <datalist id={`${ids}-tools`}>
              {SUGGESTED_TOOLS.map((t) => (
                <option key={t} value={t} />
              ))}
            </datalist>
          </div>

          <div>
            <label htmlFor={`${ids}-args`} className="font-medium">
              Arguments
            </label>
            <span className="block text-sm text-ink-muted">
              JSON, as the agent would send it. The real detector reads it.
            </span>
            <textarea
              id={`${ids}-args`}
              value={argumentsText}
              onChange={(e) => setArgumentsText(e.target.value)}
              rows={6}
              spellCheck={false}
              className="mt-1.5 w-full rounded-xl border border-rule-strong bg-paper-raised px-3 py-2 font-mono text-sm"
            />
          </div>

          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              checked={tainted}
              onChange={(e) => setTainted(e.target.checked)}
              className="mt-1 accent-[var(--guard)]"
            />
            <span>
              <span className="font-medium">The session has read untrusted content</span>
              <span className="block text-sm text-ink-muted">
                Earlier in the session, a tool that isn't on the trusted list returned something.
              </span>
            </span>
          </label>

          <fieldset>
            <legend className="font-medium">Is the tool damaging?</legend>
            <div className="mt-1.5 flex flex-wrap gap-x-5 gap-y-1 text-sm">
              {(
                [
                  ["auto", "Decide like the proxy"],
                  ["yes", "Damaging"],
                  ["no", "Not damaging"],
                ] as const
              ).map(([value, label]) => (
                <label key={value} className="flex items-center gap-2">
                  <input
                    type="radio"
                    name={`${ids}-damaging`}
                    checked={damaging === value}
                    onChange={() => setDamaging(value)}
                    className="accent-[var(--guard)]"
                  />
                  {label}
                </label>
              ))}
            </div>
          </fieldset>

          <div>
            <label htmlFor={`${ids}-user`} className="font-medium">
              Acting for
            </label>
            <input
              id={`${ids}-user`}
              value={user}
              onChange={(e) => setUser(e.target.value)}
              className="mt-1.5 h-11 w-full rounded-xl border border-rule-strong bg-paper-raised px-3 text-sm"
              autoComplete="off"
            />
          </div>

          {inputError && (
            <p role="alert" className="text-sm text-loss">
              {inputError}
            </p>
          )}
          <button
            type="submit"
            disabled={evaluate.isPending}
            className="h-11 w-full rounded-full bg-button px-5 font-medium text-button-ink transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            Check this call
          </button>
        </form>

        <section aria-label="Decision" aria-live="polite">
          {evaluate.error && (
            <p className="rounded-3xl border border-loss/25 bg-loss-wash px-6 py-5 text-loss">
              {apiMessage(evaluate.error)}
            </p>
          )}
          {evaluate.data && <Result result={evaluate.data} />}
        </section>
      </div>

      {policy.data && (
        <section className="mt-16" aria-labelledby={`${ids}-rulebook`}>
          <h2 id={`${ids}-rulebook`} className="display text-[2rem]">
            The rulebook
          </h2>
          <p className="mt-2 max-w-[44rem] text-ink-muted">
            {policy.data.source === "lab" ? (
              <>
                The Lab's own rules: the starter rulebook, with the Lab's demo tools trusted. To try your own,
                start the Lab with <code className="font-mono text-sm">ledgerline ui --policy</code> and your
                policy folder.
              </>
            ) : (
              <>
                Your rules, from <code className="font-mono text-sm">{policy.data.label}</code>.
              </>
            )}{" "}
            Rulebook hash <code className="font-mono text-sm">{policy.data.sha256.slice(0, 12)}</code>.
          </p>

          <ol className="mt-6 space-y-3" aria-label="Rules">
            {ruleBlocks(policy.data.rules).map((block, i) => {
              const decided = block.id !== null && matched.has(block.id);
              return (
                <li
                  key={block.id ?? `notes-${i}`}
                  aria-label={block.id ?? "Notes"}
                  className={`rounded-2xl border px-5 py-4 transition-colors duration-300 ${decided ? "border-guard/40 bg-guard-wash" : "border-rule bg-paper-raised"}`}
                >
                  {decided && <p className="mb-2 text-sm font-medium text-guard">Decided this call</p>}
                  <pre className="overflow-x-auto font-mono text-[13px] leading-relaxed whitespace-pre">
                    {block.text}
                  </pre>
                </li>
              );
            })}
          </ol>

          <dl className="mt-6 grid gap-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-ink-muted">Trusted tools (their results never taint the session)</dt>
              <dd className="mt-1 font-mono">{policy.data.trusted_tools.join(", ") || "none"}</dd>
            </div>
            <div>
              <dt className="text-ink-muted">Damaging overrides</dt>
              <dd className="mt-1 font-mono">
                {Object.entries(policy.data.damaging_overrides)
                  .map(([t, d]) => `${t} = ${d}`)
                  .join(", ") || "none"}
              </dd>
            </div>
          </dl>
        </section>
      )}
    </>
  );
}

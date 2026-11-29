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

// A verdict that waits for a person takes the accent: amber means a person.
const VERDICT: Record<string, { text: string; className: string }> = {
  allow: { text: "Allowed", className: "text-safe" },
  needs_approval: { text: "Needs a person's approval", className: "text-accent" },
  deny: { text: "Denied", className: "text-loss" },
  failed: { text: "Policy check failed", className: "text-loss" },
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
    <div className="p-5 md:p-6">
      <p className={`text-[1.728rem] leading-tight font-medium tracking-[-0.03em] ${verdict?.className}`}>
        {verdict?.text}
      </p>
      {result.matched_rules.length > 0 && (
        <p className="mt-2 text-sm text-ink-2">
          Decided by{" "}
          {result.matched_rules.map((rule, i) => (
            <span key={rule}>
              {i > 0 && ", "}
              <code className="measured text-ink">{rule}</code>
            </span>
          ))}
        </p>
      )}
      {result.error && <p className="mt-2 text-sm text-ink-2">{result.error}</p>}

      <dl className="mt-6 space-y-4 border-t border-rule pt-5 text-sm">
        <div>
          <dt className="text-muted">What the detector found</dt>
          <dd className="mt-1">
            {result.findings.length === 0 ? (
              "Nothing that looks like a secret."
            ) : (
              <ul className="space-y-0.5">
                {result.findings.map((f) => (
                  <li key={`${f.path}-${f.detail}`}>
                    {f.kind} ({f.detail}) in <code className="measured">{f.path}</code>
                  </li>
                ))}
              </ul>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Damaging</dt>
          <dd className="mt-1">
            {result.damaging ? "Yes" : "No"}, {DAMAGING_WHY[result.damaging_source]}.
          </dd>
        </div>
        <div>
          <dt className="text-muted">What your agent is told</dt>
          <dd className="mt-1">
            {result.message ? (
              <blockquote className="well px-4 py-3 text-ink-2">{result.message}</blockquote>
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
      <section>
        <h1 className="max-w-[30ch]">Try a call against the rulebook</h1>
        <p className="mt-3 max-w-[62ch] text-ink-2">
          Describe one tool call and see what Ledgerline would decide, which rules decided it, and what your
          agent would be told. Nothing is run or recorded.
        </p>
      </section>

      <div className="panels mt-8 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <form
          className="space-y-5 p-5 md:p-6"
          onSubmit={(e) => {
            e.preventDefault();
            check();
          }}
        >
          <div>
            <label htmlFor={`${ids}-tool`} className="text-sm font-medium">
              Tool
            </label>
            <input
              id={`${ids}-tool`}
              list={`${ids}-tools`}
              value={tool}
              onChange={(e) => setTool(e.target.value)}
              className="field measured mt-1.5"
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
            <label htmlFor={`${ids}-args`} className="text-sm font-medium">
              Arguments
            </label>
            <span className="block text-sm text-muted">
              JSON, as the agent would send it. The real detector reads it.
            </span>
            <textarea
              id={`${ids}-args`}
              value={argumentsText}
              onChange={(e) => setArgumentsText(e.target.value)}
              rows={6}
              spellCheck={false}
              className="field measured mt-1.5"
            />
          </div>

          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              checked={tainted}
              onChange={(e) => setTainted(e.target.checked)}
              className="mt-1 h-4 w-4 shrink-0 accent-[var(--color-accent)]"
            />
            <span>
              <span className="text-sm font-medium">The session has read untrusted content</span>
              <span className="block text-sm text-muted">
                Earlier in the session, a tool that isn't on the trusted list returned something.
              </span>
            </span>
          </label>

          <fieldset>
            <legend className="text-sm font-medium">Is the tool damaging?</legend>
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
                    className="h-4 w-4 accent-[var(--color-accent)]"
                  />
                  {label}
                </label>
              ))}
            </div>
          </fieldset>

          <div>
            <label htmlFor={`${ids}-user`} className="text-sm font-medium">
              Acting for
            </label>
            <input
              id={`${ids}-user`}
              value={user}
              onChange={(e) => setUser(e.target.value)}
              className="field mt-1.5"
              autoComplete="off"
            />
          </div>

          {inputError && (
            <p role="alert" className="text-sm text-loss">
              {inputError}
            </p>
          )}
          <button type="submit" disabled={evaluate.isPending} className="btn btn-primary w-full">
            Check this call
          </button>
        </form>

        <section aria-label="Decision" aria-live="polite" className="bg-paper-2">
          {evaluate.error && (
            <p className="m-5 rounded-[var(--radius-card)] border border-loss/35 bg-loss-soft px-4 py-3 text-loss">
              {apiMessage(evaluate.error)}
            </p>
          )}
          {evaluate.data && <Result result={evaluate.data} />}
        </section>
      </div>

      {policy.data && (
        <section className="mt-14" aria-labelledby={`${ids}-rulebook`}>
          <h2 id={`${ids}-rulebook`}>The rulebook</h2>
          <p className="mt-2 max-w-[62ch] text-ink-2">
            {policy.data.source === "lab" ? (
              <>
                The Lab's own rules: the starter rulebook, with the Lab's demo tools trusted. To try your own,
                start the Lab with <code className="measured text-sm">ledgerline ui --policy</code> and your
                policy folder.
              </>
            ) : (
              <>
                Your rules, from <code className="measured text-sm">{policy.data.label}</code>.
              </>
            )}{" "}
            Rulebook hash <code className="measured text-sm">{policy.data.sha256.slice(0, 12)}</code>.
          </p>

          <ol className="panel ruled mt-5 overflow-hidden" aria-label="Rules">
            {ruleBlocks(policy.data.rules).map((block, i) => {
              const decided = block.id !== null && matched.has(block.id);
              return (
                <li
                  key={block.id ?? `notes-${i}`}
                  aria-label={block.id ?? "Notes"}
                  className={`px-5 py-4 transition-colors duration-[220ms] ${decided ? "bg-guard-soft" : "bg-paper-2"}`}
                >
                  {decided && <p className="mb-2 text-sm font-medium text-guard">Decided this call</p>}
                  <pre className="measured overflow-x-auto text-[13px] leading-relaxed whitespace-pre text-ink-2">
                    {block.text}
                  </pre>
                </li>
              );
            })}
          </ol>

          <dl className="mt-5 grid gap-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted">Trusted tools (their results never taint the session)</dt>
              <dd className="measured mt-1">{policy.data.trusted_tools.join(", ") || "none"}</dd>
            </div>
            <div>
              <dt className="text-muted">Damaging overrides</dt>
              <dd className="measured mt-1">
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

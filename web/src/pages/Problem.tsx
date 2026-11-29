import { ApiError } from "../api/client";

/** Explains what went wrong and what to do next. */
export function Problem({ error }: { error: unknown }) {
  if (error instanceof ApiError && error.status === 401) {
    return (
      <section className="max-w-prose">
        <h1>Open the Lab from its link</h1>
        <p className="mt-3 text-ink-2">
          The Lab only answers browsers that arrived through the link{" "}
          <code className="measured text-ink">ledgerline ui</code> printed in your terminal. Open that link
          again, or restart <code className="measured text-ink">ledgerline ui</code> to get a new one.
        </p>
      </section>
    );
  }
  return (
    <section className="max-w-prose">
      <h1>The Lab couldn't load this</h1>
      <p className="mt-3 text-ink-2">
        {error instanceof Error ? error.message : String(error)}. Check that{" "}
        <code className="measured text-ink">ledgerline ui</code> is still running in your terminal.
      </p>
    </section>
  );
}

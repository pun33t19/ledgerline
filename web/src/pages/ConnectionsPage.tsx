import { useId, useState } from "react";
import { ApiError, apiMessage } from "../api/client";
import { useCancelSignIn, useConnections, useSignIn, useSignOut } from "../api/queries";
import type { ConnectionInfo } from "../api/types";
import { accountLine, type RowState, rowState, signedOutMessage } from "../lib/connections";
import { Problem } from "./Problem";

// A sign-in that waits for you takes the accent: amber means a person.
const STATUS: Record<RowState, { text: string; chip: string }> = {
  "signed-in": { text: "Signed in", chip: "chip-ok" },
  waiting: { text: "Waiting for you", chip: "chip-accent" },
  failed: { text: "Didn't finish", chip: "chip-bad" },
  "signed-out": { text: "Not signed in", chip: "" },
};

function when(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? null
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

interface RowProps {
  server: ConnectionInfo;
  busy: boolean;
  onSignIn: (url: string) => void;
  onCancel: (url: string) => void;
  onSignOut: (server: ConnectionInfo) => void;
}

function ServerRow({ server, busy, onSignIn, onCancel, onSignOut }: RowProps) {
  const state = rowState(server);
  const status = STATUS[state];
  const account = accountLine(server);
  const since = when(server.signed_in_at);

  return (
    <li
      aria-label={server.host}
      className="flex flex-col gap-4 bg-paper-2 px-5 py-4 md:flex-row md:items-start"
    >
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-medium">{server.host}</span>
          <span className={`chip ${status.chip}`}>{status.text}</span>
        </div>
        <p className="measured mt-1 text-[13px] break-all text-muted">{server.url}</p>

        {account && (
          <p className="mt-2 text-sm">
            {account.name}
            {account.source && <span className="text-muted"> · {account.source}</span>}
            {since && <span className="text-muted"> · signed in {since}</span>}
          </p>
        )}
        {state === "waiting" && (
          <p className="mt-2 text-sm text-ink-2">
            Approve the sign-in in the tab that opens. This page updates on its own.
          </p>
        )}
        {state === "failed" && server.sign_in?.error && (
          <p className="mt-2 text-sm text-loss">{server.sign_in.error}</p>
        )}
      </div>

      <div className="flex shrink-0 flex-wrap gap-2">
        {state === "waiting" && server.sign_in?.link && (
          <>
            <a className="btn" href={server.sign_in.link} target="_blank" rel="noopener noreferrer">
              Continue to {server.host}
              <span aria-hidden="true">↗</span>
            </a>
            <button type="button" className="btn" disabled={busy} onClick={() => onCancel(server.url)}>
              Cancel
            </button>
          </>
        )}
        {state === "failed" && (
          <>
            <button type="button" className="btn" disabled={busy} onClick={() => onSignIn(server.url)}>
              Try again
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => onCancel(server.url)}>
              Dismiss
            </button>
          </>
        )}
        {state === "signed-in" && (
          <>
            <button type="button" className="btn" disabled={busy} onClick={() => onSignIn(server.url)}>
              Sign in again
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => onSignOut(server)}>
              Sign out
            </button>
          </>
        )}
        {state === "signed-out" && (
          <button type="button" className="btn" disabled={busy} onClick={() => onSignIn(server.url)}>
            Sign in
          </button>
        )}
      </div>
    </li>
  );
}

export function ConnectionsPage() {
  const connections = useConnections();
  const signIn = useSignIn();
  const cancel = useCancelSignIn();
  const signOut = useSignOut();
  const ids = useId();
  const [address, setAddress] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  if (connections.error) return <Problem error={connections.error} />;
  const data = connections.data;
  const busy = signIn.isPending || cancel.isPending || signOut.isPending;
  // A sign-in that started and then failed (502) is reported on its row; anything else, here.
  const failure = [signIn.error, cancel.error, signOut.error].find(
    (e) => e && !(e instanceof ApiError && e.status === 502),
  );

  const startSignIn = (url: string) => {
    setNotice(null);
    signIn.mutate(url, { onSuccess: () => setAddress("") });
  };
  const startSignOut = (server: ConnectionInfo) => {
    setNotice(null);
    signOut.mutate(server.url, { onSuccess: (out) => setNotice(signedOutMessage(server.host, out.revoked)) });
  };

  return (
    <>
      <section>
        <h1 className="max-w-[30ch]">Connections</h1>
        <p className="mt-3 max-w-[62ch] text-ink-2">
          Remote MCP servers Ledgerline signs in to for you. The bridge uses your sign-in to each server and
          renews it on its own. Tokens stay in your system keychain and are never shown here.
        </p>
      </section>

      {data?.keychain_problem && (
        <p
          role="alert"
          className="mt-6 max-w-[62ch] rounded-[var(--radius-card)] border border-loss/35 bg-loss-soft px-4 py-3 text-loss"
        >
          {data.keychain_problem}
        </p>
      )}

      <form
        className="panel mt-8 flex flex-col gap-3 p-5 sm:flex-row sm:items-end md:p-6"
        onSubmit={(e) => {
          e.preventDefault();
          if (address.trim()) startSignIn(address.trim());
        }}
      >
        <div className="min-w-0 flex-1">
          <label htmlFor={`${ids}-url`} className="text-sm font-medium">
            Server address
          </label>
          <input
            id={`${ids}-url`}
            type="url"
            required
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="https://mcp.example.com/mcp"
            className="field measured mt-1.5"
            autoComplete="off"
            spellCheck={false}
          />
        </div>
        <button
          type="submit"
          disabled={busy || Boolean(data?.keychain_problem)}
          className="btn btn-primary sm:h-10 sm:w-auto"
        >
          Sign in
        </button>
      </form>

      <div aria-live="polite">
        {failure && <p className="mt-4 text-sm text-loss">{apiMessage(failure)}</p>}
        {notice && <p className="mt-4 text-sm text-ink-2">{notice}</p>}
      </div>

      <section className="mt-10" aria-labelledby={`${ids}-servers`}>
        <h2 id={`${ids}-servers`}>Servers</h2>
        {data && data.servers.length === 0 && (
          <p className="mt-3 max-w-[62ch] text-ink-2">
            Not signed in to any remote server yet. Add one above, or run{" "}
            <code className="measured text-sm">ledgerline login URL</code> in a terminal.
          </p>
        )}
        {data && data.servers.length > 0 && (
          <ul className="panel ruled mt-4 overflow-hidden" aria-label="Servers">
            {data.servers.map((server) => (
              <ServerRow
                key={server.url}
                server={server}
                busy={busy}
                onSignIn={startSignIn}
                onCancel={(url) => cancel.mutate(url)}
                onSignOut={startSignOut}
              />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

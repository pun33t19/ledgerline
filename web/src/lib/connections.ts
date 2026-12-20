import type { ConnectionInfo } from "../api/types";

export type RowState = "signed-in" | "waiting" | "failed" | "signed-out";

/** Where a server's row stands: a sign-in started from the page wins over what's saved. */
export function rowState(server: ConnectionInfo): RowState {
  if (server.sign_in?.state === "waiting") return "waiting";
  if (server.sign_in?.state === "failed") return "failed";
  return server.signed_in ? "signed-in" : "signed-out";
}

const SOURCE: Record<ConnectionInfo["account_source"], string> = {
  id_token: "from the ID token",
  userinfo: "from the server's userinfo",
  none: "",
};

/** "alice@example.com", and who said so; or a plain note when the server never named the account. */
export function accountLine(server: ConnectionInfo): { name: string; source: string } | null {
  if (!server.signed_in) return null;
  if (!server.account) return { name: "The server didn't say which account", source: "" };
  return { name: server.account, source: SOURCE[server.account_source] };
}

/** What a sign-out achieved, in one sentence. */
export function signedOutMessage(host: string, revoked: boolean): string {
  return revoked
    ? `Signed out of ${host}. The server cancelled the tokens, and they're deleted here.`
    : `Signed out of ${host}. The server couldn't be told, so the tokens may still work there until they expire; they're deleted here.`;
}

import type { CheckResult, ConnectionInfo } from "../api/types";

export type RowState =
  | "waiting"
  | "failed"
  | "working"
  | "expired"
  | "refused"
  | "unreachable"
  | "check-failed"
  | "signed-in"
  | "signed-out";

const FROM_CHECK: Record<CheckResult["state"], RowState> = {
  working: "working",
  needs_sign_in: "expired",
  refused: "refused",
  unreachable: "unreachable",
  failed: "check-failed",
};

/** Where a row stands: a sign-in in progress, then the server's last answer, then what's saved here. */
export function rowState(server: ConnectionInfo): RowState {
  if (server.sign_in?.state === "waiting") return "waiting";
  if (server.sign_in?.state === "failed") return "failed";
  if (!server.signed_in) return "signed-out";
  return server.last_check ? FROM_CHECK[server.last_check.state] : "signed-in";
}

/** Check on its own when the page opens: signed in, nothing in progress, and no answer in the last minute. */
export const CHECK_EVERY_MS = 60_000;
export function needsCheck(server: ConnectionInfo, now: number = Date.now()): boolean {
  if (!server.signed_in || server.sign_in) return false;
  const last = server.last_check ? Date.parse(server.last_check.checked_at) : Number.NaN;
  return Number.isNaN(last) || now - last >= CHECK_EVERY_MS;
}

/** "checked at 19:42 · private-notes 0.1.0 · renewed the token", or the reason it isn't working. */
export function checkLine(result: CheckResult): { text: string; problem: boolean } {
  const at = new Date(result.checked_at);
  const when = Number.isNaN(at.getTime())
    ? "checked"
    : `checked at ${at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`;
  if (result.state === "working") {
    const parts = [when, result.server, result.renewed ? "renewed the token" : null];
    return { text: parts.filter(Boolean).join(" · "), problem: false };
  }
  return { text: `${result.detail ?? "The check failed."} (${when})`, problem: true };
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

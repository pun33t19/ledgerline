import { describe, expect, it } from "vitest";
import type { CheckResult, ConnectionInfo } from "../api/types";
import { accountLine, checkLine, needsCheck, rowState, signedOutMessage } from "./connections";

const server = (changes: Partial<ConnectionInfo> = {}): ConnectionInfo => ({
  url: "http://127.0.0.1:8095/mcp",
  host: "127.0.0.1:8095",
  signed_in: true,
  signed_in_at: "2026-12-20T10:00:00Z",
  account: "alice@example.com",
  account_source: "id_token",
  sign_in: null,
  last_check: null,
  ...changes,
});

const checked = (changes: Partial<CheckResult> = {}): CheckResult => ({
  state: "working",
  detail: null,
  server: "private-notes 0.1.0",
  renewed: false,
  checked_at: "2026-12-20T10:05:00Z",
  ...changes,
});

describe("rowState", () => {
  it("prefers a sign-in in progress over what is saved", () => {
    expect(rowState(server())).toBe("signed-in");
    expect(rowState(server({ signed_in: false }))).toBe("signed-out");
    expect(rowState(server({ sign_in: { state: "waiting", link: "http://x", error: null } }))).toBe(
      "waiting",
    );
    expect(rowState(server({ sign_in: { state: "failed", link: null, error: "no" } }))).toBe("failed");
  });

  it("lets the server's last answer override 'a token is saved here'", () => {
    expect(rowState(server({ last_check: checked() }))).toBe("working");
    expect(rowState(server({ last_check: checked({ state: "needs_sign_in" }) }))).toBe("expired");
    expect(rowState(server({ last_check: checked({ state: "refused" }) }))).toBe("refused");
    expect(rowState(server({ last_check: checked({ state: "unreachable" }) }))).toBe("unreachable");
    expect(rowState(server({ last_check: checked({ state: "failed" }) }))).toBe("check-failed");
    const waiting = { state: "waiting" as const, link: "http://x", error: null };
    expect(rowState(server({ last_check: checked(), sign_in: waiting }))).toBe("waiting");
  });
});

describe("needsCheck", () => {
  const at = Date.parse("2026-12-20T10:05:00Z");
  it("checks a signed-in server it hasn't asked in the last minute", () => {
    expect(needsCheck(server(), at)).toBe(true);
    expect(needsCheck(server({ last_check: checked() }), at + 30_000)).toBe(false);
    expect(needsCheck(server({ last_check: checked() }), at + 60_000)).toBe(true);
  });

  it("never checks a server that isn't signed in or is mid sign-in", () => {
    expect(needsCheck(server({ signed_in: false }), at)).toBe(false);
    const waiting = { state: "waiting" as const, link: "http://x", error: null };
    expect(needsCheck(server({ sign_in: waiting }), at)).toBe(false);
  });
});

describe("checkLine", () => {
  it("names the server and says when a token was renewed", () => {
    const line = checkLine(checked({ renewed: true }));
    expect(line.problem).toBe(false);
    expect(line.text).toMatch(/^checked at .+ · private-notes 0\.1\.0 · renewed the token$/);
  });

  it("gives the reason when the sign-in isn't working", () => {
    const line = checkLine(checked({ state: "needs_sign_in", detail: "Sign in again.", server: null }));
    expect(line.problem).toBe(true);
    expect(line.text).toMatch(/^Sign in again\. \(checked at .+\)$/);
  });
});

describe("accountLine", () => {
  it("names the account and who said so", () => {
    expect(accountLine(server())).toEqual({ name: "alice@example.com", source: "from the ID token" });
    expect(accountLine(server({ account: "bob", account_source: "userinfo" }))).toEqual({
      name: "bob",
      source: "from the server's userinfo",
    });
  });

  it("says plainly when the server never named the account, and nothing when signed out", () => {
    expect(accountLine(server({ account: null, account_source: "none" }))?.name).toBe(
      "The server didn't say which account",
    );
    expect(accountLine(server({ signed_in: false }))).toBeNull();
  });
});

describe("signedOutMessage", () => {
  it("is honest about whether the server cancelled the tokens", () => {
    expect(signedOutMessage("h", true)).toContain("The server cancelled the tokens");
    expect(signedOutMessage("h", false)).toContain("may still work there until they expire");
  });
});

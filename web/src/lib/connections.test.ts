import { describe, expect, it } from "vitest";
import type { ConnectionInfo } from "../api/types";
import { accountLine, rowState, signedOutMessage } from "./connections";

const server = (changes: Partial<ConnectionInfo> = {}): ConnectionInfo => ({
  url: "http://127.0.0.1:8095/mcp",
  host: "127.0.0.1:8095",
  signed_in: true,
  signed_in_at: "2026-12-20T10:00:00Z",
  account: "alice@example.com",
  account_source: "id_token",
  sign_in: null,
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

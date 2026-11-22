import { describe, expect, it } from "vitest";
import type { LedgerRecord } from "../api/types";
import { sessionTaint } from "./taint";

const entry = (seq: number, hash: string, taint: { tool: string; entry_hash: string | null } | null) =>
  ({ seq, entry_hash: hash, session_taint: taint }) as unknown as LedgerRecord;

describe("sessionTaint", () => {
  it("is null while nothing tainted the session", () => {
    expect(sessionTaint([entry(1, "a", null), entry(2, "b", null)])).toBeNull();
  });

  it("names the tool and the entry that recorded its output", () => {
    const ledger = [
      entry(1, "a", null),
      entry(2, "b", null),
      entry(3, "c", { tool: "read_ticket", entry_hash: "b" }),
    ];
    expect(sessionTaint(ledger)).toEqual({ tool: "read_ticket", entryHash: "b", seq: 2 });
  });

  it("still names the tool when that entry couldn't be written", () => {
    const ledger = [entry(1, "a", { tool: "get_issue", entry_hash: null })];
    expect(sessionTaint(ledger)).toEqual({ tool: "get_issue", entryHash: null, seq: null });
  });
});

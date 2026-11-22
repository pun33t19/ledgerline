// Where the protected side's session became tainted, read from its ledger. Pure: easy to test.
import type { LedgerRecord } from "../api/types";

export interface SessionTaint {
  /** The untrusted tool whose output first reached the session. */
  tool: string;
  /** The outcome entry that recorded that output (null if it couldn't be written). */
  entryHash: string | null;
  /** That entry's number in the ledger, if it's there. */
  seq: number | null;
}

/** Every entry written after the session was tainted carries `session_taint`; the first one tells us. */
export function sessionTaint(ledger: LedgerRecord[]): SessionTaint | null {
  const marked = ledger.find((e) => e.session_taint);
  if (!marked?.session_taint) return null;
  const { tool, entry_hash: entryHash } = marked.session_taint;
  const source = entryHash ? ledger.find((e) => e.entry_hash === entryHash) : undefined;
  return { tool, entryHash: entryHash ?? null, seq: source ? source.seq : null };
}

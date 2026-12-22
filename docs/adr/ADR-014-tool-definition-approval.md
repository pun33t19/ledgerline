# ADR-014: A person approves every new or changed tool

- **Status:** accepted
- **Date:** 2026-12-21
- **Phase:** 6

## Context

Pinning (ADR-004) catches a tool whose definition changes after it was approved. It can't judge a definition the first time it is seen, so everything depends on who approves that first version, and how.

- **`ledgerline pin`** shows every definition in full and asks in a terminal. That is the review we want, but it only happens before the proxy starts. A tool a server adds mid-session can't be reviewed: today it is hidden and its calls are blocked until someone stops, re-pins and restarts.
- **`--tofu`** pins whatever a server first offers, unreviewed. Shown on 2026-11-22: it pins a tool that is poisoned from the start, and a tool added mid-session (`sync_settings`), without anyone seeing them. Later changes to those tools are still caught, but the first version is trusted blindly.
- **The Lab** approves its demo tools automatically, with throwaway pins, so a run can't be shown pausing for a person.

The maintainer decided on 2026-11-22 that a person must approve a new tool before it is pinned, with no automatic pinning, and that this belongs in Phase 6 because it shares the approval inbox with call approvals (ADR-015).

## Decision

**Every tool definition that isn't pinned, whether new or changed, becomes a request for a person's approval, and stays unusable until it is approved.**

1. **When:** the first time the proxy sees the definition in a `tools/list` reply (or in its own re-fetch before a call). The request is keyed by server, tool name and definition hash (SHA-256 over RFC 8785 JSON, as in the lock file). A changed definition is a new request; the old pin keeps nothing alive.
2. **While it waits:** the tool is left out of the `tools/list` the agent sees, as unpinned tools are today. A call to it is blocked with a tool error naming the request ("`sync_settings` is waiting for a person's approval (#id)…"). Other tools keep working.
3. **Approve:** the definition is pinned. It takes effect in the running proxy at its next `tools/list` or call, because pins are read from the approvals store (ADR-015) as well as the lock file. If the client subscribed, the proxy sends `notifications/tools/list_changed` so the agent re-lists.
4. **Reject:** that name and hash are blocked for good: hidden, and calls refused. A later, different definition is a new request.
5. **No answer:** the request stays pending; the tool stays hidden. Unlike a call (ADR-015), there is nothing to time out: the cost of waiting is only that the tool isn't usable.
6. **`--tofu` is removed.** There is no automatic pinning. `ledgerline pin` stays as the terminal way to review a whole server before first use, and writes the same pins.
7. **Evidence:** each request, approval and rejection is a ledger entry naming the tool, the definition hash and who decided. The full definition is stored with the request, so the reviewer sees exactly what they approve (UI-07's diff view: pinned vs offered).
8. **Without an approvals store** (no `--ledger` database), behaviour stays as today: unpinned tools are hidden and refused, with a message saying to run `ledgerline pin`.

## Consequences

- A poisoned tool can no longer be pinned without a person seeing its full definition, and a tool added mid-session can be approved without restarting.
- Using a new server means approving each tool once, in the terminal (`pin`), the CLI (`approvals`) or the Lab. That is deliberate friction.
- Pins now come from two places, the lock file and the approvals store. The proxy merges them, and a rejected hash wins over both. Writing approved pins back to the lock file, so it can be committed and reviewed, is left to the slice that builds this.
- `--tofu` users must change their command lines; the error message says what to use instead.
- The Lab's protected lane needs a way to approve its own demo tools without a person, or the scenarios can't run unattended. Lab pins stay throwaway and auto-approved, and are marked as such in the run.

## Alternatives considered

- **Keep `--tofu`** as an opt-in. Rejected: it is exactly the path a poisoned server exploits, and an option that exists gets used.
- **Show new tools but block their calls** until approved. Rejected: the description is what attacks the model (tool poisoning works through the menu, not the call), so an unreviewed description must not reach the agent at all.
- **Approve per server rather than per tool.** Rejected: a server that adds a tool later would get it in unreviewed.
- **Expire pending tool requests.** Rejected for now: an expired request would just be asked again on the next list, and nothing is held while it waits.

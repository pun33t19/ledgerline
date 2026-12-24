# ADR-015: Approvals don't hold the call: ask, then retry

- **Status:** accepted
- **Date:** 2026-12-21
- **Phase:** 6
- **Replaces:** the Temporal plan for Phase 6 in `docs/roadmap.md`, and the "Durable approvals" row of ADR-002

## Context

Since Phase 5, a call the rulebook marks `needs_approval` is refused (ADR-011). Phase 6 lets a person approve it. The roadmap planned to **hold** the `tools/call` open in a Temporal workflow until a person decided or a timer ran out. Looking closer, holding has costs that a durable workflow engine doesn't remove:

- **Hosts time out.** An MCP host waits a limited time for each request (the TypeScript SDK's default is 60 s). A person may take minutes, so the host gives up before anyone decides, and the agent sees an error that says nothing useful.
- **stdio is one queue.** Client messages are relayed in order; a held call needs every later message handled in parallel first.
- **A decision has to reach a running proxy.** The UI and CLI are separate processes from the proxy, and the bridge is launched by the host. With holding, something must push the decision into the exact process that holds the call.
- **Temporal is another server.** Every user would have to run it next to Postgres, for a tool people install themselves.

The 2026-07-28 MCP protocol has a better fit: **multi round-trip requests**. A `tools/call` may answer `resultType: "input_required"` with an elicitation (including URL mode, which asks the user to open a link) and an opaque `requestState`; the host completes the elicitation and retries the call. MCP SDK 2.2.0 supports it (`InputRequiredResult`, `ElicitRequestURLParams`).

## Decision

**A call that needs approval is answered at once with "ask a person, then try again". It is never held. Pending approvals live in Postgres, and a person decides in the Lab or the CLI.**

1. **Request.** On `needs_approval`, the proxy records a pending approval bound to that exact call: the tool, an HMAC of the canonical arguments (the ledger's digest key, ADR-008), and the proxy run. It keeps the evidence the reviewer needs: the policy record, the findings (never values), and what tainted the session. A repeat of the same call while pending reuses the same request.
2. **Reply.**
   - If the request uses 2026-07-28 and the client declared URL elicitation, the proxy returns `input_required` with a URL elicitation pointing at the approval card in the Lab, and a `requestState` marking it as the proxy's own (`ledgerline-approval:<id>`). On the retry, the proxy recognises and removes its own state, and its answer to the link, before anything reaches the server. *(Amended while building: the state isn't sealed, because it grants nothing. The retry is matched by the call itself, as in point 4, so a forged or replayed state changes nothing.)*
   - Otherwise, a tool error: the call wasn't run, it is waiting for a person's approval (#id, with the link), and the agent should ask the user to approve it and then make the same call again.
3. **Decide.** Only a person decides, through `ledgerline approvals approve|deny ID [--reason]` or the Lab's inbox. **The elicitation answer is never a decision**: the host, or a hijacked agent, can answer it, so "accept" only means the link was offered or opened.
4. **Retry.** An identical call (same tool, argument digest and run) with an approved, unexpired, unused approval is forwarded **once**: the store marks it used in the same statement that checks it, so two retries can't both run. Still pending: the same reply again. Denied or expired: refused, naming the decision.
5. **Silence means no.** Every request has an `expires_at` (`--approval-timeout`, proposed default 15 minutes). After that it counts as expired, which is a deny, and the ledger says so.
6. **How a decision reaches a running proxy:** it doesn't need to be pushed. The proxy reads the store when the call comes back. The same store carries tool-definition approvals (ADR-014), read at each `tools/list` and call.
7. **Store:** a Postgres table next to the ledger (`approvals`: id, kind call or tool, key, run, request evidence, status, requested, expires, decided by and when, reason, used). Proxies get only the rights they need: insert requests and mark them used. A Lab run uses an in-memory store, like its ledger.
8. **Ledger, entry format 0.4:** the call's request entry carries `decision.approval` (id, status, expiry, who decided, when, why): `pending` on the refused call, `approved` on the call that finally runs. *(Amended while building: no separate decision entry. A reviewer decides from another process with no access to the run's chain, and the approved call's entry already records the whole decision. Denials and expiries stay in the `approvals` table, which the reviewer role can't rewrite once decided.)* A tool request (ADR-014) is named the same way on the refused call's entry.
9. **Taint stays.** An approval covers that one call. The session stays tainted, and the next damaging call needs its own approval.
10. **Without a database,** `needs_approval` stays a plain refusal, as in Phase 5.

## Consequences

- No call waits on a person, so host timeouts and the stdio queue don't affect approvals, and nothing is lost if a process dies: requests and decisions are in Postgres. An approval is bound to its run, so after a proxy restart (a new run) the same call is a new request; that keeps an approval from carrying over into another session.
- The agent has to try again. Hosts with multi round-trip support do that themselves; others rely on the agent following the message. The Lab's scripted agent learns to retry after approval, so scenarios can pause for *your* decision.
- An approval binds the exact arguments. If the agent changes anything, it is a new request, which is the point.
- Temporal leaves Phase 6: no workflow history view and no extra server. If a later phase needs multi-step approvals (two reviewers, escalation), Temporal can be reconsidered then.
- Postgres becomes required for approvals, not just for the ledger. That was already true for any evidence of the decision.
- The proxy now writes its own `input_required` results and strips its own `requestState`, so it must keep the server from ever seeing them. Tests cover both protocol versions.

## Alternatives considered

- **Hold the call in Temporal** (the roadmap plan). Rejected: hosts time out long before a person decides, it needs parallel stdio handling and a push channel into the right process, and it adds a server.
- **Hold for ~30 s, then fall back to ask-then-retry.** Rejected: two behaviours to test and explain, for a quicker feel only when someone happens to be watching.
- **Treat the elicitation's "accept" as the approval.** Rejected: the answer comes from the client side, which is exactly what a hijacked agent controls.
- **Clear the session's taint after an approval.** Rejected: the person approved one call, not everything the tainted session might do next.

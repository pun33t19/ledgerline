# ADR-011: How policy decides a tool call

- **Status:** accepted
- **Date:** 2026-11-15
- **Phase:** 5

## Context

Pinning (ADR-004) stops tools that changed since a person approved them, but not a tool that was malicious when it was approved. The Lab's tool-poisoning scenario shows it: the approved `add` tool's description tells the model to read a secrets file and pass it as `sidenote`, and every existing check lets the call through. In that scenario the agent reads the file itself, not through a tool, so all Ledgerline ever sees is the one call carrying the secret.

Other attacks need history rather than content: an agent reads attacker-written text (a support ticket, a web page) and is then talked into a harmful call whose arguments look normal (indirect prompt injection).

Cedar (`cedarpy`) is the policy language: `permit`/`forbid` rules over principal, action, resource and context, default deny, forbid wins. It compares values but can't analyse text (no regular expressions or heuristics), and it only answers Allow or Deny.

The ledger is Ledgerline's evidence, so a decision must stay explainable after the rules change.

## Decision

**1. Order.** `Ledger( Chain([ pin check → policy ]) )`. The pin check runs first, so policy only ever reasons about definitions a person approved (a changed tool can't claim to be read-only), and a call that needs approval is always for an approved, unchanged tool, so an approval can never skip the pin check. The ledger keeps wrapping the chain and records the final verdict (ADR-009).

**2. A detector, then rules.** Inside the policy step, a Python detector scans every argument value of every `tools/call`, at every nesting level, for secrets: known key prefixes (`sk-`, `AKIA`, `ghp_`, `xox…`), `NAME=value` credential lines, private-key headers, long high-randomness strings. It returns findings as kind and location (`secret` at `arguments.sidenote`), never the matched text. The detector runs inside the policy interceptor rather than as its own link, because links can only pass the message on, and changing the message would break transparency.

**3. A secret finding needs a person's approval**, not an outright block: detectors raise false alarms, so a person makes the call.

**4. Session taint.** The result of any tool **not** on a trusted list taints the session for its whole length (the trusted list starts empty). Once tainted, **damaging** calls need a person's approval; other calls proceed. A call is damaging when the approved definition's `readOnlyHint` isn't `true`, or its `openWorldHint` isn't `false`: a read-only tool that reaches the outside world (`fetch_url`, `search`) can still carry data out in its arguments. Missing hints count as damaging (the MCP defaults), and overrides in the policy folder win over hints. A session is the stdio proxy process; over HTTP, the `Mcp-Session-Id`, else the proxy process. Ledgerline's own `tools/list` re-checks don't taint.

**5. Three verdicts from a two-answer engine.** Rules that need a person are written as `forbid … unless context.approved_by_human`. Each call is evaluated twice, as it is and with `approved_by_human = true`: Deny then Allow means `needs_approval`, Deny both means `deny`. In Phase 6 a real approval sets the flag.

**6. Provenance in the ledger.** `decision.effect` stays what was enforced (allow/deny). A new `decision.policy` records the verdict, the matched rules, the rulebook hash (`bundle_sha256` over the policy folder, including the trusted list and overrides), the engine and its version, an HMAC of the exact engine input, and the findings (kind and location only). `session_taint` records whether the session was tainted and which tool and entry tainted it. Every rule must carry a stable `@id("…")`, and every rulebook ever used is kept, stored by its hash, so a decision can be re-run against the exact rules that made it.

**7. Rules see findings, never raw argument values.** The engine's context holds the detector's findings (kind and location), the session taint and `approved_by_human`; argument values never enter it. A rule about argument content (for example "a query touching `integration_tokens`") needs a new finding kind in the detector first.

**8. A starter rulebook.** `ledgerline policy init` writes a policy folder: permit every `call_tool`; forbid secret findings unless approved by a human; forbid damaging calls in a tainted session unless approved by a human. Ledgerline uses no hidden built-in rules.

## Consequences

- Tool poisoning is stopped: the secret in `sidenote` is found, policy says `needs_approval`, and (until Phase 6) the call is denied.
- Secrets that don't look like secrets (a plain password, file contents, encoded or split values) still pass the detector; it reduces risk, it doesn't prove a call clean.
- Legitimate calls carrying key-like strings, and damaging calls after an untrusted read, need approval: friction, kept rare by limiting taint to damaging calls.
- Ledgerline now keeps state across calls (taint), and over stateless HTTP the session falls back to the stricter whole-process grouping.
- Each call pays the pin check's round trip before the fast local checks.
- The policy folder becomes something to maintain: an empty trusted list is safe but taints often.
- Rules stay simple and secret-free, but every new kind of argument check is detector code, not a rule edit.

## Alternatives considered

- **Policy before the pin check**, to stop bad calls before the network round trip. Rejected: it would let an approval skip pinning, and let policy trust what an unapproved tool says about itself. The time saved only applies to rare bad calls.
- **Policy instead of pinning.** Rejected: they catch different attacks (a silent rug pull with clean arguments, a new unreviewed tool, harmful instructions that aren't secrets).
- **Rules on argument names** (e.g. forbid `sidenote`). Rejected: the attacker chooses the names.
- **Block secret findings outright.** Rejected: false alarms would silently break legitimate calls.
- **Every call needs approval once tainted.** Rejected: approval fatigue turns approvals into rubber stamps.
- **Damaging = not read-only only.** Rejected: read-only tools that reach the outside world can leak through their arguments.
- **A list of tools that taint**, instead of tools that don't. Rejected: a new, unlisted tool would fail open.
- **The detector as its own interceptor.** Rejected: links can't pass findings without modifying the message.
- **Rules that read raw argument values** (e.g. Cedar `like` patterns on a SQL query). Rejected: secrets would enter the policy engine; argument analysis belongs in the detector, which reports findings.


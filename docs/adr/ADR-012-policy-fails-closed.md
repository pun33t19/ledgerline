# ADR-012: Policy fails closed

- **Status:** accepted
- **Date:** 2026-11-15
- **Phase:** 5

## Context

Phase 5 adds new ways for the protected path to break: the policy engine (`cedarpy`) can raise an error, the secret detector can fail on an unusual argument, and the policy folder can contain a mistake. Every existing control already fails closed: the pin check blocks a call when it can't confirm the tool's definition, and the ledger blocks a call it can't record (ADR-009).

The roadmap suggested one exception: let read-only tools through when policy fails, so a policy bug doesn't stop harmless reads.

Phase 5 can also return `needs_approval` (ADR-011), but the approval system only arrives in Phase 6. Over stdio there's no terminal to ask in: Ledgerline's stdin and stdout are the protocol.

## Decision

1. **Any error in the detector or the engine denies the call**, read-only or not. The ledger records it with control `policy`, effect `deny`, and a reason naming which part failed ("detector error" or "policy engine error").
2. **An invalid policy folder stops Ledgerline from starting**: rules that don't parse, a rule without `@id`, or a trusted-tools list or overrides file that doesn't parse. The rulebook hash is computed at startup.
3. **Until Phase 6, `needs_approval` is enforced as deny.** The ledger records `policy.verdict: needs_approval` with `effect: deny`. The model is told plainly that the call needs a person's approval, was not run, that approvals aren't available in this version, and that it should tell the user rather than retry. The message names the rule and the finding's kind and location, never the value. In Phase 6 the same verdict pauses the call for a real approval instead.

## Consequences

- A bug in the detector or the rules stops traffic until it's fixed: availability gives way to safety, as it already does for the pin check and the ledger.
- No input can buy a looser decision by making Ledgerline fail: if errors let read-only tools through, an attacker would have a reason to craft arguments that crash the detector.
- Configuration mistakes surface at startup, not on the first sensitive call.
- In Phase 5, sessions that hit approval rules lose those actions until Phase 6. The Lab's tool-poisoning scenario becomes safe, which is the phase's exit test.

## Alternatives considered

- **Fail open for read-only tools** (the roadmap's suggestion). Rejected: it turns a policy error into a route around policy, and "read-only" itself depends on the policy step working.
- **Start with a broken rulebook and deny everything.** Rejected: an always-denying proxy looks like a working one with strict rules; refusing to start makes the mistake visible.
- **Allow `needs_approval` calls until Phase 6 and only record them.** Rejected: tool poisoning would still succeed, and the protection would exist only on paper.
- **Tell the model it is "waiting for approval".** Rejected for Phase 5: nothing is waiting, so a model might stall or retry for an approval that never comes.

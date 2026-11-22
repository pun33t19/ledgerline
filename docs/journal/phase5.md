# Phase 5 journal — Policy engine, taint and decision provenance

## Reading checklist

- [ ] Anderson, *Security Engineering*, the access-control chapter: subjects, objects, policies
- [ ] The Cedar paper (Cutler et al., OOPSLA 2024): permit/forbid, default deny, forbid wins, why the language is analysable
- [ ] `cedarpy` README: `is_authorized_batch`, entities, diagnostics
- [ ] MCP tool annotations: `readOnlyHint`, `destructiveHint`, `openWorldHint` and their defaults
- [ ] Beurer-Kellner et al., *Design Patterns for Securing LLM Agents against Prompt Injections*: why a session that has read untrusted content needs tighter rules
- [ ] Progent (programmable privilege control for LLM agents)
- [ ] Miller, Yee & Shapiro, *Capability Myths Demolished*
- [ ] ToolHive's Cedar authorization docs: another MCP project using Cedar
- [ ] General Analysis on the Supabase MCP token theft, and Invariant Labs on the GitHub MCP "toxic flow": the two incidents behind the new Lab scenarios
- [ ] ADR-011 (policy decisions) and ADR-012 (policy fails closed)

## Try it yourself

```sh
./demos/phase5.sh        # needs Docker: a rulebook, its tests, two attacks refused, the evidence in the ledger
make ui                  # the Lab: open "Policy" for the what-if evaluator, or run "Support token theft"
```

Write and test your own rulebook:

```sh
ledgerline policy init my-policy           # starter rules + settings.toml
ledgerline policy check my-policy          # parses, every rule has an @id, prints the hash
ledgerline policy test examples/policies/support   # cases.yaml → expected verdicts
ledgerline ui --policy my-policy           # try calls against your rules in the browser
ledgerline proxy stdio --policy my-policy --lock ledgerline.lock -- <server command>
```

Tests: `uv run pytest tests/policy -v` (detector, rulebook loading, engine, interceptor, taint through the proxy, the test runner and a speed check).

## What I learned (findings from building it)

- **Cedar skips a rule that fails and can still say Allow.** If one rule hits an error (say, it reads an attribute that isn't there), Cedar leaves that rule out and decides with the rest. With a permit-all rule in the book, a broken `forbid` would quietly become "allowed". So the engine treats *any* error in Cedar's diagnostics as a failed check, and a failed check denies the call (ADR-012).
- **Cedar only answers Allow or Deny, so "needs approval" comes from asking twice.** Each call is evaluated as it is and again with `approved_by_human = true`, in one batch. Deny then Allow means a person could unlock it; Deny both times is a plain deny.
- **Cedar can't loop over a list of records**, so findings reach the rules as two sets of words (`finding_kinds`, `finding_details`). Rules can ask "is there a secret?" but never see the secret itself, which is the point: values stay out of the engine and the ledger.
- **A test case written from the user's side found a detector bug the unit tests missed.** In `for: FAKE_API_KEY=…` the credential pattern matched `for:` first and swallowed the real key. Matching the value as a lookahead fixed it.
- **Shannon entropy rewards length.** A string of *n* characters can't score more than log₂ *n* bits per character, so short random tokens score lower than long ones. 4.2 bits per character, at least 32 characters, plus a digit and a letter, flags real keys without flagging ordinary words or hashes of known shape.
- **Allowed calls had no way to carry policy evidence to the ledger.** Decisions held only a reason and a control, and the chain passed nothing else on. Decisions now carry `evidence`, which the chain merges and the ledger records, and which is never sent on the wire.
- **An empty trusted list is safe but noisy.** In the Lab, every scenario stopped at its second call, because the first result tainted the session. The Lab trusts its own demo tools; the starter rulebook keeps the list empty, so a new user starts safe and widens it deliberately.
- **Controls now back each other up.** With policy on, switching pinning off no longer lets every rug pull through, because the rulebook catches the theft too. The coverage page shows this as "Stops it, backed up", and each scenario test switches off its named control *and* policy to prove the named one works on its own.
- **Tool poisoning moved from "not stopped" to stopped.** Pinning can't catch a tool that was malicious from day one, but the detector sees the secret in the arguments, however the tool asked for it.
- **A policy check costs about 0.1 ms** (p99 well under the 1 ms target), so asking Cedar twice per call is cheap.
- **A skipped test is a test that isn't running.** The Postgres tests skip locally when Docker is off, and it was off for all of Phase 5. So one Phase 4 test still expected a decision with no `policy` field, and nobody noticed until Docker came back for the demo. Format 0.2 always writes `policy` (null with no rulebook), so the test was the thing that was wrong. CI never skips these tests, so a push would have caught it too.

## Screenshots

Take your own with `make ui`: open "Policy" and press "Check this call"; then run "Support token theft" and find the "Session tainted" badge and the "tainted the session" marker in the Ledger tab.

## What surprised me

-

## Questions to carry into Phase 5b and Phase 6

- Tool-definition approval (still open): while a new or changed tool waits for a person, what does the agent see in its menu, what happens to calls that arrive meanwhile, and what if nobody ever answers? Does an approval apply to the running session at once?
- When a person approves a `needs_approval` call in Phase 6, should the session stay tainted for the calls after it?
- Over HTTP, taint is shared by the whole proxy process today. Should it follow `Mcp-Session-Id`?
- Silent BCC and shadowing (moved to Phase 11): a server whose *code* changes keeps the same tool definition, so pinning can't see it. Which finding would catch an extra recipient in the arguments?
- Phase 5b: which remote account made each call, recorded without ever touching the token?

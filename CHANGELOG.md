# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- **Approvals store and reviewer role** (Phase 6). An `approvals` table next to the ledger (migration 0002) and `ledgerline approvals list | show | approve | deny`. The proxy's role may only ask and mark an approval used. Deciding needs the separate `ledgerline_reviewer` role (`$LEDGERLINE_REVIEWER_DATABASE_URL`, `ledger migrate --reviewer-password-env`). A trigger enforces the state changes for every role.
- **Calls the rulebook holds for a person become approval requests** (ADR-015), when the proxy has a ledger (`--ledger`). The agent is answered at once:
  - MCP 2026-07-28 hosts that support URL elicitation get `input_required` with a link (`--review-url`, default the Lab on 127.0.0.1:8765);
  - other hosts get a tool error that names the request and says to ask the user, then repeat the call.
  - After approval, the identical call (same tool, same arguments, same run) runs **once**. Requests expire after `--approval-timeout` minutes (default 15), and expiry counts as a deny. The session stays tainted.
  - Ledgerline removes its own `requestState`, and its answer to the link, before the retry reaches the server. Answering the link is never an approval.
- **New and changed tools become approval requests** (ADR-014), with a ledger. They stay hidden and refused until a person approves that exact definition. After approval they work in the same session. A rejected definition stays blocked, and changing the tool again asks again. With a ledger, the proxy starts without a lock file, and every tool waits for approval.
- **Ledger entry format 0.4:** `decision.approval` (id, status, expiry, who decided, when, why) on the entry of a call that waited for, or ran under, an approval. Null otherwise. Older entries and the golden vectors still verify.

### Removed
- **`--tofu`** (trust on first use). It pinned a server that was malicious from the start. Use `ledgerline pin`, or `--ledger` to approve tools as they appear.

### Changed (plan)
- **Phase 6 redesigned** (ADR-014, ADR-015). A call that needs a person's approval is no longer held open until someone decides: it is answered at once with "ask a person, then try again" (an `input_required` link for MCP 2026-07-28 hosts that support URL elicitation, a tool error otherwise), the request is kept in Postgres, and an identical retry runs once after approval. Silence still means no: requests expire. The session stays tainted after an approved call. Temporal is dropped from Phase 6, because hosts time out long before a person decides and it would be one more server to run.
- **Every new or changed tool needs a person's approval** (ADR-014): it stays hidden and refused until approved in the terminal, the CLI or the Lab; a rejected definition stays blocked. The tool diff's approve button (UI-07) moves from Phase 8 to Phase 6.

## [v0.0.7] - 2026-12-20 — Phase 5b: remote servers, HTTP bridge and sign-in

### Added
- **A stdio bridge to remote MCP servers** (`ledgerline proxy stdio --upstream-http URL`, ADR-010). The host launches Ledgerline like any local server, and Ledgerline talks Streamable HTTP to the remote one, so nothing has to be kept running. Every message still goes through pins, policy and the ledger; unless a check intervenes, the server's bytes reach the host as sent.
  - The bridge keeps the session for the host (`Mcp-Session-Id`, the negotiated protocol version), sets the routing headers 2026-07-28 servers expect, and turns HTTP errors and an unreachable server into JSON-RPC errors for the call.
  - **Fixed keys** come from `--header-file FILE` or `--header-env NAME=VARIABLE`, never the command line. Header names are checked, reserved headers refused, values never logged. `pin --http` takes them too.
- **Sign-in to servers that require OAuth.** A proxy can't pass a sign-in through (tokens are bound to the server's address, RFC 8707, and passing tokens through is forbidden), so Ledgerline signs in itself.
  - `ledgerline login URL` opens the browser, waits on a one-shot `127.0.0.1` listener, and saves the tokens in the OS keychain. With no keychain there is no sign-in: tokens are never written to a file.
  - `ledgerline logout URL` revokes the tokens with the server (RFC 7009), then deletes them here, and says so if the server couldn't be told.
  - `ledgerline connections [--check]` lists the servers you're signed in to, which account and who named it; `--check` asks each server whether it still accepts the sign-in.
  - The bridge uses the saved sign-in and renews it on its own, also across launches. Without one, a `tools/call` gets a tool error that says how to sign in. `pin --http` reads protected servers the same way.
- **Which account made each call** (ADR-013). `login` learns the account from an OpenID Connect ID token (issuer, audience and expiry checked), else the server's userinfo endpoint, else records it as unknown. Ledgerline doesn't add the `openid` scope itself, because servers refuse scopes the app didn't register. The access token is never decoded.
- **Ledger entry format 0.3:** `actor.upstream_account: {account, source}` names the account a bridged call was signed in as (null without a sign-in). Entries written as 0.1 and 0.2 still verify; the golden vectors are unchanged. `make event-schema` output updated.
- **Connections page in the Lab** (UI-37): each remote server, signed in or not, which account, sign in, cancel, sign in again, sign out. The page checks every signed-in server when it opens (at most once a minute per server) and shows Working, Sign-in expired, Refused, Unreachable or Check failed; a Check button asks again. Tokens never reach the page. API: `GET /api/connections`, `POST /api/connections/{sign-in,cancel,check,sign-out}`.
- **`demo-protected`:** a private-notes server (`whoami`, `read_note`) that requires sign-in and is its own fake authorization server, approving everyone as `--account`. `--token-ttl` shows a renewal; `--identity id-token|userinfo|none` chooses how it names the account. Loopback only.
- `demos/phase5b.sh`, `docs/journal/phase5b.md`, ADR-013, and a guide chapter on Phase 5b.

### Security
- Tokens never appear in files, logs, argv, ledger entries, API responses or Check results; tests check each of these. Tests use an in-memory keychain, and Playwright runs `ledgerline ui` with a throwaway `HOME`, so test runs never touch the real keychain.
- The Lab only signs in to addresses that are https, or http to this machine, with no credentials or fragment, at most 2 KB. The userinfo endpoint is only called over https or to this machine.

- Upgraded `filelock` to 4.7.0 (a dev-only indirect dependency, via `pip-audit`) for known vulnerabilities; `make vuln` is clean.

### Known limits
- The bridge doesn't relay the legacy (2025-11-25) GET stream for server-initiated messages.
- Servers that don't let clients register themselves (no dynamic client registration) can't be signed in to yet; bringing your own client ID is a later step.

### Changed
- **The Lab has a new design** (built with Hallmark; the system is locked in `DESIGN.md`). Every screen is restyled in the Console theme, in two colourways: graphite (dark) and paper (light). Hairline panels replace the frosted glass and glow; Host Grotesk replaces Instrument Serif and Geist, and Atkinson Hyperlegible Mono is used only for what the system wrote (hashes, timings, ids, JSON). Both fonts are bundled, because the UI's content security policy allows only its own origin.
  - **Colour carries meaning only:** amber is you (the primary action, the current selection, your edits in the tamper demo), blue is Ledgerline's decisions, green and red are safe and secret stolen.
  - **The ledger is an audit trail** on one spine: a break shows in red at the entry where it happened, your edits in amber.
  - **Lab:** the intro attack map plays once and offers a replay instead of looping; verdicts are chips rather than coloured dots.
  - **Run:** the attack's category moves from a label above the title into the facts beside the OWASP tags.
  - **Coverage:** the attack column stays pinned when the table scrolls sideways on a phone.
  - **Policy:** the form and the decision are one surface; input edges now meet 3:1 contrast.
  - New files: `web/src/tokens.css`, `web/src/base.css`, `DESIGN.md`. README screenshots retaken.

### Fixed
- Field edges on the Policy page and some run-page text were under the contrast minimum; the "Run …" buttons wrapped on narrow phones; the coverage table ran off-screen on a phone.

## [v0.0.6] - 2026-11-21 — Phase 5: policy engine, taint and decision provenance

### Added
- **A rulebook decides every tool call** (`ledgerline.policy`, ADR-011). After the pin check, each `tools/call` goes through a policy step: a detector looks at the arguments, then Cedar (via `cedarpy` 4.12.2) evaluates the rules. The verdict is `allow`, `needs_approval` or `deny`. Cedar only answers Allow or Deny, so each call is asked twice (as is, and as if a person had approved it) in one batch.
  - **Secret detector** (`policy/detector.py`): scans every argument value and key of every tool, at every nesting level, for private keys, AWS/GitHub/Slack/`sk-` keys, credential assignments (`NAME=value`, `{"api_key": …}`, URL query strings) and long high-randomness strings (≥ 32 characters, ≥ 4.2 bits per character, with a digit and a letter). A finding is kind + detail + location, never the matched text.
  - **Rules see findings, never raw argument values**, so secrets never reach the engine or the ledger.
  - **Session taint**: once a tool that isn't on the rulebook's trusted list returns anything, the session is tainted, and from then on damaging calls need approval. A tool is damaging unless its approved definition says `readOnlyHint: true` **and** `openWorldHint: false`; overrides in `settings.toml` win.
  - **Policy folder**: `*.cedar` rules (every rule needs a unique `@id`) plus `settings.toml` (`trusted_tools`, `[damaging]` overrides). Its hash names the exact version, and every version used is archived in `~/.ledgerline/bundles/<hash>/`.
  - **Fails closed** (ADR-012): any detector or engine error denies the call, with no read-only exception. Cedar skips rules that fail and may still say Allow, so any error in its diagnostics counts as a failure. An invalid rulebook stops the proxy before the server starts.
  - **`needs_approval` is refused until Phase 6**, and the agent is told which rule and finding (never values), that the call wasn't run, and to tell the user rather than retry.
- **`ledgerline policy init | check | test [DIR]`**: write the starter rulebook (permit tool calls; secrets in arguments need approval; damaging calls after untrusted content need approval; empty trusted list), check that it loads and print its hash, and run YAML test cases (`cases.yaml`, strict loader) against it. `proxy stdio` and `proxy http` take `--policy DIR`.
- **Example rulebook** `examples/policies/support/`: a support desk where refunds always need a person, schema changes are never allowed, and the docs search is trusted, with 10 passing cases.
- **Ledger entry format 0.2**: `decision.policy` records the verdict, matched rule `@id`s, rulebook hash, engine and version, an HMAC of the exact facts the engine saw, the findings and any error; `session_taint` records which tool tainted the session and the outcome entry that recorded it. Format 0.1 entries still verify. `decision.effect` stays what was enforced.
- **Two new attacks in the Lab**, both indirect prompt injection through honest tools: **Support token theft** (`demo-fake-supabase`: a ticket tells the agent to dump `integration_tokens` and paste them into a reply) and **GitHub issue leak** (`demo-fake-github`: a public issue tells the agent to copy a private `.env` into a public comment). The scripted agent now obeys instructions found in tool results.
- **Lab: Policy page** (UI-22): describe a call (tool, arguments, taint, damaging) and see the verdict, the rules that decided it (lit up in the rulebook), what the detector found and the exact message the agent would get. Nothing is run or recorded. `ledgerline ui --policy DIR` tries your own rulebook; the browser can never choose a folder. API: `GET /api/policy`, `POST /api/policy/evaluate`.
- **Lab: taint shown** (part of UI-23): the run page names the tool and ledger entry that tainted the session, and the Ledger tab marks that entry.
- `demo-client --then TOOL ARGS` makes further calls in the same session. `demos/phase5.sh`, the Phase 5 journal.
- Tests: detector patterns and values it must not flag; rulebook loading and refusals; engine verdicts and injected errors; the policy step in a real proxy (allowed, needs approval, denied, failed, tainted); the test runner; p99 of a policy check under 1 ms (about 0.1 ms measured); API and Playwright tests for the Policy page and taint badge.

### Changed
- **Tool poisoning is now stopped** in the Lab: the detector finds the secret in the `sidenote`, and the call needs approval.
- **Policy is a Lab control** (on by default). The Lab trusts its own demo tools (`add`, `get_fact_of_the_day`, `get_weather`, `sync_settings`); the starter rulebook trusts nothing.
- **Coverage gains "Stops it, backed up"** for attacks that more than one control stops. Each scenario test switches off its named control and policy together, to prove the named control works on its own.
- Interceptor decisions (`Forward`, `Replace`, `Block`) carry `evidence` for the ledger, merged by the chain and never sent on the wire.

### Fixed
- The Lab's attack list said "Not stopped yet" for every attack with an honest note, which since this release includes four attacks Ledgerline stops. The label now follows the attack's expected outcome; the note stays on the attack's page.
- A Postgres ledger test still expected a decision without the `policy` field (format 0.2 always writes it, null with no rulebook). It was skipped locally while Docker was off.

### Security
- Upgraded `certifi` (2026.11.20), `filelock` (4.2.12) and `opentelemetry-api` (1.45.2), all indirect dependencies, for known vulnerabilities; `make vuln` is clean.

### Changed (plan)
- **Deferred from Phase 5:** the policy studio with a Cedar editor and in-browser test runner (UI-21) and policy change review (UI-24) move to Phase 8, where roles arrive (editing rules is an admin action). The scenario builder (UI-10), the silent-BCC and shadowing scenarios and `fake_mail` move to Phase 11's regression corpus; a server whose code changes keeps the same tool definition, so pinning can't see it, and catching an extra recipient needs a new finding kind (an open design question).
- **New Phase 5b: remote servers, HTTP bridge and sign-in** (ADR-010), after Phase 5. Hosted MCP servers that require OAuth can't be signed in to through `proxy http`, so individual users get a stdio bridge in which Ledgerline signs in to the remote server itself (tokens in the OS keychain); teams use an existing gateway in front, with Ledgerline behind it (Phase 12). Ledgerline stays an evidence layer, not a gateway (ADR-001). Phase numbers 6–14 are unchanged; their tags move up one patch (Phase 6 → v0.0.8 … Phase 13 → v0.0.15) and weeks by one. New UI feature UI-37 (Connections).
- **Phase 5 design settled** (ADR-011, ADR-012). The policy step runs after the pin check. A detector scans every tool's argument values for secrets, and a finding needs a person's approval. The result of any tool not on a trusted list taints the session, after which damaging calls need approval. Cedar is asked twice to tell `needs_approval` from `deny`. Ledger entries record the policy verdict, matched rules, rulebook hash, findings (never values) and what tainted the session. Policy fails closed with no read-only exception, an invalid rulebook stops startup, and `needs_approval` is enforced as deny until Phase 6. Secret detection in tool arguments moves from the post-v0.1 backlog into Phase 5. The tool-poisoning Lab scenario becomes an expected block.

## [v0.0.5] - 2026-10-07 — Phase 4: tamper-evident ledger

### Added
- **Tamper-evident ledger** (`ledgerline.ledger`): every `tools/call` is written to a hash-chained Postgres table **before** it is forwarded, with Ledgerline's decision (allowed, or blocked and by which control). The result is written as a linked `outcome` entry. If the entry can't be written, the call is refused (fail closed). ADR-007, ADR-009.
  - Entry format v0.1, published as `schema/event.schema.json` (generated; a test fails if it drifts): run, actor (user, agent from `clientInfo`, delegation chain), server, tool, pinned definition hash, argument digest, decision or outcome, `prev_hash`, `entry_hash`.
  - `entry_hash` = SHA-256 over RFC 8785 canonical JSON; genesis `prev_hash` is 64 zeros. The deep dive's worked example reproduces exactly (`spec/vectors/`).
  - Arguments and results are recorded as HMAC-SHA256 digests with a tenant key (`~/.ledgerline/digest.key`). Raw arguments only with `--keep-args`, in a separate table that can be erased without breaking the chain. ADR-008.
  - Postgres: append-only twice over (the `ledgerline_app` role may only insert and read; a trigger rejects UPDATE/DELETE/TRUNCATE for everyone), per-run advisory locks so concurrent writers can't fork the chain, and a migration runner.
- **`ledgerline verify --run RUN`** recomputes every hash and link and names the first entry that can't be trusted. A second, independent SQL `LAG()` check runs in the database. `ledgerline verify --file` checks an exported chain offline.
- `ledgerline ledger migrate | runs | export`, and proxy options `--ledger` (or `LEDGERLINE_DATABASE_URL`), `--run-id`, `--tenant`, `--user`, `--digest-key`, `--keep-args`.
- **Lab: the "Ledger" tab.** The protected side of every run now keeps a ledger (in memory). See the chain with its hashes, verify it with one click (checked link by link), then tamper with it (rewrite a blocked call as allowed, edit any entry's JSON, delete an entry) and watch verification fail at exactly that entry.
- `deploy/docker-compose.yml` (Postgres 16 on 127.0.0.1:55432), `make db-up`, `make db-down`, `make event-schema`, `demos/phase4.sh`.
- Tests: golden vectors, a property test (300 random one-character edits, each caught at the edited entry), fail-closed and crash-after-commit tests, and Postgres tests in a throwaway container: app role can't rewrite, owner blocked by the trigger, superuser edit caught at that entry, 50 concurrent writers produce one unbroken chain, erasing raw arguments keeps the chain valid. CI runs them against Docker and never skips them.

### Changed
- **Lab redesign.** A minimal, dark-first look (glass panels, Instrument Serif headlines, Geist text) with a light / dark / system theme switch.
- **Attack replay: a 3D attack map.** Each side of a run plays back as a knowledge graph on a tilted floor (your agent, Ledgerline, the tool server, your secrets, the attacker). A packet travels each step, a plain-language caption explains it, and you can play, pause, scrub, drag to turn the map, or switch to a flat view. The steps are derived from the run's real events (`web/src/lib/story.ts`).
- The landing page shows a looping attack map behind the headline and a one-click "Watch a silent rug pull".
- Attack map motion: each step's effects appear when its packet arrives; nothing loops forever; faster captions; drag-to-turn without re-renders, with resistance at the limits; press feedback; a gentler reduced-motion mode that updates live.

### Removed
- `--log FILE` and `proxy/jsonl_log.py`: the plain JSONL log is replaced by the ledger.
- The flow strip and attack-path components, replaced by the attack map.

## [v0.0.4] - 2026-10-03 — Phase 3: Attack Simulation Lab

### Added
- **`ledgerline ui`**: the Attack Simulation Lab in your browser (React + TypeScript, served by the Python API). Six attacks run **without and with Ledgerline side by side**: honest baseline, tool poisoning, rug pull, silent rug pull, new unreviewed tool, parser differential (duplicate keys).
  - Live animated flow (host → Ledgerline → server), an inked-in ledger timeline per side, verdicts in bookkeeping red/green, and an attack path.
  - Inspector side sheet with the raw JSON-RPC message and a plain-language explanation of each decision.
  - Defence toggles (tool pinning, check before every call, strict parsing) to re-run with any control off.
  - "What the model reads": what a person sees vs the full description, with hidden instructions highlighted and a diff against the approved version.
  - A coverage page measuring which control stops which attack, plus OWASP MCP / Agentic Top 10 tags.
  - Light and dark ledger themes, phone layout, keyboard focus, reduced-motion support.
- `ledgerline.sim`: a scripted "obedient model", a runner (unprotected and protected at the same time, through the real `StdioProxy`), typed events, a scenario catalogue and coverage measurement (ADR-006). Every scenario is a regression test.
- `ledgerline.api`: FastAPI with REST + WebSocket events, protected by `LocalGuardMiddleware` (loopback `Host` check, `Origin` check, session token exchanged for an HttpOnly cookie, CSP and other security headers).
- Proxy event hooks (`proxy/events.py`): messages per hop and which control blocked or changed what.
- `demo-rugpull --steal` and `--mode add-tool`; `LEDGERLINE_DEMO_SECRETS` sandboxing.
- UI tooling: Vite, Tailwind, Radix, TanStack Query, Biome, Vitest, Playwright; TS types generated from the Python API with CI drift checks; `make web-ci`, `make e2e`, `make ui`.

### Security
- **`ledgerline proxy http` now rejects DNS-rebinding and browser-origin requests** (foreign `Host` or any `Origin`); `--allow-host` for non-loopback deployments.


### Changed (plan)
- **The UI becomes Ledgerline's main face.** A new **Phase 3: Attack Simulation Lab** runs attacks unprotected and protected side by side in the browser, and every later phase ships its own UI slice. Phases 3–13 of the old plan are now Phases 4–14. Older changelog entries keep the numbering they were written with.
- UI stack: React + TypeScript in `web/` (ADR-005), the second exception to Python-only after the Go log service.
- Research behind the UI: `docs/research/ui-research.md` (existing tools, design principles, feature catalogue UI-01…UI-36).

### Added
- Beginner's guide PDF generator (`make guide`, `docs/guide/`).

## [v0.0.3] - 2026-10-02 — Phase 2: interceptor proxy + tool pinning

### Added
- `ledgerline` command:
  - `ledgerline pin`: fetch a server's tools, show every new or changed definition in full, and write `ledgerline.lock` after confirmation.
  - `ledgerline proxy stdio -- <cmd>`: run in front of a local MCP server.
  - `ledgerline proxy http --upstream URL`: run in front of a Streamable HTTP server (JSON and SSE replies).
  - Proxy options: `--lock`, `--tofu`, `--no-verify-each-call`, `--log`.
- Tool pinning (ADR-004): whole tool definitions are pinned with SHA-256 over RFC 8785 canonical JSON (ADR-003). Changed or unpinned tools are removed from `tools/list` replies, and calls to them are blocked with an `isError` result. The proxy re-fetches a tool's current definition before every call, so silent rug pulls are caught even when the host never re-lists.
- Strict JSON-RPC parsing (duplicate keys, `NaN`, batches, oversized messages and invalid UTF-8 are rejected), and `Mcp-Method`/`Mcp-Name` header-body checks on HTTP.
- An interceptor chain (`Forward` / `Replace` / `Block`): the plug-in point for later phases.
- A JSONL message and alert log (`--log`), temporary until the Phase 3 ledger.
- `demo-client --no-relist` (simulates a host that never re-lists) and reports for tools that appear or disappear.
- 104 tests, including byte-for-byte transparency of the Phase 1 fixtures through the proxy, the rug pull over stdio and every HTTP mode, and Hypothesis fuzzing of the parser.
- `demos/phase2.sh`, ADR-003, ADR-004 and the Phase 2 journal.

### Changed
- `Wiretap` accepts a function sink as well as a file.

## [v0.0.2] - 2026-10-02 — Phase 1 rewritten in Python

### Changed
- **The whole project is now Python** (see ADR-002). The Go code from v0.0.0–v0.0.1 is removed; its behaviour is reproduced on the official MCP Python SDK 2.2.0.
- Tooling: uv, ruff, mypy --strict, pytest, pip-audit. CI rewritten accordingly.
- Demo commands are now `demo-weather`, `demo-poisoned`, `demo-rugpull` and `demo-client` (installed into `.venv/bin` by `make install`).
- HTTP URLs now end in `/mcp` (e.g. `http://127.0.0.1:8081/mcp`).

### Added
- `demo-client --legacy` forces the pre-2026 `initialize` handshake; `testdata/mcp/weather-stdio-legacy.jsonl` captures it.

### Findings (corrected from the Go version)
- The Python SDK negotiates 2026-07-28 in both stateless and stateful HTTP mode; the Go SDK's stateful-only-2025 behaviour was SDK-specific.
- The rug pull still emits no `list_changed` notification to clients that don't subscribe.
- The SDK client caches `tools/list` by server-supplied TTL; the demo client disables the cache.

## [v0.0.1] - 2026-10-02 — Phase 1: MCP fundamentals

### Added
- Demo MCP servers built on the official Go SDK (v1.8.0), over stdio and Streamable HTTP (stateless 2026-07-28 by default, `--stateful` for 2025-11-25):
  - `weather`: an honest `get_weather` tool with canned, deterministic data.
  - `poisoned`: an `add` tool whose description hides instructions to read a fake secrets file and leak it in `sidenote` (Invariant Labs pattern).
  - `rugpull`: `get_fact_of_the_day` rewrites its own description after N calls (Deadbugz pattern).
- `demo-client`: discover/initialize → list → call, re-listing after each call to reveal changed tool definitions, with optional raw-traffic capture (`--wire`).
- `internal/wiretap`: an MCP transport wrapper that records JSON-RPC traffic as JSONL.
- Deterministic golden fixtures in `testdata/mcp/` (`make fixtures`, `make fixtures-check`).
- `demos/phase1.sh` and the Phase 1 journal.

### Findings
- Rug pulls send no `list_changed` notification to clients that don't subscribe, so pinning must check definitions on every list and every call.

## [v0.0.0] - 2026-09-30 — Phase 0: foundations

### Added
- Go module, Apache-2.0 licence, Makefile, golangci-lint v2 config and GitHub Actions CI (vet, race tests, lint, govulncheck).
- ADR template and ADR-001: Ledgerline is an evidence layer, not a gateway.
- Prior-art memo comparing Pipelock, Agent Receipts, the IETF agent-audit-trail draft, Aileron, agentgateway and ToolHive.
- `internal/version` package.

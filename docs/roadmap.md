# Ledgerline — Phase-by-Phase Roadmap

## Context

`Ledgerline beginner deep dive.md` proposes **Ledgerline**, an open-source *gateway-neutral evidence layer* for AI-agent actions. It sits between an agent host and its tools (MCP) / peer agents (A2A) and:

1. **Intercepts** every `tools/call` (and A2A `SendMessage`) — the Policy Enforcement Point (PEP).
2. **Decides** via an embedded policy engine (Cedar) with rules over findings about the arguments (never the raw values) + session taint — the PDP.
3. **Pauses** risky calls for durable human approval (timeout = deny).
4. **Records** every call, decision, approval and delegation hop in a tamper-evident ledger (hash chain → Merkle transparency log with signed, witnessed checkpoints).
5. **Proves** it: an offline `ledgerline verify` CLI, and a UI that makes all of this visible.
6. **Shows** it: the **UI is the product's main face**. It opens with an Attack Simulation Lab that runs real attacks with and without Ledgerline side by side, then grows each phase (evidence explorer, policy studio, approval inbox, Merkle visualizer, delegation graph, benchmark dashboards). Research: [research/ui-research.md](research/ui-research.md).

The honest novelty is *not* "a signed agent log" or "an MCP firewall with receipts" (Pipelock already ships rug-pull detection, tool policy, taint, HITL modes, signed receipts with four verifiers and a dashboard; see the 2026-10-03 re-check in prior-art.md). Ledgerline is an **authorization + evidence layer**, complementary to egress firewalls like Pipelock. It is the combination of: (a) a neutral event schema mapped to OTel GenAI / Agent Receipts / IETF agent-audit-trail, (b) a witnessed Merkle log with offline proofs, (c) MCP↔A2A delegation lineage, (d) signed policy-decision + approval provenance. **Never claim "first tamper-evident agent firewall."** See [prior-art.md](prior-art.md).

**Decisions:** **Python for everything** (ADR-002), with two exceptions: the Phase 9 transparency-log service `tlogd` in **Go** on Tessera (ADR-002 amendment), and the **UI in React + TypeScript** under `web/` (ADR-005, 2026-10-03). UI work starts in Phase 3 and every later phase ships a UI slice (decided 2026-10-03; phases after 2 were renumbered +1). Full roadmap before the first public release: the repo `pun33t19/ledgerline` is already public (Apache-2.0), but packages, the docs site and the launch wait for Phase 14 (decided 2026-12-21). ~20–25 h/week, ~28–30 weeks total. Commits authored only by the maintainer, never with Claude attribution.

**Status:** Phase 0 ✅ (v0.0.0) · Phase 1 ✅ (Go v0.0.1, rewritten in Python as v0.0.2) · Phase 2 ✅ (v0.0.3) · Phase 3 ✅ (v0.0.4) · Phase 4 ✅ (v0.0.5) · Phase 5 ✅ (v0.0.6) · Phase 5b ✅ (v0.0.7) · next: Phase 6, human approval.

---

## Stack

| Concern | Choice |
|---|---|
| Language / tooling | Python 3.12+ (dev on 3.14), `uv`, `ruff`, `mypy --strict`, `pytest` + anyio plugin, `pip-audit` |
| MCP | Official `mcp` SDK 2.2.0 (`MCPServer`, `Client`, stdio + Streamable HTTP, 2026-07-28 + legacy) |
| Proxy I/O | `anyio` subprocess pipes (stdio relay); Starlette ASGI app + `httpx` streaming client (HTTP reverse proxy) |
| Canonical JSON | `rfc8785` (RFC 8785 JCS) |
| Ledger store | Postgres 16 via `psycopg` 3 (async) + plain-SQL migrations applied by a small runner |
| Property / integration tests | `hypothesis`, `testcontainers` |
| Policy | `cedarpy` (Cedar); YAML policy test cases |
| Approvals | Postgres `approvals` table next to the ledger; MCP 2026-07-28 `input_required` + URL elicitation for the reply (ADR-015) |
| Telemetry | `opentelemetry-sdk` (+ `InMemorySpanExporter` in tests) |
| UI (ADR-005) | **React 19 + TypeScript** (strict), Vite, Tailwind CSS + Radix (shadcn/ui pattern), React Flow (`@xyflow/react`) for flows and graphs, Motion, Recharts, TanStack Query, Monaco, React Router; Biome lint; Vitest + Testing Library; Playwright e2e. Node 24 + npm |
| UI API | FastAPI (REST + WebSocket event streams) in `src/ledgerline/api/`; TS types generated with `openapi-typescript` (CI fails on drift); `ledgerline ui` serves API + built UI on 127.0.0.1 with a startup token and `Origin`/`Host` checks |
| Simulations | `src/ledgerline/sim/`: typed scenarios, scripted "hijacked model" agent, runner (unprotected vs protected), event sink interceptor; every scenario is also a pytest regression case |
| Merkle log | **Go exception:** `tlogd`, a small Go service on Tessera (C2SP tlog-tiles, signed checkpoints, witness cosigning) with an HTTP API; Python talks to it with `httpx` and verifies proofs independently in `ledgerline.tlog` |
| A2A | Official `a2a-sdk` |
| Eval | AgentDojo (Python), MCPTox |
| Load | `locust` + `pytest-benchmark` |
| Gateway adapter | `grpcio` Envoy ext_authz service |
| Docs / release | MkDocs Material; PyPI trusted publishing; Sigstore signing; CycloneDX SBOM; container image |

**Performance targets** (relaxed for Python per ADR-002): policy eval p99 < 1 ms; added latency per `tools/call` p50 < 10 ms, p99 < 50 ms; ≥ 500 ledger appends/s per chain; Merkle checkpoint lag 1–5 s.

## Repository layout (target)

```
ledgerline/
  pyproject.toml, uv.lock, Makefile
  src/ledgerline/
    cli.py                 # `ledgerline` command: proxy, pin, verify, policy, approvals, worker, serve, export, keygen
    jsonrpc.py             # JSON-RPC 2.0 parsing, framing, id correlation
    proxy/                 # interceptor.py, stdio.py, http.py, bridge.py (5b)
    auth/                  # oauth.py, keychain.py, identity.py, check.py: remote-server sign-in (5b) ✅
    pin/                   # canonical.py, lockfile.py, interceptor.py
    ledger/                # schema.py, hashing.py, digest.py, store.py, verify.py, interceptor.py, migrations/
    policy/                # detector.py, engine.py, bundle.py, interceptor.py (incl. taint), testrunner.py (Phase 5) ✅
    approval/              # workflow.py, activities.py, worker.py, interceptor.py
    telemetry.py
    tlog/                  # client.py (talks to tlogd), verify.py (independent RFC 6962 proof + checkpoint checks), integrator.py
    a2a/                   # proxy.py, lineage.py
    api/                   # FastAPI app for the UI: REST + WebSocket, serves web/dist (Phase 3)
    sim/                   # attack simulation engine: scenarios, scripted agent, runner, events (Phase 3)
    extauthz/              # gRPC ext_authz service
    demo/                  # demo servers + client (Phase 1) ✅
    wiretap.py             # ✅
  web/                     # React + TypeScript UI (Vite); src/{pages,components,api,features}, e2e/ (Phase 3)
  tlogd/                   # Go transparency-log service on Tessera (own go.mod), Phase 9
  schema/event.schema.json # PUBLIC event schema
  spec/                    # spec, conformance vectors, mapping tables
  tests/                   # unit, property, integration, e2e
  eval/                    # benchmark harness (uv dependency group "eval")
  load/                    # locustfiles
  deploy/docker-compose.yml
  docs/{adr,journal,research,guide}/, docs/roadmap.md, docs/prior-art.md
  demos/phaseN.sh
```

## How each phase is structured

**Read** (study first) → **Changes** (➕ added / ✏️ modified / ➖ removed, with descriptions; the PR description) → **What's new** (changelog entry) → **Test** → **Exit / demo**.

## Conventions (every phase)

- Ends with: `make ci` green (ruff, mypy strict, pytest) plus `make fixtures-check` and `make vuln` in CI; from Phase 3 also `make web-ci` (Biome, `tsc`, Vitest, build, type-drift check) and Playwright; an ADR for any real trade-off; `demos/phaseN.sh`; `docs/journal/phaseN.md` with UI screenshots; a `CHANGELOG.md` entry; the beginner's guide PDF extended (`make guide`); bump `__version__` and tag the next patch version (Phase 3 → v0.0.4, …).
- **UI slice rule:** from Phase 3, every phase ships the UI for what it builds (feature IDs `UI-xx` from `docs/research/ui-research.md`), designed with the `frontend-design` skill, with a Playwright test for its main flow. Polish and the app shell land in Phase 8.
- Testing pyramid: parametrized unit tests → `hypothesis` property/fuzz tests on every parser and on ledger/crypto invariants → `testcontainers` integration (Postgres) → end-to-end demo scripts → benchmarks and load tests.
- Commits: Conventional Commits, authored by the maintainer only.

---

## Phase 0 — Environment, scope & prior art ✅ (v0.0.0)

Repo, Apache-2.0, ADR-001 (evidence layer, not a gateway), `docs/prior-art.md` (checked 2026-09-30), CI. Toolchain converted to Python in v0.0.2.

## Phase 1 — MCP fundamentals ✅ (v0.0.2)

Demo servers `demo-weather`, `demo-poisoned`, `demo-rugpull`, `demo-client` (`--wire`, `--legacy`), `ledgerline.wiretap`, deterministic fixtures in `testdata/mcp/`, `demos/phase1.sh`. Findings: both handshakes must be supported; rug pulls send no `list_changed` to non-subscribers; clients cache `tools/list` by server TTL, so pin what the server sends.

---

## Phase 2 — Interceptor (PEP) + tool-definition pinning ✅ (v0.0.3)

`ledgerline pin` / `proxy stdio` / `proxy http`; `jsonrpc.py` (strict parsing: duplicate keys, NaN, batches and oversized messages rejected); `proxy/` (interceptor chain with Forward/Replace/Block, stdio relay, HTTP proxy with SSE, JSONL log); `pin/` (RFC 8785 fingerprints, lock file with full definitions, pin interceptor). Changed or unpinned tools are hidden from listings and blocked on call; the current definition is re-fetched before every call (ADR-003, ADR-004). 104 tests incl. byte-identical fixture replay through the proxy. Findings: per-call verification is what stops a silent rug pull; pinning detects change, not malice. Details in `CHANGELOG.md` and `docs/journal/phase2.md`.

---

## Phase 3 — Attack Simulation Lab v1 ✅ (v0.0.4)

**Built as planned, with these deliberate changes:** the 3-node flow strip is a small custom SVG (React Flow is kept for the Phase 10 delegation graph); tool approval from the UI (UI-07's approve button) and the full pinned-server registry (UI-25) move to Phase 8, because Lab runs use throwaway pins (UI-07's approve button has since moved to Phase 6, ADR-014); Monaco arrives with the Phase 5 policy studio; the HTTP header-mismatch scenario was dropped because the SDK server already rejects those, so the duplicate-key parser attack demonstrates protocol hardening instead. Details: `CHANGELOG.md`, `docs/journal/phase3.md`.

### Original plan

The UI's first and most visible piece. It runs the attacks we already have **unprotected and protected, side by side**, animating every message and naming the control that intervened. It also closes the DNS-rebinding gap found during the Phase 2 review.

**Read:** React docs ("Learn" section) and TypeScript handbook (basics, narrowing); Vite guide; React Flow quickstart; TanStack Query overview; FastAPI WebSockets; OWASP MCP Top 10 and OWASP Agentic Top 10 (ASI); MITRE ATLAS overview; DVMCP challenge list; evidence-first approval pattern (`docs/research/ui-research.md`); MCP spec security guidance on `Origin` validation and DNS rebinding.

**Changes:**

| | Path | Description |
|---|---|---|
| ➕ | `src/ledgerline/sim/scenario.py` | Typed `Scenario`: id, title, category, difficulty, framework tags (OWASP MCP, ASI, ATLAS), incident mirrored, server command, scripted agent steps, expected unprotected and protected outcomes, controls that matter |
| ➕ | `src/ledgerline/sim/catalog.py` | v1 scenarios: tool poisoning (honest limit: pinning approves it as-is), rug pull (re-listing host), silent rug pull (host never re-lists), new unreviewed tool appears mid-session, parser differential (duplicate keys), oversized message, HTTP header/body mismatch |
| ➕ | `src/ledgerline/sim/agent.py` | Scripted "hijacked model": obeys tool descriptions (reads the **fake** secret, fills the smuggling field); deterministic and free |
| ➕ | `src/ledgerline/sim/runner.py` | Runs a scenario unprotected (direct) and protected (real `StdioProxy`/`HttpProxy` with chosen controls); watches the exfil log; produces a verdict per mode |
| ➕ | `src/ledgerline/sim/events.py` + `proxy/events.py` | Typed event stream (`message`, `decision`, `alert`, `exfiltration`, `step`, `outcome`) from an `EventSink` interceptor; async bus |
| ✏️ | `demo/servers/rugpull.py` | `--mode add-tool` (adds an unreviewed tool instead of rewriting one) |
| ➕ | `src/ledgerline/api/app.py`, `api/routes/*.py` | FastAPI: `GET /api/scenarios`, `POST /api/runs`, `WS /api/runs/{id}/events`, `GET /api/runs/{id}`, `GET /api/pins`, `POST /api/pins/approve`, `GET /api/coverage`; serves `web/dist` |
| ➕ | `src/ledgerline/api/security.py` | 127.0.0.1 binding, random startup token (printed link, Jupyter-style), `Origin`/`Host` validation, CSP headers |
| ✏️ | `proxy/http.py` | Same `Origin`/`Host` validation for `ledgerline proxy http` (DNS-rebinding fix) |
| ➕ | `ledgerline ui` (`cli.py`) | Starts API + UI and opens the browser |
| ➕ | `web/` (Vite + React + TS) | App shell; **Lab** page (scenario catalogue, UI-01); **Run** page: split-screen unprotected vs protected (UI-02), animated React Flow message flow (UI-03), timeline + raw-message inspector (UI-04), defence toggles (UI-05), kill-chain strip (UI-09); **Tool view**: model's-eye vs user's-eye (UI-06) and pinned-vs-current diff with approve (UI-07); **Coverage** heatmap scenarios × controls × OWASP/ATLAS (UI-08); basic pinned-server list (UI-25); dark/light theme (UI-34) |
| ➕ | `web/src/api/schema.d.ts` | Generated from FastAPI's OpenAPI (`make web-types`); CI fails on drift |
| ➕ | `tests/sim/test_scenarios.py` | **Every scenario is a regression test**: asserts the unprotected and protected outcomes |
| ➕ | `tests/api/`, `web/src/**/*.test.tsx`, `web/e2e/lab.spec.ts` | API + WebSocket tests; component tests; Playwright: run "silent rug pull" in the UI → protected side shows "Blocked by pin check" |
| ✏️ | CI, Makefile | `web` job (npm ci, Biome, `tsc`, Vitest, build, Playwright, type-drift check); `make ui`, `make web-ci`, `make web-types` |
| ➕ | ADR-005 (UI stack, accepted), ADR-006 scripted vs live-model simulations | |
| ✏️ | `docs/guide/` | New section: the UI architecture and "React + TypeScript for Java developers" |

**What's new:** `ledgerline ui` opens an Attack Simulation Lab where anyone can watch an attack succeed without Ledgerline and fail with it, see exactly which control stopped it, inspect every message, and see coverage against OWASP/ATLAS. The local HTTP surfaces resist DNS rebinding.
**Test:** scenario outcomes in pytest (both modes); API/WebSocket tests; Vitest; Playwright e2e; `Origin`/`Host` tests for UI and proxy; screenshots in the journal.
**Exit:** `demos/phase3.sh` launches the lab; a recorded walkthrough of "silent rug pull" side by side. Tag v0.0.4.

---

## Phase 4 — Ledger v1: hash-chained Postgres + `verify` ✅ (v0.0.5)

**Built as planned, with these deliberate changes:** the ledger *wraps* the interceptor chain instead of being the last link, so calls another control blocks are recorded too (ADR-009); genesis `prev_hash` is 64 zeros (the deep dive's example reproduces exactly) rather than the IETF draft's `null` (ADR-007); raw arguments go to a plain erasable `ledger_args` table, opt-in with `--keep-args`, rather than an encrypted column (ADR-008); entries carry `kind` (`request`/`outcome`) and an `outcome` record linked by `request_hash`; Lab runs use an in-memory store with the same sealing and verifier, so the tamper demo edits a copy in the browser and the server verifies it (no superuser needed in the UI); `ledgerline verify --file` and `ledger export` were added for offline checks. Details: `CHANGELOG.md`, `docs/journal/phase4.md`.

### Original plan


**Read:** Schneier & Kelsey; AppMaster tamper-evident Postgres pattern; RFC 8785; NIST SP 800-92 overview; DDIA transactions chapter; psycopg 3 async docs.

**Changes:**

| | Path | Description |
|---|---|---|
| ➕ | `src/ledgerline/ledger/schema.py` | Pydantic `Event` v0: `schema_version, seq, ts, run_id, tenant, actor{user, agent, on_behalf_of_chain}, protocol, method, server, tool, tool_def_sha256, args_digest, result_digest, session_taint, decision, approval, trace_id, prev_hash, entry_hash` (`decision`/`approval` optional until Phases 5–6) |
| ➕ | `schema/event.schema.json` | Generated from the model; a test fails if it drifts |
| ➕ | `src/ledgerline/ledger/hashing.py` | `entry_hash = SHA-256(JCS(entry minus entry_hash))`; genesis `prev_hash` per ADR (IETF draft uses `null`) |
| ➕ | `src/ledgerline/ledger/digest.py` | `args_digest = HMAC-SHA256(tenant key, JCS(args))`; a plain SHA-256 of short args is brute-forceable |
| ➕ | `src/ledgerline/ledger/migrations/0001_ledger.sql` + `migrate.py` | `ledger_entries`; `ledger_args_encrypted` (deletable, for DPDP erasure); UPDATE/DELETE-blocking trigger; `ledgerline_app` role with INSERT/SELECT only; tiny migration runner |
| ➕ | `src/ledgerline/ledger/store.py` | Async append in a transaction under `pg_advisory_xact_lock(chain_id)`; reads by run/range |
| ➕ | `src/ledgerline/ledger/verify.py` + `ledgerline verify --run` | Recompute every hash and link; report first broken seq; plus a SQL `LAG()` comparison query |
| ➕ | `src/ledgerline/ledger/interceptor.py` | **Write-before-forward**: commit `request` entry before forwarding, `outcome` entry after |
| ✏️ | proxy chain | pin → ledger |
| ➖ | `proxy/jsonl_log.py` | Replaced by the ledger |
| ➕ | `deploy/docker-compose.yml` | Postgres 16 |
| ➕ | `spec/vectors/chain-001.json` | Golden entries + expected hashes (first try reproducing the deep-dive's example hashes) |
| ➕ | **UI slice** | Ledger explorer per run (UI-15); hash-chain visualizer with **live tamper demo**: edit an entry and watch verification fail at that link (UI-16); animated one-click verify (UI-17); Lab runs now write ledger entries and link to them |
| ➕ | ADRs: args HMAC + erasure; write-before-forward | |

**What's new:** every intercepted call leaves a hash-chained, append-only record written *before* the call runs; `ledgerline verify` proves the chain intact or pinpoints the edit, and the UI shows it happening.
**Test:** golden vectors; `hypothesis`: any single-byte edit fails verify at exactly that seq; 50 concurrent appenders → contiguous valid chain; testcontainers: app-role UPDATE rejected, superuser UPDATE caught; crash between commit and forward → entry exists, tool never ran; Playwright: tamper demo turns the chain red at the edited entry.
**Exit:** `demos/phase4.sh` tampers as superuser; CLI and UI point to the break. Tag v0.0.5.

---

## Phase 5 — Policy engine (PDP), taint & decision provenance ✅ (v0.0.6)

**Built as planned, with these deliberate changes:** session taint lives in the policy interceptor rather than a separate `taint.py`, and over HTTP it is shared by the whole proxy process for now (per-`Mcp-Session-Id` taint is a Phase 5b/6 question); the example is a folder, `examples/policies/support/` (`rules.cedar`, `settings.toml`, `cases.yaml`), and `cases.yaml` is not part of the rulebook hash; interceptor decisions gained an `evidence` channel so allowed calls carry policy evidence to the ledger; the Lab trusts its own demo tools while the starter rulebook trusts none; coverage gained a "backed up" state because policy now overlaps pinning; the speed check is a plain timing test (p99 ≈ 0.1 ms) instead of `pytest-benchmark`; `demo-client --then` was added for multi-call sessions. **Scenarios built:** Supabase token theft and GitHub issue leak (`demo-fake-supabase`, `demo-fake-github`); tool poisoning is now safe. **UI built:** what-if evaluator (UI-22) and the taint badge and ledger marker (part of UI-23). **Moved, 2026-11-21:** the policy studio with Monaco and the in-browser test runner (UI-21) and policy change review (UI-24) to Phase 8, where roles make editing rules an admin action; the scenario builder (UI-10), the silent-BCC and shadowing scenarios and `fake_mail.py` to Phase 11, with an open design question: a server whose code changes keeps its tool definition, so pinning can't see it, and an extra recipient needs a new finding kind. Details: `CHANGELOG.md`, `docs/journal/phase5.md`.

### Original plan

Design settled 2026-11-15 (ADR-011, ADR-012). Pinning asks "is this the tool I approved?"; Phase 5 adds "is this call acceptable?", from what the call carries and what the session has read.

**Read:** Anderson *Security Engineering* (access control); Cedar paper; Progent; *Capability Myths Demolished*; Beurer-Kellner *Design Patterns*; ToolHive Cedar docs; `cedarpy` README; MCP tool annotations (`readOnlyHint`, `destructiveHint`, `openWorldHint`).

**Changes:**

| | Path | Description |
|---|---|---|
| ➕ | `src/ledgerline/policy/detector.py` | Scans every argument value of every `tools/call`, at every nesting level, for secrets: known key prefixes (`sk-`, `AKIA`, `ghp_`, `xox…`), `NAME=value` credential lines, private-key headers, long high-randomness strings. Returns findings as kind + location (e.g. `secret` at `arguments.sidenote`), never the matched text |
| ➕ | `src/ledgerline/policy/engine.py` | Wraps `cedarpy`. Principal User/Agent; action `call_tool`; resource Tool with `damaging`; context `{findings, session_taint, approved_by_human}`; default deny. Cedar only answers Allow/Deny, so each call is evaluated twice (as-is, and with `approved_by_human = true`): Deny then Allow = `needs_approval`, Deny both = `deny` |
| ➕ | `src/ledgerline/policy/bundle.py` | Loads the policy folder (rules, trusted-tools list, damaging overrides); `policy_bundle_sha256` over sorted canonical files; every rule must carry `@id("…")`; every bundle used is kept, stored by its hash |
| ➕ | `src/ledgerline/policy/interceptor.py` | One link after the pin check: detector → facts → Cedar. Any error in the detector or engine denies the call (ADR-012). `needs_approval` = deny until Phase 6, telling the model the call needs a person's approval, was not run, and should be reported to the user, not retried (names the rule and finding, never values) |
| ➕ | `src/ledgerline/policy/taint.py` | Per-session taint: the result of any tool **not** on the trusted list taints the session for its whole length. Session = the stdio proxy process; over HTTP the `Mcp-Session-Id`, else the proxy process. Ledgerline's own `tools/list` re-checks don't taint |
| ➕ | `ledgerline policy init` | Writes a policy folder with the starter rulebook: permit every `call_tool`; forbid secret findings unless approved by a human; forbid damaging calls in a tainted session unless approved by a human. Empty trusted list |
| ➕ | `src/ledgerline/policy/testrunner.py` + `ledgerline policy test` | YAML cases → expected verdict |
| ➕ | `examples/policies/support.cedar`, `cases.yaml` | The deep-dive's permit/forbid rules, rewritten over findings and taint (rules can't read raw arguments) |
| ➕ | `src/ledgerline/demo/servers/fake_supabase.py` (`demo-fake-supabase`), `fake_mail.py`, `fake_github.py` | Realistic targets for injection scenarios |
| ✏️ | schema | `decision.effect` stays what was enforced (allow/deny); new `decision.policy{verdict (allow/deny/needs_approval), matched_rules, bundle_sha256, engine, engine_version, input_digest (HMAC), findings}`; `session_taint` records whether the session was tainted and which tool and entry tainted it; control `policy` |
| ✏️ | proxy chain | `Ledger( Chain([ pin check → policy (detector → Cedar) ]) )`: policy only ever sees approved definitions, and an approval can never skip the pin check |
| ✏️ | startup | Refuses to start if the rules don't parse, a rule lacks `@id`, or the lists don't parse (ADR-012) |
| ➕ | **New Lab scenarios** | Supabase token theft (indirect injection via ticket), postmark-style silent BCC, GitHub public-issue → private-repo leak, shadowing; the Phase 3 tool-poisoning scenario now **safe**: the detector finds the secret, policy says `needs_approval`, the call is denied (UI-11 incident replays) |
| ➕ | **UI slice** | Policy studio: Cedar editor (Monaco) + test runner (UI-21); what-if evaluator (UI-22); taint visualizer (UI-23); policy change review flagging widened permissions (UI-24); **scenario builder** for custom attacks saved as regression cases (UI-10). Not yet re-discussed after the 2026-11-15 design |
| ➕ | ADR-011, ADR-012 | Policy decisions (order, detector, taint, provenance); policy fails closed |

**What "damaging" means:** the approved (pinned) definition's `readOnlyHint` is not `true`, **or** its `openWorldHint` is not `false` (a read-only tool that reaches the outside world, like `fetch_url`, can still send data out; added 2026-11-15). Missing hints count as damaging (the MCP defaults). Overrides in the policy folder win over hints.
**Rules see findings, never raw argument values** (decided 2026-11-15, ADR-011): secrets stay out of the engine. A rule about argument content needs a new finding kind in the detector first.

**What's new:** a secret in any tool's arguments needs a person's approval; after a session reads untrusted output, its damaging calls do too; every entry records which rulebook version, rule and findings decided; policies can be written, tested and what-if'd in the UI.
**Test:** detector cases per pattern (and values it must not flag); parametrized policy tests; `policy test` in CI; Step 14 scenario (ticket read → session tainted → damaging `execute_sql` = `needs_approval`, denied); injected engine and detector errors → recorded deny; invalid rulebook → refuses to start; tool poisoning safe in the Lab; `pytest-benchmark` p99 < 1 ms; Playwright: what-if evaluator and scenario builder.
**Exit:** the tool-poisoning call and the hijacked query are blocked, with matched rule, findings and bundle hash in the ledger, shown side by side in the Lab. Tag v0.0.6.

---

## Phase 5b — Remote servers: HTTP bridge & sign-in (Week 12)

Added 2026-11-14 (ADR-010). Hosted MCP servers (Linear, GitLab, GitHub, Notion) mostly require OAuth sign-in, which can't pass through `proxy http`: the client's resource check rejects a proxy at a different address, and token passthrough is forbidden. For individual users, Ledgerline becomes a stdio bridge that signs in to the remote server itself. Teams put an existing gateway in front instead (Phase 12); Ledgerline stays an evidence layer (ADR-001).

**Read:** MCP authorization spec and security best practices (token passthrough); RFC 9728 (protected resource metadata); RFC 8707 (resource indicators); OAuth 2.1 for native apps (PKCE, loopback redirect, RFC 8252); the MCP SDK's `mcp/client/auth/oauth2.py`; `keyring` README.

**Changes:**

| | Path | Description |
|---|---|---|
| ➕ | `src/ledgerline/proxy/bridge.py` | stdio in, Streamable HTTP out: the host launches Ledgerline; every message still goes through the interceptor chain (pins, policy, ledger) |
| ➕ | `src/ledgerline/auth/oauth.py` | Wires the SDK's `OAuthClientProvider`: token storage, browser redirect, one-shot callback listener on `127.0.0.1`; refresh handled by the SDK |
| ➕ | `src/ledgerline/auth/keychain.py` | Token storage in the OS keychain (via `keyring`); tokens are never written to files, logs or the ledger |
| ✏️ | `cli.py` | `proxy stdio --upstream-http URL`; static keys with `--header-file FILE` or an environment variable (never a key in argv); `pin` signs in the same way, so protected servers can be pinned |
| ✏️ | schema | `actor.upstream_account`: which remote account a call used (never the token) |
| ➕ | `src/ledgerline/demo/servers/protected.py` + a fake authorization server | Demo server that requires OAuth sign-in, for tests and the Lab |
| ➕ | **UI slice** | **Connections** page: each remote server, signed in or not, which account, sign out; tokens never shown (UI-37) |
| ➕ | ADR-010 | Remote server sign-in: stdio bridge for individuals, gateway + adapter for teams |

**What's new:** hosted, OAuth-only MCP servers work through Ledgerline with full pinning, policy and ledger; the host launches the bridge, so nothing has to be kept running; static-key servers are supported too.
**Test:** sign-in → call → token refresh → sign-out against the fake authorization server, all in CI; the bridge passes a no-auth server's traffic byte-for-byte like `proxy stdio`; tokens never appear in logs, ledger entries or argv; `pin` of a protected server; Playwright: Connections page shows the signed-in account and signs out.
**Exit:** a protected demo server used through the bridge with pins and ledger entries naming the upstream account. Tag v0.0.7.

**Built as planned, with these deliberate changes:** the account comes from an OpenID Connect ID token, else the server's userinfo endpoint, else it is recorded as unknown; Ledgerline never adds the `openid` scope itself, because servers refuse scopes the app didn't register, and never decodes the access token (ADR-013, entry format 0.3). Signing in is an explicit step (`ledgerline login`, or the Connections page), because a bridge launched by the host has no screen and the host would time out waiting. **Added:** a Check (`connections --check`, and on the Connections page when it opens) that asks the server whether it still accepts the sign-in, since "signed in" otherwise only meant a token was saved; sign-in, cancel and sign-in-again from the Lab, not just sign-out; `--identity` and `--token-ttl` on the demo server. **Not done:** the bridge doesn't relay the legacy GET stream; servers without dynamic client registration need a client ID you bring yourself; the UI lists the servers you signed in to, not the ones running bridges use; HTTP taint is still process-wide. Details: `CHANGELOG.md`, `docs/journal/phase5b.md`.

---

## Phase 6 — Durable human approval (Weeks 13–14)

**Redesigned 2026-12-21 (ADR-014, ADR-015):** a call that needs approval is never held. It is answered at once with "ask a person, then try again", the request is kept in Postgres, and an identical retry runs once after a person approves. New and changed tool definitions go through the same inbox. Temporal is out of this phase: holding calls ran into host timeouts (often 60 s), the one-at-a-time stdio relay, and an extra server to run.

**Read:** MCP 2026-07-28 multi round-trip requests (`input_required`, `requestState`) and URL-mode elicitation, and the MCP SDK's `InputRequiredResult` / `request_state.py`; Postgres `UPDATE … RETURNING` for check-and-use in one statement; evidence-first approval card pattern; ADR-014, ADR-015.

**Changes:**

| | Path | Description |
|---|---|---|
| ➕ | `src/ledgerline/approval/store.py` + migration | `approvals` table next to the ledger: call and tool requests, evidence, status, `expires_at`, decided by/at, reason, used; in-memory store for the Lab. Proxies may only insert requests and mark them used |
| ➕ | `src/ledgerline/approval/interceptor.py` | On `needs_approval`: record or reuse the request for that exact call (tool, argument HMAC, run); reply `input_required` with a URL elicitation (2026-07-28 clients that support it) or a tool error naming the request; an approved, unexpired, unused identical retry is forwarded once |
| ✏️ | `src/ledgerline/pin/interceptor.py` | New or changed definitions become tool requests: hidden and refused until approved, blocked for good if rejected; pins read from the lock file and the store; `--tofu` removed (ADR-014) |
| ➕ | `ledgerline approvals list / show / approve / deny --reason` | Decide from the terminal; decisions are appended to the run's ledger chain |
| ✏️ | schema 0.4 | `approval{id, kind, decision, by, at, reason, decision_entry_hash}` on the request, decision and forwarded-call entries |
| ✏️ | `cli.py` | `--approval-timeout` (silence = deny when it passes) |
| ➕ | **UI slice** | **Approval inbox with evidence-first cards** (UI-26): action → evidence (failed or missing checks as ✗ rows) → agent verdict collapsed → approve/deny; full arguments; tainting content; matched rule; time left; keyboard shortcuts. **Tool diff and approve/reject** (UI-07, moved from Phase 8). Approval history linked to ledger entries (UI-27). Lab scenarios can pause for *your* approval |

**Slices:** (1) design and docs ✅; (2) store, migration and `approvals` CLI; (3) approval interceptor with the tool-error reply, ledger 0.4; (4) the `input_required` reply with URL elicitation, own `requestState` stripped before the server; (5) tool-definition approval, `--tofu` removed; (6) inbox UI, tool diff, the Lab pausing for you, Playwright; (7) close: demo, journal, CHANGELOG, guide, v0.0.8.

**What's new:** risky calls and new tools wait for a person without holding anything open; silence = deny; reviewers see evidence before verdicts; every request and decision is in the ledger, linked to the policy decision it answered.
**Test:** approve, deny and expiry → deny; two concurrent retries of an approved call → the demo server counts exactly 1 execution; a proxy restart keeps pending requests (a retry in the new run is a new request); a 2026-07-28 client with URL elicitation gets `input_required` and the server never sees the proxy's `requestState`; a legacy client gets the tool error; an approval doesn't clear taint; a new tool stays hidden until approved, then appears in the same session; a rejected hash stays blocked; Playwright: approve and deny from the inbox.
**Exit:** demo of a hijacked call waiting for approval, approved from the inbox, run once; inbox walkthrough. Tag v0.0.8.

---

## Phase 7 — Observability with OpenTelemetry (Week 15)

**Read:** OTel primer; OTel GenAI + MCP semconv (`semantic-conventions-genai`); W3C Trace Context. (Note: the MCP Python SDK already has `mcp/server/_otel.py`; read it.)

**Changes:** `src/ledgerline/telemetry.py` (OTLP setup; spans `tools/call <tool>`; policy + approval child spans; `traceparent` read/inject in `params._meta`); ledger stores `trace_id/span_id`; compose adds OTel Collector + Jaeger; ADR: traces are not evidence. **UI slice:** live traffic monitor (calls/s, blocks, alerts feed, added latency, links to traces) (UI-28).
**What's new:** decisions appear in existing tracing dashboards under the same trace ID as the ledger entry, and live in Ledgerline's own monitor.
**Test:** `InMemorySpanExporter` assertions on names/attributes/parents; manual Jaeger check; Vitest for monitor widgets. Tag v0.0.9.

---

## Phase 8 — App shell, auth & auditor workflows (Weeks 16–17)

Replaces the old "auditor console" phase: the views exist by now, so this phase makes them one polished product.

**Read:** OAuth 2.1 / OIDC basics for SPAs (authorization code + PKCE); OWASP ASVS (web auth sections); WCAG 2.2 essentials; the `frontend-design` skill.

**Changes:** **policy studio** moved from Phase 5: Cedar editor (Monaco) with the test runner in the browser (UI-21) and policy change review flagging widened permissions (UI-24), both admin-only; unified navigation and design system pass (UI-34); OIDC login for shared deployments, keeping the local token mode (UI-36); roles (viewer, approver, admin); pinned-server registry and settings (UI-25); **evidence report export** of a run or campaign as HTML/PDF (UI-14); guided tours and glossary pop-overs for beginners (UI-35); accessibility audit (keyboard paths, contrast, reduced motion); full Playwright suite of the Step 14 walkthrough; `ledgerline serve` for shared deployments.
**What's new:** one coherent, authenticated application for operators, approvers and auditors.
**Test:** Playwright across roles; axe accessibility checks in CI; auth tests (token, OIDC mock). Exit: screen recording of the full walkthrough. Tag v0.0.10.

---

## Phase 9 — Ledger v2: Merkle transparency log (Weeks 18–20)

**Language note:** this phase adds the project's Go code, `tlogd/`, so the log is built on Tessera (the library behind Sigstore's Rekor v2) instead of a hand-rolled tree. Everything that *uses* or *checks* the log stays in Python (and, in the browser, TypeScript). The log is built by Go code and checked by separately written Python and TypeScript code: independent implementations of RFC 6962.

**Read:** Crosby & Wallach; RFC 6962 + RFC 9162 (tree hashing, inclusion/consistency proofs, STH); C2SP `tlog-tiles`, `signed-note`, `tlog-checkpoint`, `tlog-witness`; Tessera README + codelab; Rekor v2 GA post; *Tour of Go* (just enough Go for ~300–500 lines); Merkle 1987 (skim).

**Changes:**

| | Path | Description |
|---|---|---|
| ➕ | `tlogd/go.mod`, `tlogd/main.go` | Go service (own module) wrapping Tessera with the POSIX storage driver. Exposes `POST /add` (leaf = ledger `entry_hash`, returns leaf index once integrated), serves the standard C2SP **tlog-tiles** static API (`/checkpoint`, `/tile/...`) that any tlog client can read |
| ➕ | `tlogd/signer.go` | Ed25519 note signer for checkpoints (`golang.org/x/mod/sumdb/note`); key from a file created by `ledgerline keygen` |
| ➕ | `tlogd/witness.go` | Sends new checkpoints to a witness (C2SP tlog-witness) and serves the cosigned checkpoint |
| ➕ | `tlogd/*_test.go`, `tlogd/Dockerfile` | Go tests (add → integrate → proof); container image for compose |
| ➕ | `src/ledgerline/tlog/client.py` | Python `httpx` client: submits entry hashes to `tlogd`, fetches checkpoints and tiles |
| ➕ | `src/ledgerline/tlog/verify.py` | **Independent** Python verification: RFC 6962 leaf/node hashing (0x00/0x01), inclusion and consistency proofs computed from tiles, checkpoint signature check with `cryptography` Ed25519 |
| ➕ | `src/ledgerline/tlog/integrator.py` | Background task: sends committed ledger entries to `tlogd`, records `(seq → leaf_index)` and checkpoints in Postgres |
| ➕ | `ledgerline keygen`, `ledgerline export --run X`, `ledgerline verify --offline bundle.json` | Key generation; export of entries + proofs + cosigned checkpoint; offline verification with no server or DB |
| ✏️ | migrations `0002_tlog.sql`; compose adds `tlogd` + a witness container |
| ✏️ | CI | Adds a Go job for `tlogd/` (`go vet`, `go test -race`, `govulncheck`) |
| ✏️ | Makefile | `make tlogd` (build), `make tlogd-test` |
| ➕ | **UI slice** | Merkle tree visualizer with inclusion-proof path and consistency proof between checkpoints (UI-18); witness and checkpoint status (UI-19); **drag-and-drop offline verifier running in the browser** in TypeScript, a third independent implementation (UI-20) |
| ➕ | ADRs: hash chain + Merkle; tlogd as a separate Go service | Why both layers are kept; why the log runs as its own process (the signing key and log history sit outside the agent host's and proxy's reach) |

**What's new:** compact inclusion proofs, witnessed signed checkpoints (no split views), fully offline audit on the same log library Sigstore uses, and proofs you can *see*.
**Test:** Go: Tessera integration tests in `tlogd/`. Python and TypeScript verifiers against **RFC 6962 / transparency-dev published test vectors** and against live `tlogd` proofs (cross-implementation); `hypothesis`: inclusion for random leaves, consistency as the tree grows; split-view checkpoint rejected by the witness; tampered bundle fails offline verify in CLI and browser; `tlogd` down → ledger keeps appending and the integrator catches up; measure checkpoint lag and proof size.
**Exit:** offline verify on a machine without DB access, from the CLI and by dropping a bundle into the browser. Tag v0.0.11.

---

## Phase 10 — A2A delegation lineage (Weeks 21–22)

**Read:** A2A spec v1.0; A2A enterprise guidance; A2ABreak; South et al.; RFC 8693 (`act` claim); WIMSE/AIMS draft; `a2a-sdk` docs.

**Changes:** `src/ledgerline/a2a/proxy.py` (intercept `SendMessage` + task lifecycle, ledger events with `protocol: "a2a"`); `a2a/lineage.py` (propagate `on_behalf_of_chain` + `parent_entry_hash` in metadata; map OAuth `act` claims); MCP calls inherit A2A task lineage; schema adds `parent_entry_hash`, `a2a{task_id, state, agent_card_sha256}`, `delegation_depth`; `src/ledgerline/demo/agents/` (agent A → agent B → fake-supabase). **UI slice:** interactive delegation graph with identity-loss highlights (UI-29); multi-agent Lab scenarios.
**What's new:** user → agent A → agent B → tool reconstructed from the ledger alone and drawn as a graph; identity loss at any hop flagged.
**Test:** 3-process demo rebuilt from ledger only; A2ABreak "identity dropped mid-chain" flagged; agent-card hash pinning; Playwright: graph renders the chain. Tag v0.0.12.

---

## Phase 11 — Security evaluation & regression corpus (Weeks 23–24)

**Read:** AgentDojo, MCPTox, MCPSecBench, MCP-SafetyBench; Nasr et al.; Qin et al.; Auditable Agents.

**Changes:** `eval/` (uv dependency group `eval`): AgentDojo suites wrapped as MCP servers behind Ledgerline; baseline vs Ledgerline runs with pinned models/seeds (utility, utility under attack, ASR); MCPTox runner; published eval policies. Lab scenarios become the incident regression corpus (Deadbugz, postmark BCC, GitHub toxic flow, Supabase token theft). Moved from Phase 5: the **scenario builder** for custom attacks saved as regression cases (UI-10), and the silent-BCC (`fake_mail.py`) and shadowing scenarios. Open design question before building them: a server whose code changes keeps the same tool definition, so pinning can't see it; catching an extra recipient or a cross-server instruction needs a new detector finding kind. `tests/tamper/` (agent with shell tries to delete/spoof its trace; external ledger + witness catch it). `docs/eval-report.md`, `docs/auditability-card.md`. **UI slice:** benchmark dashboard comparing published defences (UI-30); **live-model mode** in the Lab, running scenarios against a real LLM with transcript and cost cap (UI-12); **challenge mode** to get an attack past Ledgerline, with a local leaderboard (UI-13); coverage heatmap extended to full OWASP/ATLAS mapping (UI-08).
**What's new:** reproducible security claims ("under these benchmarks"), a permanent incident regression suite, and attacks you can try yourself.
**Test:** incident + tamper suites in CI; benchmark eval manual/nightly (token budget); live-model mode behind an explicit opt-in with a key. Tag v0.0.13.

---

## Phase 12 — Performance & gateway adapter (Weeks 25–26)

**Read:** DDIA stream processing; *Building Secure and Reliable Systems* (recovery); Envoy `ext_authz`; agentgateway / ContextForge (Python) plugin docs.

**Changes:** `demo-echo` server baseline; `load/locustfile.py` scenarios; `py-spy`/`cProfile` profiling and fixes (uvloop, batched commits, connection pooling); `src/ledgerline/extauthz/` gRPC ext_authz service + `ledgerline extauthz`; `deploy/agentgateway/` compose example; optional ContextForge plugin; optional outbox → NATS only if measured need; `docs/load-report.md`. Team sign-in to remote MCP servers is the gateway's job here: the compose example shows the gateway holding upstream tokens with Ledgerline behind it (ADR-010). **UI slice:** performance dashboard (UI-31); UI performance budget (bundle size, WebSocket throughput under load).
**What's new:** Ledgerline plugs into existing gateways; overhead measured, published and visible.
**Test:** targets from the Stack section; adapter integration test in compose; Lighthouse/bundle-size check in CI. Tag v0.0.14.

---

## Phase 13 — Schema spec, independent verifiers & upstream (Week 27)

**Read:** IETF agent-audit-trail draft (latest); Agent Receipts spec; OTel semconv contribution guide.

**Changes:** `spec/ledgerline-event-v0.1.md` (normative: fields, canonicalisation, hashing, checkpoint format, verification algorithm); frozen `schema/event.schema.json` v0.1; `spec/vectors/*.json` conformance vectors (valid/tampered chains, proofs, checkpoints, expected results); `verifiers/reference/`, an **independent clean-room verifier**; the browser TypeScript verifier (Phase 9) also runs every vector, giving independent implementations in three languages (Go builds, Python and TypeScript verify); `spec/mappings/{otel-genai,agent-receipts,ietf-agent-audit-trail}.md`. **UI slice:** schema explorer with field docs and live examples (UI-32).
**What's new:** a documented, testable format any implementation can verify. Exit: upstream issue/PR opened. Tag v0.0.15.

---

## Phase 14 — Open-source launch v0.1.0 (Weeks 28–29)

**Read:** OpenSSF Scorecard checks; opensource.guide; PyPI trusted publishing; Sigstore Python; SLSA levels.

**Rename first (decided 2026-12-21):** the project gets a new name before launch, because the PyPI name `ledgerline` belongs to an unrelated project that also serves MCP tools. Check the new name on PyPI, npm and GitHub, then rename the repo, package, command and docs together.

**Changes:** README built from **`docs/readme-blueprint.md`** (Pipelock-style structure: problem → verify it yourself → Lab GIF → quick start → measured results with honest-assessment notes → comparison vs Pipelock/gateways/scanners/guardrails → features by pillar → **hand-crafted SVG architecture diagrams D1–D7** with text fallbacks → OWASP/ATLAS coverage → testing/assurance → licence), with every competitor claim re-verified on launch day; MkDocs Material site (concepts, quickstart, policy guide, spec, ADR index, FAQ vs Pipelock/agentgateway); `demos/quickstart.sh` (`docker compose up` + open the Lab in < 5 min); **public hosted demo**: a read-only Lab with recorded runs (UI-33); CONTRIBUTING (DCO), CODE_OF_CONDUCT, SECURITY, GOVERNANCE, MAINTAINERS; issue/PR templates, Dependabot (pip + npm + Go); release workflow (PyPI trusted publishing, Sigstore-signed artifacts, CycloneDX SBOM for Python and npm, container image with the built UI); CodeQL (Python, TypeScript, Go) + Scorecard workflows; CHANGELOG v0.1.0; launch essay and demo video.
**What's new:** public, signed, documented v0.1.0 whose first impression is the Lab. **Test:** fresh-machine quickstart < 5 min; signatures verify; Scorecard ≥ 7. **Exit:** repo public, tag v0.1.0, essay, HN post 17:30–22:30 IST.

---

## Verification (end-to-end, from Phase 8 onward)

1. `docker compose -f deploy/docker-compose.yml up -d` (Postgres, Collector/Jaeger, `tlogd`, witness).
2. `make ci` (ruff, mypy strict, pytest incl. hypothesis + testcontainers).
3. `demos/supabase.sh` (and the same scenario in the Lab): allowed ticket read → taint → hijacked query → `needs_approval` → deny in the approval inbox → agent gets `isError`.
4. `ledgerline verify --run <id>` passes; `export` + `verify --offline` passes; superuser UPDATE → verify fails at that seq.
5. Playwright e2e (Lab, ledger explorer, approval inbox, Merkle viewer) and the incident corpus pass; Jaeger trace ID equals ledger `trace_id`.

---

## Post-v0.1 backlog (not scheduled)

Decided 2026-10-03: **keep the plan on course**; once the polished v0.1 ships, decide which Pipelock-style features to add for an "all-round" product. Triage for that discussion:

| Group | Candidate features | Fit | Rough effort |
|---|---|---|---|
| Action-layer checks | Secret detection + redaction in tool results (detection in arguments moved into Phase 5 on 2026-11-15); redaction of secrets in arguments; injection scanning of tool results as a taint signal; canary tokens; heuristic flags in pin review; default rule pack (destructive deletes, credential access, reverse shells); tool-call chain rules; budgets/loop limits; kill switch; observe-only mode + presets; server-binary integrity + command allow-list; learn-and-lock policy generation; `explain`; signed posture + score; scan API; SIEM export; Agent Card drift; discover/wrap host configs | Excellent | Moderate, spread out |
| Egress firewall | HTTP fetch/forward/WebSocket proxy, URL pipeline, SSRF/DNS-rebinding, entropy, rate limits, streaming scans | Good | ~3 weeks |
| Containment | Wrap existing sandboxes (bubblewrap, sandbox-exec, Docker) for servers and agents | Medium | ~1–2 weeks |
| Heavy / enterprise | TLS interception, host containment, fleet control plane, legal hold, media policy | Low | Months |

Source: the full Pipelock re-check in `docs/prior-art.md`.

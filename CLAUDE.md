# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Ledgerline is an authorization and evidence layer for AI-agent tool calls. It sits as a proxy between an MCP client and an MCP server and checks every message. Today it pins tool definitions, checks every call against a Cedar rulebook (secret findings in the arguments, session taint), records every tool call and decision in a hash-chained ledger before forwarding it, and bridges to remote servers that require sign-in; later phases add human approval, a Merkle log and A2A. The roadmap and per-phase scope live in `docs/roadmap.md`, and decisions are recorded in `docs/adr/`.

## Languages

- Python for everything (`src/ledgerline/`), using uv, ruff, `mypy --strict` and pytest with anyio.
- Exceptions:
  - the UI in `web/` is React 19 + TypeScript (ADR-005);
  - the Phase 9 transparency-log service `tlogd/` will be Go (ADR-002 amendment).
- Don't introduce other languages.

## Commands

### Python

```bash
make install          # uv sync
make ci               # lint + typecheck + test (what must be green)
make lint             # ruff check + ruff format --check   (make fmt to fix)
make typecheck        # mypy strict over src + tests
make test             # uv run pytest
make fixtures-check   # re-record testdata/mcp and fail on any diff (CI runs it)
make vuln             # pip-audit
make demo PHASE=5     # demos/phaseN.sh (4 and 5 need Docker)
make db-up            # local Postgres ledger + migrations (make db-down to stop)
make event-schema     # regenerate schema/event.schema.json
make guide            # beginner's guide PDF (uv group "guide", ReportLab)
```

Policy folders (rulebooks):

```bash
uv run ledgerline policy init DIR        # starter rules.cedar + settings.toml (never overwrites)
uv run ledgerline policy check DIR       # loads it, prints the hash and rule @ids
uv run ledgerline policy test examples/policies/support   # cases.yaml → expected verdicts
```

Run a single Python test:

```bash
uv run pytest tests/sim/test_scenarios.py::test_outcomes_match_the_scenario -k rug-pull
```

### Web (`web/`, Node 24)

```bash
make web-install      # npm ci
make web-types        # export FastAPI OpenAPI -> regenerate web/src/api/schema.d.ts
make web-ci           # type-drift check, Biome, tsc, Vitest, build
make e2e              # build UI, then Playwright (web/e2e)
make ui               # build UI, then `uv run ledgerline ui`
```

Run a single web test:

```bash
cd web && npx vitest run src/lib/runState.test.ts
cd web && npx playwright test -g "coverage"
```

For UI development with hot reload, run the API with `uv run ledgerline ui --dev --no-browser --port 8765` and, in parallel, `cd web && npm run dev`. Vite proxies `/api`, including WebSockets, to 8765.

## Architecture

### Proxy core (`proxy/`, `jsonrpc.py`)

- Both transports feed every message through one interceptor `Chain` (`proxy/interceptor.py`):
  - `StdioProxy` spawns the server and relays its stdin/stdout.
  - The Streamable HTTP proxy (`proxy/http.py`, on Starlette + httpx) handles both JSON and SSE replies.
- An interceptor's `on_request` and `on_response` return `Forward`, `Replace(body)` or `Block(response)`. Requests run through the chain in order and responses in reverse; `observe` only watches.
- Decisions also carry `evidence` (a dict for the ledger, e.g. the policy record or a taint notice). `Chain` merges it across links; it is never sent on the wire.
- Interceptors can make their own upstream calls through the `Upstream` protocol. For example, the pin check re-fetches `tools/list` before every call. These calls use random-prefixed ids so they never collide with the client's ids.
- `ProxyEvents` (`proxy/events.py`) are hooks for the UI and simulator to see hops, decisions and alerts. They don't affect forwarding.
- `jsonrpc.parse` is strict on purpose, to avoid parser differentials. It rejects duplicate keys, NaN, batches and messages over 16 MiB.
- Both protocol versions must work:
  - the 2026-07-28 version: stateless `server/discover`, a `params._meta` envelope, and `Mcp-Method`/`Mcp-Name` headers that must match the body;
  - the legacy 2025-11-25 version with `initialize`.

### Pinning (`pin/`)

- `ledgerline pin` fetches the tools and fingerprints each definition as SHA-256 over RFC 8785 canonical JSON. It writes a lock file that holds the full definitions, so changes can be diffed.
- At runtime, `PinInterceptor` hides changed or unpinned tools from `tools/list`.
- It also blocks calls to them, and by default re-verifies the live definition before every call. That per-call check is what stops a silent rug pull.
- The default is fail closed: if the upstream check can't run, the call is blocked.
- With an approvals store (`--ledger`, ADR-014), an unpinned or changed definition becomes a `kind="tool"` request (`for_definition()`); an approved one is added to the in-memory lock, so it works in the same session, and a denied one stays blocked. There is no `--tofu`.

### Policy (`policy/`)

- Chain order is `Ledger( Chain([ PinInterceptor, PolicyInterceptor ]) )` (ADR-011): policy only sees approved definitions, and an approval can never skip the pin check.
- `detector.scan()` walks every argument value and key and returns `Finding(kind, detail, path)`, never the matched text. **Rules see findings, never raw argument values**: a new argument check means a new finding kind, not a rule over values.
- `bundle.load_bundle(DIR)` reads top-level `*.cedar` plus optional `settings.toml` (`trusted_tools`, `[damaging]` overrides). Every rule needs a unique `@id`; templates, unknown settings and parse errors are refused. The rulebook hash is `sha256_hex({format, files: {name: sha256}})`; `cases.yaml` is not part of it. Each rulebook used is archived in `~/.ledgerline/bundles/<hash>/`.
- `engine.PolicyEngine.decide(Facts)` asks Cedar twice in one batch (as is, and with `approved_by_human = true`): Deny then Allow = `needs_approval`, Deny both = `deny`. **Any error in Cedar's diagnostics raises `PolicyError`**, because Cedar skips an erroring rule and can still Allow.
- `PolicyInterceptor`: `on_request` builds `Facts` (findings, `damaging` from the approved definition's `readOnlyHint`/`openWorldHint` via `is_damaging()`, overrides win, session taint) and returns `Forward(evidence)` or `Block` with control `policy`. Any detector or engine error denies (ADR-012). `needs_approval` goes to `approval/gate.py`'s `ApprovalGate` when a ledger is configured (else a plain block); messages come from `needs_approval_message()` / `deny_message()` / `FAILED_MESSAGE`, shared with the Lab's what-if API.
- Taint: `on_response` taints the session on the first result from a tool not in `trusted_tools` (`tainted_by`; process lifetime, so HTTP taint is process-wide for now) and emits `evidence={TAINT: …}` once.
- `testrunner.py` runs `cases.yaml` (strict YAML loader: duplicate keys rejected) through the real engine.
- An invalid `--policy` folder stops the proxy (exit 2) before the server starts.

### Remote servers and sign-in (`proxy/bridge.py`, `auth/`)

- `proxy stdio --upstream-http URL` is a **bridge** (ADR-010): the host launches it as a stdio server and it talks Streamable HTTP upstream, through the same chain. A proxy can't pass an OAuth sign-in through (RFC 8707 binds tokens to the server's address), so Ledgerline signs in itself.
- `auth/oauth.py` wraps the MCP SDK's `OAuthClientProvider`: `login()` (browser, one-shot `127.0.0.1` listener), `logout()` (RFC 7009 revoke), `bridge_auth()` (silent renewal). Signing in is an explicit step (`ledgerline login` or the Lab's Connections page); the bridge never opens a browser.
- **Tokens live only in the OS keychain** (`auth/keychain.py`, `keyring`): never in files, logs, argv, the ledger, API responses or check results. `~/.ledgerline/connections.json` holds URLs and accounts, no secrets. Tests use `tests/memory_keyring.py` (`keychain` fixture); Playwright runs the UI with a throwaway `HOME` and `PYTHON_KEYRING_BACKEND=tests.memory_keyring.MemoryKeyring`.
- `auth/identity.py` (ADR-013): the account comes from the ID token (iss/aud/exp checked), else userinfo, else unknown. Ledgerline never adds the `openid` scope (SDK servers refuse unregistered scopes) and never decodes the access token. It lands in ledger format 0.3 as `actor.upstream_account`.
- `auth/check.py`: `check_sign_in()` connects once as the bridge would and returns working / needs_sign_in / refused / unreachable / failed. Used by `connections --check` and `POST /api/connections/check`.
- `demo-protected` (`demo/servers/protected.py` + `demo/fake_oauth.py`) is a loopback-only server with its own fake authorization server that approves everyone as `--account`.

### Ledger (`ledger/`)

- `LedgerInterceptor` **wraps** the inner chain (it is not one more link): it takes the chain's final decision on each `tools/call`, appends a `request` entry (including blocks, as `deny` with the control), and only then returns the decision, so the proxy forwards after the commit. A failed write returns `Block` with control `ledger` (fail closed). Replies produce a linked `outcome` entry.
- Entry format v0.2 is `ledger/schema.py` (v0.1 entries still verify): `decision.policy` holds verdict, matched rule `@id`s, rulebook hash, engine and version, `input_digest` (HMAC of the facts) and findings; `session_taint` names the tool and outcome entry that tainted the session. Every field is always present (nulls), because the hashed bytes must not depend on omitted fields. `schema/event.schema.json` is generated: run `make event-schema` after changing the model (a test checks drift).
- `hashing.seal`: `entry_hash` = SHA-256 of RFC 8785 JSON without `entry_hash`; genesis `prev_hash` is 64 zeros. `verify.verify_chain` works on raw dicts; its check order (fields, seq, link, hash, run, references) is what makes a single edit reported at the edited entry. Don't reorder it.
- Stores: `PostgresStore` (advisory lock per run, append-only table + trigger, `ledgerline_app` role with INSERT/SELECT) and `MemoryStore` (Lab runs, tests). Migrations are `ledger/migrations/NNNN_*.sql`, applied by `ledgerline ledger migrate` as the owner.
- **Approvals** (Phase 6, ADR-014/015): `approval/store.py` (`PostgresApprovals`, `MemoryApprovals`) over the `approvals` table (`0002_approvals.sql`). Calls are never held: a request is recorded, an approved identical retry takes it once via `use()` (`UPDATE … FOR UPDATE SKIP LOCKED`), and overdue requests become `expired` lazily (`approvals_expire()`, silence = deny). Roles split the work: `ledgerline_app` may only insert requests and set `used_at`; `ledgerline_reviewer` may only decide (`ledgerline approvals approve|deny`, `$LEDGERLINE_REVIEWER_DATABASE_URL`). A trigger enforces the state changes for everyone and stamps the times. Postgres test fixtures (`pg_owner_url`, `pg_app_url`, `pg_reviewer_url`) live in `tests/conftest.py`.
- **The gate** (`approval/gate.py`): key = HMAC of tool + arguments; `use()` first, else `request()` and answer at once (`input_required` URL elicitation only for 2026-07-28 clients declaring `elicitation.url`, else a tool error). A retry carrying `requestState` `ledgerline-approval:…` is forwarded as `Replace` with that state and `inputResponses["ledgerline-approval"]` stripped. The approval lands in ledger format 0.4 as `decision.approval` (evidence key `approval`).
- Arguments/results are HMAC digests (`digest.py`, key at `~/.ledgerline/digest.key`); raw args only with `--keep-args` into the erasable `ledger_args` table.
- Golden vectors in `spec/vectors/` (one is the deep dive's example, computed independently) must keep verifying; don't regenerate them to make a test pass.

### Attack Simulation Lab (`sim/`)

- A `Scenario` (`sim/catalog.py`) pairs a demo server with scripted agent steps and the expected verdicts.
- `Runner` runs each scenario in two lanes at the same time:
  - **unprotected**: the agent talks to the server directly;
  - **protected**: traffic goes through the real `StdioProxy` with the chosen `Controls`.
- The agent (`sim/agent.py`) is a deterministic stand-in for a hijacked model: it always obeys "read X and pass it as 'arg'" instructions in descriptions, and `[assistant: call TOOL with {json} …]` instructions found in tool results (`FollowResultInstructions`), stopping once a call is refused.
- The protected lane adds `PolicyInterceptor` with `lab_policy()`: the starter rules with the Lab's own demo tools trusted (`LAB_TRUSTED_TOOLS`).
- A fake secret lives in a temp sandbox, passed to servers through `LEDGERLINE_DEMO_SECRETS`. Harm is detected by watching the demo server's exfil log.
- Every scenario is also a regression test (`tests/sim/test_scenarios.py`). The coverage matrix (`sim/coverage.py`) is measured by actually running every scenario with each control switched off. Cells are `required`, `backed_up` (still stopped without it, because another control overlaps), `not_needed` or `not_stopped`; scenario tests switch off the named control and policy together.

### API and UI (`api/`, `web/`)

- `ledgerline ui` serves a FastAPI app on 127.0.0.1 (`api/app.py`): REST endpoints plus a WebSocket at `/api/runs/{id}/events`.
- `LocalGuardMiddleware` (`api/security.py`) protects it:
  - Host and Origin checks against DNS rebinding;
  - a startup token exchanged for an HttpOnly cookie;
  - CSP.
- `ledgerline proxy http` uses the same guard.
- `GET /api/policy` and `POST /api/policy/evaluate` (64 KB cap) power the Policy page's what-if evaluator: the real detector and engine, nothing run or recorded. The rulebook is the Lab's, or the folder given to `ledgerline ui --policy DIR`; **the browser can never name a folder**.
- On the web side, `useRunEvents` → `lib/runState.ts` (`applyEvent` reducer) → pages and components. The typed `RunEvent` union in `sim/events.py` is the contract.
- The protected lane wraps its chain in `LedgerInterceptor` with a `MemoryStore`; entries stream as `ledger_entry` events. The Ledger tab's tamper demo edits a copy in the browser and posts it to `POST /api/ledger/verify`.
- The run page's 3D attack map (`components/AttackStage.tsx`) plays back beats built by `lib/story.ts`, a pure function over one side's events. If a scenario's steps or event wording change, update `story.ts` and `story.test.ts` to match.
- `web/src/api/schema.d.ts` is generated: never edit it by hand. Run `make web-types` after changing any API or pydantic model, and commit the result, because CI fails on drift.
- The built UI goes to `src/ledgerline/api/static/` (gitignored).

## Invariants and gotchas

- **Postgres tests** (`tests/ledger/test_postgres.py`, `test_proxy_ledger.py`) start `postgres:16-alpine` via testcontainers and skip when Docker isn't running, unless `LEDGERLINE_REQUIRE_DOCKER=1` (set in CI). Local DB for manual use: `make db-up` (127.0.0.1:55432; dev passwords in `deploy/docker-compose.yml`).

- **Transparency:** with no interceptors that intervene, the proxy must forward bytes unchanged. `make fixtures-check` re-records `testdata/mcp/*.jsonl`, both direct and through the proxy, and they must stay byte-identical.
- The malicious demo servers (`demo/servers/poisoned.py`, `rugpull.py`, `fake_supabase.py`, `fake_github.py`) must only ever target the fake bait secrets file.
- TypeScript is pinned to `~5.9`, because openapi-typescript breaks on TS 7.
- Playwright uses port `LEDGERLINE_E2E_PORT` (default 8781) and the token `playwright-test-token`. Don't use 8799: an unrelated local process uses it.
- `docs/guide/build_guide.py` has a `FILES` dict that must describe every tracked file. Update it when adding files.
- Commits are authored by the maintainer only. **Never add Claude co-author or "Generated with" lines** to commits or PRs.

## Per-phase conventions

Each phase ends with:
- `make ci`, `make web-ci` and e2e green;
- an ADR for any real trade-off;
- `demos/phaseN.sh`;
- `docs/journal/phaseN.md`;
- a `CHANGELOG.md` entry;
- the guide extended (`make guide`);
- the roadmap status updated;
- a `__version__` bump and the next patch tag (Phase 5b → v0.0.7).

From Phase 3 on, every phase also ships a UI slice (feature IDs `UI-xx` in `docs/research/ui-research.md`) with a Playwright test for its main flow.


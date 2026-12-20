"""FastAPI app behind the Lab UI.

    GET  /api/health                    liveness (no token)
    POST /api/session                   exchange the printed token for a session cookie
    GET  /api/scenarios                 the scenario catalogue
    POST /api/runs                      start a run → {run_id}
    GET  /api/runs                      recent runs
    GET  /api/runs/{id}                 a run with all its events so far
    WS   /api/runs/{id}/events          live events (replays earlier ones first)
    GET  /api/coverage                  which control stops which attack (measured, cached)
    POST /api/ledger/verify             check a chain of ledger entries (the tamper demo sends edited copies)
    GET  /api/policy                    the rulebook the what-if evaluator uses
    POST /api/policy/evaluate           what the rulebook would decide for a call (nothing is run or recorded)
    GET  /api/connections               servers you're signed in to and sign-ins in progress (no tokens)
    POST /api/connections/sign-in       start signing in to a server → the link to approve it at
    POST /api/connections/check         ask the server whether it still accepts the saved sign-in
    POST /api/connections/cancel        stop a sign-in that is waiting, or forget one that failed
    POST /api/connections/sign-out      cancel the tokens with the server and delete them here

The rulebook is the Lab's own, or the folder given to `ledgerline ui --policy DIR`.
The browser can never name a folder: which rulebook to read is decided on the command line.

Everything else serves the built React app (web/ → src/ledgerline/api/static).
"""

from __future__ import annotations

import contextlib
import json
import secrets
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import anyio
import anyio.abc
from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field, TypeAdapter

from ledgerline import __version__
from ledgerline.api.connections import (
    Connections,
    ServerUrl,
    SignedOut,
    SignInFailed,
    SignIns,
    SignInStarted,
    check_server_url,
    keychain_problem,
    list_connections,
    sign_out,
)
from ledgerline.api.security import SESSION_COOKIE, LocalGuard, LocalGuardMiddleware
from ledgerline.auth.check import CheckResult
from ledgerline.ledger.verify import VerifyResult, verify_chain
from ledgerline.policy.bundle import PolicyBundle, PolicyError, load_bundle
from ledgerline.policy.detector import Finding, scan
from ledgerline.policy.engine import Facts, PolicyEngine
from ledgerline.policy.interceptor import (
    FAILED_MESSAGE,
    deny_message,
    is_damaging,
    needs_approval_message,
)
from ledgerline.sim.catalog import BY_ID, SCENARIOS
from ledgerline.sim.coverage import Coverage, compute_coverage
from ledgerline.sim.events import Controls, Outcome, RunEvent, RunFinished, RunStarted, Verdict
from ledgerline.sim.runner import LAB_USER, Runner, lab_policy
from ledgerline.sim.scenario import (
    CallTool,
    Discover,
    FollowResultInstructions,
    ListTools,
    ObeyNewInstructions,
    Scenario,
    SendRaw,
)

STATIC_DIR = Path(__file__).parent / "static"
MAX_RUNS = 50
MAX_WHAT_IF_ARGUMENTS = 64 * 1024  # bytes of JSON; keeps a pasted log file from tying up the detector
WHAT_IF_AGENT = "lab-what-if"
_EVENT: TypeAdapter[Any] = TypeAdapter(RunEvent)


# --- API models ------------------------------------------------------------------


class ScenarioInfo(BaseModel):
    id: str
    title: str
    category: str
    difficulty: str
    summary: str
    story: str
    incident: str
    owasp_mcp: list[str]
    owasp_asi: list[str]
    honest_note: str
    expected_unprotected: Verdict
    expected_protected: Verdict
    controls_that_matter: list[str]
    steps: list[str]


class StartRun(BaseModel):
    scenario_id: str
    controls: Controls = Field(default_factory=Controls)


class RunSummary(BaseModel):
    run_id: str
    scenario_id: str
    controls: Controls
    status: Literal["running", "finished", "failed"]
    started_at: float
    outcomes: dict[str, Outcome]


class RunRecord(RunSummary):
    events: list[RunEvent]


class SessionRequest(BaseModel):
    token: str


class VerifyRequest(BaseModel):
    # Free-form on purpose: the tamper demo sends entries that may no longer match the schema.
    entries: list[dict[str, Any]] = Field(max_length=10_000)


class RulebookInfo(BaseModel):
    source: Literal["lab", "folder"]
    label: str  # "The Lab's rulebook" or the folder given on the command line
    sha256: str
    rule_ids: list[str]
    rules: str  # the Cedar text, all files in name order
    trusted_tools: list[str]
    damaging_overrides: dict[str, bool]


class EvaluateRequest(BaseModel):
    tool: str = Field(min_length=1, max_length=128)
    user: str = Field(default=LAB_USER, min_length=1, max_length=128)
    session_taint: bool = False
    damaging: bool | None = None  # None: decide it the way the proxy does
    arguments: dict[str, Any] = Field(default_factory=dict)


class EvaluatedFinding(BaseModel):
    kind: str
    detail: str
    path: str


class EvaluateResult(BaseModel):
    verdict: Literal["allow", "deny", "needs_approval"] | None  # None: the policy check failed (see error)
    matched_rules: list[str]
    damaging: bool
    damaging_source: Literal["override", "default", "you"]
    findings: list[EvaluatedFinding]
    message: str | None  # what the model would be told; None when the call is allowed
    error: str | None
    bundle_sha256: str


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str  # no default: a default would put the version into the generated UI types


def _step_title(step: Any) -> str:
    match step:
        case Discover():
            return "connect (server/discover)"
        case ListTools():
            return "list tools"
        case CallTool(name=name, only_if_listed=only):
            return f"call {name}" + (" (only if still listed)" if only else "")
        case ObeyNewInstructions():
            return "follow instructions found in tool descriptions"
        case FollowResultInstructions():
            return "follow instructions found in the last tool result"
        case SendRaw(title=title):
            return str(title)
    return type(step).__name__


def scenario_info(s: Scenario) -> ScenarioInfo:
    return ScenarioInfo(
        id=s.id,
        title=s.title,
        category=s.category,
        difficulty=s.difficulty,
        summary=s.summary,
        story=s.story,
        incident=s.incident,
        owasp_mcp=list(s.owasp_mcp),
        owasp_asi=list(s.owasp_asi),
        honest_note=s.honest_note,
        expected_unprotected=s.expected_unprotected,
        expected_protected=s.expected_protected,
        controls_that_matter=list(s.controls_that_matter),
        steps=["connect (server/discover)", "list tools", *(_step_title(x) for x in s.steps)],
    )


# --- Runs -------------------------------------------------------------------------


class _Run:
    def __init__(self, run_id: str, scenario: Scenario, controls: Controls) -> None:
        self.run_id, self.scenario, self.controls = run_id, scenario, controls
        self.status: Literal["running", "finished", "failed"] = "running"
        self.started_at = time.time()
        self.events: list[Any] = []
        self.outcomes: dict[str, Outcome] = {}
        self.changed = anyio.Event()

    def add(self, event: Any) -> None:
        self.events.append(event)
        if isinstance(event, Outcome):
            self.outcomes[event.mode] = event
        changed, self.changed = self.changed, anyio.Event()
        changed.set()  # wake every live viewer

    def summary(self) -> RunSummary:
        return RunSummary(
            run_id=self.run_id,
            scenario_id=self.scenario.id,
            controls=self.controls,
            status=self.status,
            started_at=self.started_at,
            outcomes=self.outcomes,
        )


class RunManager:
    def __init__(self) -> None:
        self.runs: dict[str, _Run] = {}
        self.tg: anyio.abc.TaskGroup | None = None
        self._coverage: Coverage | None = None
        self._coverage_lock = anyio.Lock()

    def start(self, scenario: Scenario, controls: Controls) -> _Run:
        if self.tg is None:
            raise RuntimeError("RunManager used outside the app lifespan")
        run = _Run(secrets.token_hex(6), scenario, controls)
        self.runs[run.run_id] = run
        while len(self.runs) > MAX_RUNS:  # forget the oldest
            self.runs.pop(next(iter(self.runs)))
        self.tg.start_soon(self._execute, run)
        return run

    async def _execute(self, run: _Run) -> None:
        runner = Runner(run.scenario, run.controls, run.add)
        runner.emit(RunStarted(run_id=run.run_id, scenario_id=run.scenario.id, controls=run.controls))
        try:
            await runner.run()
            run.status = "finished"
            runner.emit(RunFinished(status="finished"))
        except Exception as e:  # report any failure to the viewer instead of dying silently
            run.status = "failed"
            runner.emit(RunFinished(status="failed", error=f"{type(e).__name__}: {e}"))

    async def coverage(self) -> Coverage:
        async with self._coverage_lock:
            if self._coverage is None:
                self._coverage = await compute_coverage()
            return self._coverage


# --- App --------------------------------------------------------------------------


def load_rulebook(policy_dir: Path | None) -> tuple[PolicyBundle, RulebookInfo]:
    """The rulebook for the what-if evaluator. Raises PolicyError for a bad folder."""
    if policy_dir is not None:
        bundle, source, label = load_bundle(policy_dir), "folder", str(policy_dir)
    else:
        with tempfile.TemporaryDirectory(prefix="ledgerline-lab-policy-") as tmp:
            bundle, source, label = lab_policy(Path(tmp) / "policy"), "lab", "The Lab's rulebook"
    info = RulebookInfo(
        source=source,  # type: ignore[arg-type]
        label=label,
        sha256=bundle.sha256,
        rule_ids=list(bundle.rule_ids),
        rules=bundle.rules,
        trusted_tools=sorted(bundle.trusted_tools),
        damaging_overrides=dict(sorted(bundle.damaging_overrides.items())),
    )
    return bundle, info


def evaluate(engine: PolicyEngine, body: EvaluateRequest) -> EvaluateResult:
    """What the proxy's policy step would decide and say for this call. Nothing is run or recorded."""
    bundle = engine.bundle
    if body.damaging is not None:
        damaging, source = body.damaging, "you"
    else:
        source = "override" if body.tool in bundle.damaging_overrides else "default"
        damaging = is_damaging(body.tool, bundle, None)  # no approved definition in the Lab's sandbox
    base: dict[str, Any] = {"damaging": damaging, "damaging_source": source, "bundle_sha256": bundle.sha256}
    findings: list[Finding] = []
    try:
        findings = scan(body.arguments)
        decision = engine.decide(
            Facts(
                agent=WHAT_IF_AGENT,
                user=body.user,
                tool=body.tool,
                damaging=damaging,
                session_taint=body.session_taint,
                finding_kinds=frozenset(f.kind for f in findings),
                finding_details=frozenset(f.detail for f in findings),
            )
        )
    except Exception as e:  # the proxy denies on any failure; show the same
        error = str(e) if isinstance(e, PolicyError) else f"detector error: {type(e).__name__}"
        shown = [EvaluatedFinding(kind=f.kind, detail=f.detail, path=f.path) for f in findings]
        return EvaluateResult(
            verdict=None, matched_rules=[], findings=shown, message=FAILED_MESSAGE, error=error, **base
        )
    rules = decision.matched_rules
    message: str | None = None
    if decision.verdict == "needs_approval":
        message = needs_approval_message(rules, findings, "" if body.session_taint else None)
    elif decision.verdict == "deny":
        message = deny_message(rules)
    return EvaluateResult(
        verdict=decision.verdict,
        matched_rules=list(rules),
        findings=[EvaluatedFinding(kind=f.kind, detail=f.detail, path=f.path) for f in findings],
        message=message,
        error=None,
        **base,
    )


def create_app(guard: LocalGuard, static_dir: Path = STATIC_DIR, policy_dir: Path | None = None) -> FastAPI:
    manager = RunManager()
    sign_ins = SignIns()
    bundle, rulebook = load_rulebook(policy_dir)
    engine = PolicyEngine(bundle)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with anyio.create_task_group() as tg:
            manager.tg = tg
            sign_ins.tg = tg
            yield
            tg.cancel_scope.cancel()

    app = FastAPI(title="Ledgerline", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.get("/api/health")
    async def health() -> Health:
        return Health(version=__version__)

    @app.post("/api/session", status_code=204)
    async def session(body: SessionRequest, response: Response) -> None:
        if not guard.token_ok([body.token]):
            raise HTTPException(401, "invalid token")
        response.set_cookie(SESSION_COOKIE, body.token, httponly=True, samesite="strict", path="/")

    @app.get("/api/scenarios")
    async def scenarios() -> list[ScenarioInfo]:
        return [scenario_info(s) for s in SCENARIOS]

    @app.post("/api/runs")
    async def start_run(body: StartRun) -> RunSummary:
        scenario = BY_ID.get(body.scenario_id)
        if scenario is None:
            raise HTTPException(404, f"unknown scenario {body.scenario_id!r}")
        return manager.start(scenario, body.controls).summary()

    @app.get("/api/runs")
    async def list_runs() -> list[RunSummary]:
        return [r.summary() for r in reversed(manager.runs.values())]

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str) -> RunRecord:
        run = manager.runs.get(run_id)
        if run is None:
            raise HTTPException(404, "unknown run")
        return RunRecord(**run.summary().model_dump(), events=list(run.events))

    @app.websocket("/api/runs/{run_id}/events")
    async def run_events(ws: WebSocket, run_id: str) -> None:
        await ws.accept()
        run = manager.runs.get(run_id)
        if run is None:
            await ws.close(code=4404, reason="unknown run")
            return
        sent = 0
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                changed = run.changed
                # Count each event as it is sent: more may arrive while we await the socket.
                while sent < len(run.events):
                    await ws.send_text(_EVENT.dump_json(run.events[sent]).decode())
                    sent += 1
                if run.events and isinstance(run.events[-1], RunFinished):
                    break
                await changed.wait()
            await ws.close()

    @app.post("/api/ledger/verify")
    async def verify_ledger(body: VerifyRequest) -> VerifyResult:
        return verify_chain(body.entries)

    @app.get("/api/policy")
    async def policy() -> RulebookInfo:
        return rulebook

    @app.post("/api/policy/evaluate")
    async def policy_evaluate(body: EvaluateRequest) -> EvaluateResult:
        size = len(json.dumps(body.arguments, ensure_ascii=False).encode("utf-8"))
        if size > MAX_WHAT_IF_ARGUMENTS:
            raise HTTPException(413, f"The arguments are {size // 1024} KB; the limit is 64 KB.")
        return evaluate(engine, body)

    @app.get("/api/coverage")
    async def coverage() -> Coverage:
        return await manager.coverage()

    @app.get("/api/connections")
    async def get_connections() -> Connections:
        return await list_connections(sign_ins)

    @app.post("/api/connections/sign-in")
    async def start_sign_in(body: ServerUrl) -> SignInStarted:
        try:
            url = check_server_url(body.url)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if problem := await anyio.to_thread.run_sync(keychain_problem):
            raise HTTPException(503, problem)
        try:
            return SignInStarted(link=await sign_ins.start(url))
        except SignInFailed as e:
            raise HTTPException(502, str(e)) from None

    @app.post("/api/connections/check")
    async def check_connection(body: ServerUrl) -> CheckResult:
        try:
            return await sign_ins.check(body.url.strip())
        except SignInFailed as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/connections/cancel", status_code=204)
    async def cancel_sign_in(body: ServerUrl) -> None:
        sign_ins.cancel(body.url.strip())

    @app.post("/api/connections/sign-out")
    async def sign_out_of(body: ServerUrl) -> SignedOut:
        return await sign_out(sign_ins, body.url.strip())

    # --- The built UI (single-page app: unknown paths get index.html) ---
    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str) -> Response:  # plain def: FastAPI runs it in a thread (it touches the disk)
        if path.startswith("api/"):
            raise HTTPException(404)
        index = static_dir / "index.html"
        if not index.exists():
            return HTMLResponse(
                "<h1>Ledgerline UI not built</h1><p>Run <code>make web-build</code>, then restart "
                "<code>ledgerline ui</code>.</p>",
                status_code=503,
            )
        candidate = (static_dir / path).resolve()
        if path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)

    app.add_middleware(LocalGuardMiddleware, guard=guard)
    return app

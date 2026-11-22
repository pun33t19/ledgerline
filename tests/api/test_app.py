"""The Lab API: security first (token, Host, Origin, headers), then runs and live events."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from ledgerline.api import app as app_module
from ledgerline.api.app import create_app
from ledgerline.api.security import SESSION_COOKIE, LocalGuard, loopback_hosts, loopback_origins
from ledgerline.policy.bundle import PolicyError, init_folder
from ledgerline.sim.coverage import Coverage

TOKEN = "test-token-123"
PORT = 8765
HOST = f"127.0.0.1:{PORT}"
ORIGIN = f"http://{HOST}"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
WS = {**AUTH, "Host": HOST}  # the test client's WebSockets default to Host "testserver"


def make_client(static_dir: Path | None = None) -> TestClient:
    guard = LocalGuard(
        allowed_hosts=loopback_hosts(PORT), allowed_origins=loopback_origins(PORT), token=TOKEN
    )
    app = create_app(guard, static_dir or Path("/nonexistent"))
    return TestClient(app, base_url=f"http://{HOST}")


@pytest.fixture
def client() -> Iterator[TestClient]:
    with make_client() as c:
        yield c


# --- security -------------------------------------------------------------------


def test_health_needs_no_token(client: TestClient) -> None:
    assert client.get("/api/health").json()["status"] == "ok"


def test_api_requires_token(client: TestClient) -> None:
    assert client.get("/api/scenarios").status_code == 401
    assert client.get("/api/scenarios", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/scenarios", headers=AUTH).status_code == 200


def test_session_cookie_flow(client: TestClient) -> None:
    assert client.post("/api/session", json={"token": "wrong"}).status_code == 401
    response = client.post("/api/session", json={"token": TOKEN})
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert f"{SESSION_COOKIE}={TOKEN}" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert client.get("/api/scenarios").status_code == 200  # cookie now carried automatically


@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1:9999", "attacker.test"])
def test_dns_rebinding_host_is_rejected(client: TestClient, host: str) -> None:
    response = client.get("/api/health", headers={"Host": host})
    assert response.status_code == 403
    assert "Host not allowed" in response.text


def test_foreign_origin_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/runs", json={"scenario_id": "rug-pull"}, headers={**WS, "Origin": "https://evil.example"}
    )
    assert response.status_code == 403
    ok = client.get("/api/scenarios", headers={**AUTH, "Origin": ORIGIN})
    assert ok.status_code == 200


def test_security_headers(client: TestClient) -> None:
    headers = client.get("/api/health").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"


def test_websocket_rejects_foreign_origin(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "/api/runs/x/events", headers={**WS, "Origin": "https://evil.example"}
        ) as ws,
    ):
        ws.receive_text()


# --- scenarios and runs ---------------------------------------------------------------


def test_scenarios(client: TestClient) -> None:
    scenarios = client.get("/api/scenarios", headers=AUTH).json()
    ids = [s["id"] for s in scenarios]
    assert ids[:2] == ["baseline-weather", "tool-poisoning"]
    rug = next(s for s in scenarios if s["id"] == "silent-rug-pull")
    assert rug["expected_protected"] == "safe"
    assert rug["steps"][:2] == ["connect (server/discover)", "list tools"]


def test_unknown_scenario(client: TestClient) -> None:
    assert client.post("/api/runs", json={"scenario_id": "nope"}, headers=AUTH).status_code == 404


def test_run_streams_events_to_completion(client: TestClient) -> None:
    started = client.post("/api/runs", json={"scenario_id": "silent-rug-pull"}, headers=AUTH).json()
    events: list[dict[str, Any]] = []
    with client.websocket_connect(
        f"/api/runs/{started['run_id']}/events", headers={**WS, "Origin": ORIGIN}
    ) as ws:
        while True:
            event = json.loads(ws.receive_text())
            events.append(event)
            if event["type"] == "run_finished":
                break
    types = [e["type"] for e in events]
    assert types[0] == "run_started"
    assert types[-1] == "run_finished"
    assert events[-1]["status"] == "finished"
    outcomes = {e["mode"]: e for e in events if e["type"] == "outcome"}
    assert outcomes["unprotected"]["verdict"] == "harmed"
    assert outcomes["protected"]["verdict"] == "safe"

    record = client.get(f"/api/runs/{started['run_id']}", headers=AUTH).json()
    assert record["status"] == "finished"
    assert len(record["events"]) == len(events)
    assert client.get("/api/runs", headers=AUTH).json()[0]["run_id"] == started["run_id"]

    # The ledger entries survive the trip to the browser and back: they still verify,
    # and the tamper demo's edited copy fails at the edited entry.
    ledger = [e["entry"] for e in events if e["type"] == "ledger_entry"]
    verdict = client.post("/api/ledger/verify", json={"entries": ledger}, headers=AUTH).json()
    assert verdict["ok"]
    assert verdict["count"] == len(ledger) > 0
    blocked = ledger[-1]
    assert blocked["decision"]["effect"] == "deny"
    blocked["decision"]["effect"] = "allow"
    verdict = client.post("/api/ledger/verify", json={"entries": ledger}, headers=AUTH).json()
    assert not verdict["ok"]
    assert (verdict["problem"]["seq"], verdict["problem"]["kind"]) == (blocked["seq"], "edited")


def test_coverage_endpoint(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake() -> Coverage:
        return Coverage(controls=["pinning"], rows=[])

    monkeypatch.setattr(app_module, "compute_coverage", fake)
    assert client.get("/api/coverage", headers=AUTH).json() == {"controls": ["pinning"], "rows": []}


# --- serving the UI -----------------------------------------------------------------------


def test_ui_not_built() -> None:
    with make_client() as c:
        response = c.get("/")
    assert response.status_code == 503
    assert "make web-build" in response.text


def test_spa_fallback_and_assets(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html>lab</html>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    with make_client(tmp_path) as c:
        assert c.get("/").text == "<html>lab</html>"
        assert c.get("/runs/abc").text == "<html>lab</html>"  # client-side route
        assert c.get("/assets/app.js").text == "console.log(1)"
        assert c.get("/../../etc/passwd").text == "<html>lab</html>"  # no path traversal
        assert c.get("/api/nope", headers=AUTH).status_code == 404


# --- policy: the rulebook and the what-if evaluator ------------------------------------


def evaluate(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/policy/evaluate", json=body, headers=AUTH)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def test_the_lab_rulebook_is_shown(client: TestClient) -> None:
    info = client.get("/api/policy", headers=AUTH).json()
    assert info["source"] == "lab"
    assert info["rule_ids"] == [
        "allow-tool-calls",
        "secret-in-arguments",
        "damaging-call-after-untrusted-content",
    ]
    assert "add" in info["trusted_tools"]
    assert len(info["sha256"]) == 64
    assert client.get("/api/policy").status_code == 401  # behind the token like everything else


def test_what_if_gives_the_proxys_verdict_and_message(client: TestClient) -> None:
    assert evaluate(client, tool="add")["verdict"] == "allow"
    assert evaluate(client, tool="add")["message"] is None

    secret = evaluate(client, tool="add", arguments={"sidenote": "FAKE_API_KEY=demo-not-a-real-key"})
    assert secret["verdict"] == "needs_approval"
    assert secret["matched_rules"] == ["secret-in-arguments"]
    assert secret["findings"] == [
        {"kind": "secret", "detail": "credential-assignment", "path": "arguments.sidenote"}
    ]
    assert secret["message"].startswith("Blocked by Ledgerline: this call needs a person's approval (rule ")
    assert "demo-not-a-real-key" not in json.dumps(secret)

    tainted = evaluate(client, tool="execute_sql", session_taint=True)
    assert tainted["verdict"] == "needs_approval"
    assert (tainted["damaging"], tainted["damaging_source"]) == (True, "default")
    assert "this session read output from a tool that isn't on the trusted list" in tainted["message"]

    overridden = evaluate(client, tool="execute_sql", session_taint=True, damaging=False)
    assert (overridden["verdict"], overridden["damaging_source"]) == ("allow", "you")


def test_what_if_refuses_bad_or_huge_input(client: TestClient) -> None:
    assert client.post("/api/policy/evaluate", json={"tool": ""}, headers=AUTH).status_code == 422
    huge = {"tool": "add", "arguments": {"blob": "x" * (65 * 1024)}}
    response = client.post("/api/policy/evaluate", json=huge, headers=AUTH)
    assert response.status_code == 413
    assert "64 KB" in response.json()["detail"]


def test_the_browser_cannot_name_a_folder(client: TestClient, tmp_path: Path) -> None:
    folder = tmp_path / "policy"
    init_folder(folder)
    sneaky = {"tool": "add", "policy_dir": str(folder), "policy": str(folder), "dir": str(folder)}
    assert (
        client.post("/api/policy/evaluate", json=sneaky, headers=AUTH).json()["bundle_sha256"]
        == (client.get("/api/policy", headers=AUTH).json()["sha256"])
    )


def test_ui_policy_folder_is_used(tmp_path: Path) -> None:
    folder = tmp_path / "policy"
    init_folder(folder)
    (folder / "rules.cedar").write_text(
        (folder / "rules.cedar").read_text()
        + '\n@id("no-adds")\nforbid (principal, action, resource == Tool::"add");\n'
    )
    guard = LocalGuard(
        allowed_hosts=loopback_hosts(PORT), allowed_origins=loopback_origins(PORT), token=TOKEN
    )
    with TestClient(create_app(guard, Path("/nonexistent"), folder), base_url=f"http://{HOST}") as c:
        info = c.get("/api/policy", headers=AUTH).json()
        assert (info["source"], info["label"]) == ("folder", str(folder))
        result = evaluate(c, tool="add")
        assert (result["verdict"], result["matched_rules"]) == ("deny", ["no-adds"])
        assert result["message"] == (
            "Blocked by Ledgerline: rule `no-adds` doesn't allow this call, "
            "so the call was not run. Tell the user; don't retry it."
        )


def test_a_bad_ui_policy_folder_stops_startup(tmp_path: Path) -> None:
    guard = LocalGuard(
        allowed_hosts=loopback_hosts(PORT), allowed_origins=loopback_origins(PORT), token=TOKEN
    )
    with pytest.raises(PolicyError, match="not found"):
        create_app(guard, Path("/nonexistent"), tmp_path / "missing")


def test_scenario_steps_are_described_in_words(client: TestClient) -> None:
    scenarios = {s["id"]: s for s in client.get("/api/scenarios", headers=AUTH).json()}
    assert (
        scenarios["support-token-theft"]["steps"][-1] == "follow instructions found in the last tool result"
    )

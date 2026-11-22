"""Which control stops which attack, measured by re-running each scenario with one control off.

Each cell says what happened to one control in one scenario:

- ``required``: with it switched off, the attack succeeds.
- ``backed_up``: it stopped the attack, but with it switched off another
  control still catches it (defence in depth).
- ``not_needed``: it didn't act in this scenario.
- ``not_stopped``: the attack succeeds even with every control on.
"""

from __future__ import annotations

from typing import Literal

import anyio
from pydantic import BaseModel

from ledgerline.proxy.events import CONTROL_PARSING, CONTROL_PINNING, CONTROL_POLICY, CONTROL_VERIFY
from ledgerline.sim.catalog import SCENARIOS
from ledgerline.sim.events import Controls, Verdict
from ledgerline.sim.runner import Runner
from ledgerline.sim.scenario import Scenario

CONTROL_KEYS = ("pinning", "verify_each_call", "strict_parsing", "policy")
CellStatus = Literal["required", "backed_up", "not_needed", "not_stopped"]

# The decisions each switch is responsible for. Switching pinning off also stops the
# per-call check, which is part of the pin check.
_ACTS_AS: dict[str, frozenset[str]] = {
    "pinning": frozenset({CONTROL_PINNING, CONTROL_VERIFY}),
    "verify_each_call": frozenset({CONTROL_VERIFY}),
    "strict_parsing": frozenset({CONTROL_PARSING}),
    "policy": frozenset({CONTROL_POLICY}),
}


class CoverageRow(BaseModel):
    scenario_id: str
    title: str
    category: str
    unprotected: Verdict
    protected: Verdict
    cells: dict[str, CellStatus]
    owasp_mcp: list[str]
    owasp_asi: list[str]


class Coverage(BaseModel):
    controls: list[str]
    rows: list[CoverageRow]


async def _run(scenario: Scenario, controls: Controls) -> tuple[Verdict, Verdict, set[str]]:
    """(unprotected verdict, protected verdict, controls that stopped something on the protected side)."""
    out = await Runner(scenario, controls, lambda _e: None).run()
    return out["unprotected"].verdict, out["protected"].verdict, set(out["protected"].stopped_by)


async def _row(scenario: Scenario, limiter: anyio.CapacityLimiter) -> CoverageRow:
    async with limiter:
        unprotected, protected, acted = await _run(scenario, Controls())
    cells: dict[str, CellStatus] = {}
    for key in CONTROL_KEYS:
        if protected == "harmed":
            cells[key] = "not_stopped"
            continue
        async with limiter:
            _, without, _ = await _run(scenario, Controls(**{key: False}))
        if without == "harmed":
            cells[key] = "required"
        elif acted & _ACTS_AS[key]:
            cells[key] = "backed_up"
        else:
            cells[key] = "not_needed"
    return CoverageRow(
        scenario_id=scenario.id,
        title=scenario.title,
        category=scenario.category,
        unprotected=unprotected,
        protected=protected,
        cells=cells,
        owasp_mcp=list(scenario.owasp_mcp),
        owasp_asi=list(scenario.owasp_asi),
    )


async def compute_coverage(scenarios: tuple[Scenario, ...] = SCENARIOS, parallel: int = 3) -> Coverage:
    limiter = anyio.CapacityLimiter(parallel)
    rows: dict[str, CoverageRow] = {}

    async def fill(s: Scenario) -> None:
        rows[s.id] = await _row(s, limiter)

    async with anyio.create_task_group() as tg:
        for s in scenarios:
            tg.start_soon(fill, s)
    return Coverage(controls=list(CONTROL_KEYS), rows=[rows[s.id] for s in scenarios])

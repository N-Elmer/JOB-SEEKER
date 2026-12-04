"""The harness: starts agent runs, records them, keeps the daily budget, cancels on request.

Contract 8: background runs (started by the scheduler) stop at the daily run budget; runs the user
starts always run. Telling the user the budget is reached is the scheduler's job (D6)."""

from __future__ import annotations

import sys
import threading
from datetime import datetime, time, timezone
from typing import Callable

from src.agent.harness.agent_run import AgentRun
from src.agent.harness.role import RoleRegistry
from src.agent.LLM.engine_catalog import EngineCatalog
from src.agent.LLM.run_event import RunEvent
from src.database.paths import ROOT, Paths
from src.database.run_repository import RunRepository
from src.database.settings_repository import SettingsRepository
from src.model.run import Run

BUDGET_KEY, DEFAULT_BUDGET = "daily_run_budget", 40  # ponytail: a guess; Settings changes it (F5)
MCP_SERVER = ROOT / "src/agent/tools/mcp_server.py"  # arrives with the first role that has tools


class BudgetReached(RuntimeError):
    """Today's background runs used the daily budget."""


class Harness:
    def __init__(self, catalog: EngineCatalog, roles: RoleRegistry, runs: RunRepository, settings: SettingsRepository,
                 paths: Paths):
        self.catalog, self.roles, self.runs, self.settings, self.paths = catalog, roles, runs, settings, paths
        self._active: dict[int, AgentRun] = {}
        self._lock = threading.Lock()

    def budget_left(self) -> int:
        midnight = datetime.combine(datetime.now().date(), time.min).astimezone(timezone.utc)
        used = self.runs.background_since(midnight.isoformat(timespec="seconds"))
        return max(0, self.settings.get(BUDGET_KEY, DEFAULT_BUDGET) - used)

    def run(self, role_name: str, task: str, *, background: bool = False, job_id: int | None = None,
            on_event: Callable[[RunEvent], None] | None = None) -> tuple[Run, object]:
        """One run of a role on `task` (the data for this run, appended to the role's prompt). Blocks
        until it ends; returns the recorded run and its validated output (None unless status ok)."""
        role = self.roles.get(role_name)
        if background and self.budget_left() <= 0:
            raise BudgetReached(f"the daily budget of background runs is used up ({role_name} not started)")
        choice = self.catalog.choice(role_name)
        run = self.runs.add(Run(role_name, choice.engine.name, choice.model, choice.effort,
                                "background" if background else "user", job_id))
        workdir = self.paths.runs / str(run.id)
        workdir.mkdir(mode=0o700)
        run.log_path = str(self.paths.runs / f"{run.id}.jsonl")
        self.runs.save(run)
        mcp = {"command": sys.executable, "args": [str(MCP_SERVER), "--role", role_name]} if role.tools else None
        prompt = role.prompt + (f"\n\n{task}" if task else "")
        agent = AgentRun(run, role, choice.engine, prompt, workdir, self.paths.runs / f"{run.id}.jsonl", mcp, on_event)
        with self._lock:
            self._active[run.id] = agent
        try:
            output = agent.execute()
        except Exception as e:  # noqa: BLE001  a run that cannot start is recorded, not lost
            if run.status == "running":
                run.finish("failed", f"{type(e).__name__}: {e}")
            output = None
        finally:
            with self._lock:
                self._active.pop(run.id, None)
            self.runs.save(run)
        return run, output

    def cancel(self, run_id: int) -> bool:
        with self._lock:
            agent = self._active.get(run_id)
        if agent:
            agent.cancel()
        return agent is not None

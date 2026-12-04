"""The harness: starts agent runs, records them, keeps the daily budget, cancels on request.

Contract 8: background runs (started by the scheduler) stop at the daily run budget; runs the user
starts always run. Telling the user the budget is reached is the scheduler's job (D6)."""

from __future__ import annotations

import itertools
import json
import sys
import threading
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Callable

from src.agent.harness.agent_run import AgentRun
from src.agent.harness.role import RoleRegistry
from src.agent.LLM.engine_catalog import Choice, EngineCatalog, NoEngine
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
                 paths: Paths, listener: Callable[[dict], None] | None = None):
        """`listener` hears every run's start, events and end as plain dicts (the console's live feed)."""
        self.catalog, self.roles, self.runs, self.settings, self.paths = catalog, roles, runs, settings, paths
        self.listener = listener or (lambda item: None)
        self._active: dict[int, AgentRun] = {}
        self._lock = threading.Lock()

    def budget_left(self) -> int:
        midnight = datetime.combine(datetime.now().date(), time.min).astimezone(timezone.utc)
        used = self.runs.background_since(midnight.isoformat(timespec="seconds"))
        return max(0, self.settings.get(BUDGET_KEY, DEFAULT_BUDGET) - used)

    def run(self, role_name: str, task: str, *, background: bool = False, job_id: int | None = None,
            engine: str | None = None, on_event: Callable[[RunEvent], None] | None = None) -> tuple[Run, object]:
        """One run of a role on `task` (the data for this run, appended to the role's prompt). Blocks
        until it ends; returns the recorded run and its validated output (None unless status ok).
        `engine` runs that CLI with its own defaults instead of the saved choice (the check role)."""
        return self._execute(self._prepare(role_name, task, background, job_id, engine, on_event))

    def start(self, role_name: str, task: str, **kw) -> int:
        """The same, in a thread: returns the run's id at once."""
        agent = self._prepare(role_name, task, kw.get("background", False), kw.get("job_id"), kw.get("engine"),
                              kw.get("on_event"))
        threading.Thread(target=self._execute, args=(agent,), daemon=True, name=f"run-{agent.run.id}").start()
        return agent.run.id

    def _prepare(self, role_name, task, background, job_id, engine, on_event) -> AgentRun:
        role = self.roles.get(role_name)
        if background and self.budget_left() <= 0:
            raise BudgetReached(f"the daily budget of background runs is used up ({role_name} not started)")
        if engine:
            e = self.catalog.engines[engine]
            if not e.installed():
                raise NoEngine(f"{e.label} is not installed")
            choice = Choice(e, None, None)
        else:
            choice = self.catalog.choice(role_name)
        run = self.runs.add(Run(role_name, choice.engine.name, choice.model, choice.effort,
                                "background" if background else "user", job_id))
        workdir = self.paths.runs / str(run.id)
        workdir.mkdir(mode=0o700)
        run.log_path = str(self.paths.runs / f"{run.id}.jsonl")
        self.runs.save(run)
        mcp = {"command": sys.executable, "args": [str(MCP_SERVER), "--role", role_name]} if role.tools else None
        prompt = role.prompt + (f"\n\n{task}" if task else "")

        seq = itertools.count(1)  # the same numbering as replay(), so a page can join replay and live

        def feed(event: RunEvent) -> None:
            self.listener(event_dict(run.id, event, next(seq)))
            if on_event:
                on_event(event)

        agent = AgentRun(run, role, choice.engine, prompt, workdir, Path(run.log_path), mcp, feed)
        with self._lock:
            self._active[run.id] = agent
        self.listener({"run": run.id, "kind": "start", "role": role_name, "engine": run.engine, "model": run.model,
                       "fallback": choice.fallback})
        return agent

    def _execute(self, agent: AgentRun) -> tuple[Run, object]:
        run = agent.run
        try:
            output = agent.execute()
        except Exception as e:  # noqa: BLE001  a run that cannot start is recorded, not lost
            if run.status == "running":
                run.finish("failed", f"{type(e).__name__}: {e}")
            output = None
        finally:
            self.runs.save(run)  # before it leaves the active set, so no one sees a stopped run still running
            with self._lock:
                self._active.pop(run.id, None)
            self.listener({"run": run.id, "kind": "end", "status": run.status, "error": run.error})
        return run, output

    def active(self) -> list[int]:
        with self._lock:
            return list(self._active)

    def cancel(self, run_id: int) -> bool:
        with self._lock:
            agent = self._active.get(run_id)
        if agent:
            agent.cancel()
        return agent is not None

    def replay(self, run_id: int) -> list[dict]:
        """A past or running run's events, rebuilt from its log the same way they were streamed."""
        run = self.runs.get(run_id)
        if run is None:
            raise KeyError(run_id)
        engine = self.catalog.engines[run.engine]
        out = [{"run": run.id, "kind": "start", "role": run.role, "engine": run.engine, "model": run.model,
                "fallback": None}]  # ponytail: whether it was a fallback is not stored; the live feed says so
        log = Path(run.log_path)
        for line in (log.read_text(encoding="utf-8").splitlines() if log.exists() else []):
            entry = json.loads(line)
            for e in engine.parse(entry["raw"]) if "raw" in entry else ():
                out.append(event_dict(run.id, e, len(out)))  # out[0] is the start, so the first event is 1
        if run.status != "running":
            out.append({"run": run.id, "kind": "end", "status": run.status, "error": run.error})
        return out


def event_dict(run_id: int, event: RunEvent, seq: int) -> dict:
    return {"run": run_id, "seq": seq, "kind": event.kind, "text": event.text, "tool": event.tool, "raw": event.data}

"""One headless CLI session for one role: started in its own folder and process group with a clean
environment and stdin closed, every line logged to data/runs/<id>.jsonl and passed on as RunEvents,
watched, and stopped at once on anything outside the role (contract 1), at its timeout, or on
cancel. The output is validated against the role's schema before anyone uses it."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

import jsonschema

from src.agent.harness.role import Role
from src.agent.LLM.engine import Engine, clean_env
from src.agent.LLM.run_event import RunEvent
from src.model.run import Run


class AgentRun:
    def __init__(self, run: Run, role: Role, engine: Engine, prompt: str, workdir: Path, log_path: Path,
                 mcp: dict | None = None, on_event: Callable[[RunEvent], None] | None = None):
        self.run, self.role, self.engine = run, role, engine
        self.prompt, self.workdir, self.log_path, self.mcp = prompt, workdir, log_path, mcp
        self.on_event = on_event or (lambda e: None)
        self.events: list[RunEvent] = []
        self._ended: tuple[str, str] | None = None  # (status, reason) once stopped from outside the loop
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None

    def execute(self):
        """Run to the end; returns the validated output, or None. `self.run` holds the outcome."""
        argv = self.engine.argv(self.prompt, self.role.tools, self.role.schema, self.workdir,
                                self.run.model, self.run.effort, self.mcp)
        t0 = time.monotonic()
        with open(self.log_path, "a", encoding="utf-8") as log:
            self._proc = subprocess.Popen(argv, cwd=self.workdir, env=clean_env(), stdin=subprocess.DEVNULL,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                          start_new_session=True)
            stderr: list[str] = []
            err_reader = threading.Thread(target=lambda: stderr.extend(self._proc.stderr), daemon=True)
            err_reader.start()
            timer = threading.Timer(self.role.timeout, self._end, ("timeout", f"no result after {self.role.timeout:.0f} s"))
            timer.start()
            try:
                for line in self._proc.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        obj = {"type": "not-json", "text": line[:500]}
                    log.write(json.dumps({"t": round(time.monotonic() - t0, 3), "raw": obj}) + "\n")
                    log.flush()
                    for event in self.engine.parse(obj):
                        self.events.append(event)
                        self.on_event(event)
                        reason = self._watch(event)
                        if reason:
                            self._end("stopped", reason)
                self._proc.wait()
            finally:
                timer.cancel()
                err_reader.join(timeout=5)
                self._proc.stdout.close()
                self._proc.stderr.close()
            log.write(json.dumps({"t": round(time.monotonic() - t0, 3), "harness": self._ended or "exited",
                                  "exit": self._proc.returncode, "stderr": "".join(stderr)[-2000:]}) + "\n")
        return self._finish("".join(stderr))

    def _watch(self, event: RunEvent) -> str | None:
        if event.kind in ("forbidden", "unknown"):
            return f"{event.kind}: {event.text}"
        if event.kind == "init":
            return self.engine.check_init(event, self.role.tools)
        if event.kind == "tool_call" and event.tool not in self.role.tools and event.tool != "StructuredOutput":
            return f"tool outside the role: {event.tool}"
        return None

    def _end(self, status: str, reason: str) -> None:
        """Stop the process group now (watchdog, timeout or cancel); the first reason wins."""
        with self._lock:
            if self._ended:
                return
            self._ended = (status, reason)
        if self._proc and self._proc.poll() is None:
            try:
                os.killpg(self._proc.pid, signal.SIGTERM)
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(self._proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def cancel(self) -> None:
        self._end("cancelled", "cancelled by the user")

    def _finish(self, stderr: str):
        if self._ended:
            self.run.finish(*self._ended)
            return None
        output = self.engine.output(self.events, self.workdir)
        if output is None:
            errors = [e.text for e in self.events if e.kind == "error"]
            self.run.finish("failed", (errors[-1] if errors else stderr.strip()[-300:]) or f"exit {self._proc.returncode}")
            return None
        try:
            jsonschema.validate(output, self.role.schema)
        except jsonschema.ValidationError as e:
            self.run.finish("failed", f"output does not match the {self.role.name} schema: {e.message}")
            return None
        self.run.finish("ok")
        return output

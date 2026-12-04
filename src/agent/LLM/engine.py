"""The AI engines: the Claude Code and Codex CLIs the user has installed and signed in to (contract 1:
no API keys). Each is found on PATH, or where JOBSEEKER_CLAUDE / JOBSEEKER_CODEX points, and reports
its version, its models and each model's effort levels without running a model. How a run is
started and its events read arrive with the harness (F3).

Every child process gets the environment without CLAUDE* variables (S1: a parent Claude Code
session sets many, and they must not reach a child)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    name: str
    efforts: tuple[str, ...]
    default_effort: str | None = None  # None: the CLI decides


def clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}


class Engine(ABC):
    name: str
    label: str
    command: str
    env_var: str

    def __init__(self, binary: str | None = None, timeout: float = 60):
        self.binary = binary or os.environ.get(self.env_var) or shutil.which(self.command)
        self.timeout = timeout
        self._models: list[Model] | None = None

    def installed(self) -> bool:
        return bool(self.binary) and os.access(self.binary, os.X_OK)

    def _run(self, *args: str) -> str:
        done = subprocess.run([self.binary, *args], capture_output=True, text=True, timeout=self.timeout,
                              env=clean_env(), stdin=subprocess.DEVNULL)
        if done.returncode:
            raise RuntimeError(f"{self.command} {' '.join(args)} exited {done.returncode}")
        return done.stdout

    def version(self) -> str | None:
        if not self.installed():
            return None
        m = re.search(r"\d+\.\d+\.\d+", self._run("--version"))
        return m.group(0) if m else None

    def models(self) -> list[Model]:
        """ponytail: read once per start; a CLI update shows new models after a restart."""
        if self._models is None:
            self._models = self._read_models() if self.installed() else []
        return self._models

    def model(self, name: str) -> Model | None:
        return next((m for m in self.models() if m.name == name), None)

    def efforts_for(self, model: str | None) -> tuple[str, ...]:
        """A listed model's own levels; for the CLI's default model or an unlisted name, the levels
        every listed model supports, so the choice is valid whatever model the CLI picks."""
        m = self.model(model) if model else None
        if m:
            return m.efforts
        models = self.models()
        common = set.intersection(*(set(x.efforts) for x in models)) if models else set()
        return tuple(e for e in (models[0].efforts if models else ()) if e in common)

    @abstractmethod
    def _read_models(self) -> list[Model]: ...

    @abstractmethod
    def accepts_model(self, name: str) -> bool:
        """Whether a model name may be chosen for this engine."""


class ClaudeEngine(Engine):
    name, label, command, env_var = "claude", "Claude Code", "claude", "JOBSEEKER_CLAUDE"
    # ponytail: Claude Code has no command that lists models; its --help names the aliases. haiku is
    # known from S1; a full model name is accepted too.
    KNOWN_ALIASES = ("haiku",)

    def _read_models(self) -> list[Model]:
        text = self._run("--help")
        model_help = re.search(r"--model <model>(.*?)\n\s*--", text, re.S)
        aliases = re.findall(r"'([a-z][\w.-]*)'", model_help.group(1)) if model_help else []
        effort_help = re.search(r"--effort <level>.*?\(([^)]*)\)", text, re.S)
        efforts = tuple(e.strip() for e in effort_help.group(1).split(",")) if effort_help else ()
        names = list(dict.fromkeys([*aliases, *self.KNOWN_ALIASES]))
        return [Model(n, efforts) for n in names]

    def accepts_model(self, name: str) -> bool:
        return bool(re.fullmatch(r"[a-z][\w.\[\]-]*", name))  # an alias or a full model name


class CodexEngine(Engine):
    name, label, command, env_var = "codex", "Codex", "codex", "JOBSEEKER_CODEX"

    def _read_models(self) -> list[Model]:
        """The catalog for the user's account; the one bundled with the CLI if that cannot be read.
        Reading it changes nothing in the user's Codex folder (checked in F2)."""
        try:
            catalog = json.loads(self._run("debug", "models"))
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError):
            catalog = json.loads(self._run("debug", "models", "--bundled"))
        out = []
        for m in catalog.get("models", []):
            if m.get("visibility") != "list":
                continue
            levels = tuple(e["effort"] if isinstance(e, dict) else e for e in m.get("supported_reasoning_levels") or [])
            out.append(Model(m["slug"], levels, m.get("default_reasoning_level")))
        return out

    def accepts_model(self, name: str) -> bool:
        return self.model(name) is not None

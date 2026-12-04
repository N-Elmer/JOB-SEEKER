"""Which engine, model and effort each agent role runs with. Claude Code is the default for every role
(decided 2026-12-01); the user may switch to Codex for all roles or per role, and set a model and
an effort per role, each defaulting to the CLI's own setting (None). If the chosen CLI is not
installed, the other one is used and the choice says so, for Settings to show."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from src.agent.LLM.engine import Engine
from src.database.settings_repository import SettingsRepository

DEFAULT_ENGINE = "claude"
KEY = "engines"  # settings: {"all": {...}, "roles": {role: {...}}}, each {"engine", "model", "effort"}


class NoEngine(RuntimeError):
    """Neither Claude Code nor Codex is installed."""


@dataclass(frozen=True)
class Choice:
    engine: Engine
    model: str | None
    effort: str | None
    fallback: bool = False  # the chosen CLI is missing and the other one stands in


class EngineCatalog:
    def __init__(self, engines: list[Engine], settings: SettingsRepository):
        self.engines = {e.name: e for e in engines}
        self.settings = settings

    def installed(self) -> list[Engine]:
        return [e for e in self.engines.values() if e.installed()]

    def describe(self) -> list[dict]:
        """What Settings shows: each engine, whether it is installed, its version, models and efforts,
        and the problem if the CLI is there but does not answer."""
        out = []
        for e in self.engines.values():
            item = {"name": e.name, "label": e.label, "installed": e.installed(), "version": None, "models": [],
                    "efforts": [], "problem": None}
            try:
                item["version"] = e.version()
                item["models"] = [{"name": m.name, "efforts": list(m.efforts), "default_effort": m.default_effort}
                                  for m in e.models()]
                item["efforts"] = list(e.efforts_for(None))  # for the CLI's own default model
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as err:
                item["problem"] = f"{type(err).__name__}: {err}"[:300]
            out.append(item)
        return out

    def choice(self, role: str) -> Choice:
        saved = self.settings.get(KEY, {})
        pick = {"engine": DEFAULT_ENGINE, "model": None, "effort": None, **saved.get("all", {}),
                **saved.get("roles", {}).get(role, {})}
        engine = self.engines[pick["engine"]]
        if engine.installed():
            return Choice(engine, pick["model"], pick["effort"])
        other = next(iter(self.installed()), None)
        if other is None:
            raise NoEngine("Install and sign in to Claude Code or Codex")
        return Choice(other, None, None, fallback=True)  # the other CLI's own model and effort

    def set_choice(self, role: str | None, engine: str | None, model: str | None = None, effort: str | None = None) -> None:
        """Save a choice for one role, or for all roles (role None); a role's own choice still wins
        over the one for all roles; engine None drops a role's own choice. Refuses what the engine
        does not offer."""
        saved = self.settings.get(KEY, {})
        if engine is None and role is not None:
            saved.get("roles", {}).pop(role, None)
            self.settings.set(KEY, saved)
            return
        e = self.engines.get(engine)
        if e is None:
            raise ValueError(f"unknown engine {engine!r}")
        if model is not None and not e.accepts_model(model):
            raise ValueError(f"{e.label} has no model {model!r}")
        if effort is not None and effort not in e.efforts_for(model):
            raise ValueError(f"{e.label} offers no effort {effort!r} for {model or 'its default model'}")
        pick = {"engine": engine, "model": model, "effort": effort}
        if role is None:
            saved["all"] = pick
        else:
            saved.setdefault("roles", {})[role] = pick
        self.settings.set(KEY, saved)

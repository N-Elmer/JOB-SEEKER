"""The AI engines: the Claude Code and Codex CLIs the user has installed and signed in to (contract 1:
no API keys). Each is found on PATH, or where JOBSEEKER_CLAUDE / JOBSEEKER_CODEX points, and reports
its version, its models and each model's effort levels without running a model, builds the
command for one isolated run (the flags proven in S1 and S2), and turns each line it prints into
RunEvents. The parsers allow only what is known to be safe: anything else is "forbidden" or
"unknown", and the harness's watchdog stops the run (contract 1).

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
from pathlib import Path

from src.agent.LLM.run_event import RunEvent

SERVER = "jobseeker"  # our MCP server's name in every run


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
    def argv(self, prompt: str, tools: tuple[str, ...], schema: dict, workdir: Path,
             model: str | None = None, effort: str | None = None, mcp: dict | None = None) -> list[str]:
        """The command for one run in `workdir`: only `tools` from our MCP server (`mcp`: its command
        and args), output as `schema`. Writes any file the CLI needs into `workdir`."""

    @abstractmethod
    def parse(self, obj: dict) -> list[RunEvent]:
        """The RunEvents in one JSON line the CLI printed."""

    @abstractmethod
    def output(self, events: list[RunEvent], workdir: Path):
        """The run's structured output, or None."""

    def check_init(self, event: RunEvent, tools: tuple[str, ...]) -> str | None:
        """A reason to stop the run, if the session did not start with exactly the role's tools."""
        return None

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

    PREFIX = f"mcp__{SERVER}__"
    # the event types and system subtypes known to be safe (S1); tuning knob for new CLI versions
    SYSTEM_INFO = ("thinking_tokens",)

    def argv(self, prompt, tools, schema, workdir, model=None, effort=None, mcp=None):
        a = [self.binary, "-p", prompt, "--output-format", "stream-json", "--verbose", "--json-schema",
             json.dumps(schema), "--strict-mcp-config", "--tools", "", "--permission-mode", "dontAsk",
             "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence"]
        if tools:
            cfg = workdir / "mcp.json"
            cfg.write_text(json.dumps({"mcpServers": {SERVER: mcp}}))
            a += ["--mcp-config", str(cfg), "--allowedTools", " ".join(self.PREFIX + t for t in tools)]
        if model:
            a += ["--model", model]
        if effort:
            a += ["--effort", effort]
        return a

    def parse(self, obj):
        kind = obj.get("type")
        if kind == "system":
            sub = obj.get("subtype")
            if sub == "init":
                return [RunEvent("init", data=obj)]
            if sub in self.SYSTEM_INFO:
                return [RunEvent("info", sub, data=obj)]
            if sub == "permission_denied":
                return [RunEvent("forbidden", f"permission denied: {obj.get('tool_name', '')}", data=obj)]
            return [RunEvent("unknown", f"system/{sub}", data=obj)]
        if kind in ("assistant", "user"):
            out = []
            for block in (obj.get("message") or {}).get("content") or []:
                b = block.get("type")
                if b == "text":
                    out.append(RunEvent("message", block.get("text", ""), data=obj))
                elif b == "tool_use":
                    name = block.get("name", "")
                    out.append(RunEvent("tool_call", json.dumps(block.get("input", {})),
                                        name.removeprefix(self.PREFIX) if name.startswith(self.PREFIX) else name, obj))
                elif b == "tool_result":
                    out.append(RunEvent("tool_result", "error" if block.get("is_error") else "", data=obj))
                elif b in ("thinking", "redacted_thinking"):
                    out.append(RunEvent("info", "thinking", data=obj))
                else:
                    out.append(RunEvent("unknown", f"content block {b}", data=obj))
            return out
        if kind == "rate_limit_event":
            return [RunEvent("info", "rate limit", data=obj)]
        if kind == "result":
            return [RunEvent("error" if obj.get("is_error") else "result", str(obj.get("result") or ""), data=obj)]
        return [RunEvent("unknown", str(kind), data=obj)]

    def check_init(self, event, tools):
        got = set(event.data.get("tools") or [])
        want = {self.PREFIX + t for t in tools} | {"StructuredOutput"}
        if got != want:
            return f"session tools {sorted(got)} are not the role's {sorted(want)}"
        servers = {s.get("name"): s.get("status") for s in event.data.get("mcp_servers") or []}
        if tools and servers.get(SERVER) != "connected":
            return f"our MCP server is {servers.get(SERVER)!r}, not connected"
        if set(servers) - {SERVER}:
            return f"unexpected MCP servers {sorted(set(servers) - {SERVER})}"
        return None

    def output(self, events, workdir):
        result = next((e for e in reversed(events) if e.kind == "result"), None)
        return result.data.get("structured_output") if result else None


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

    # features that would give a run a shell, a browser, images, plugins, hooks, sub-agents (S2)
    TOOLS_OFF = ("shell_tool", "view_image", "image_generation", "browser_use", "browser_use_external",
                 "browser_use_full_cdp_access", "computer_use", "in_app_browser", "apps", "plugins", "hooks",
                 "multi_agent", "skill_search", "tool_suggest", "sleep_tool", "goals", "remote_plugin",
                 "skill_mcp_dependency_install")
    # item types known to be safe (S2); every other item (a command, a file change, a web search, a
    # sub-agent, a configuration warning) is forbidden. Tuning knob for new CLI versions.
    SAFE_ITEMS = ("agent_message", "reasoning", "mcp_tool_call")

    def argv(self, prompt, tools, schema, workdir, model=None, effort=None, mcp=None):
        (workdir / "schema.json").write_text(json.dumps(schema))
        a = [self.binary, "exec", "--json", "--output-schema", str(workdir / "schema.json"), "-o",
             str(workdir / "last.txt"), "--ephemeral", "--skip-git-repo-check", "--ignore-user-config",
             "--ignore-rules", "-C", str(workdir), "-s", "read-only", "-c", "project_doc_max_bytes=0",
             "-c", 'web_search="disabled"']
        for feature in self.TOOLS_OFF:
            a += ["--disable", feature]
        if tools:
            a += ["-c", f"mcp_servers.{SERVER}.command={json.dumps(mcp['command'])}",
                  "-c", f"mcp_servers.{SERVER}.args={json.dumps(mcp['args'])}",
                  "-c", f"mcp_servers.{SERVER}.enabled_tools={json.dumps(list(tools))}",
                  "-c", f'mcp_servers.{SERVER}.default_tools_approval_mode="approve"']
        if model:
            a += ["-m", model]
        if effort:
            a += ["-c", f'model_reasoning_effort="{effort}"']
        return a + [prompt]

    def parse(self, obj):
        kind = obj.get("type")
        if kind in ("thread.started", "turn.started", "turn.completed"):
            return [RunEvent("info", kind, data=obj)]
        if kind in ("turn.failed", "error"):
            msg = obj.get("message") or (obj.get("error") or {}).get("message", "")
            return [RunEvent("error", str(msg), data=obj)]
        if kind in ("item.started", "item.updated", "item.completed"):
            item = obj.get("item") or {}
            it = item.get("type")
            if it not in self.SAFE_ITEMS:
                return [RunEvent("forbidden", f"{it} item", data=obj)]
            if it == "mcp_tool_call":
                if item.get("server") != SERVER:
                    return [RunEvent("forbidden", f"tool of server {item.get('server')!r}", item.get("tool", ""), obj)]
                if kind == "item.started":
                    return [RunEvent("tool_call", json.dumps(item.get("arguments")), item.get("tool", ""), obj)]
                if kind == "item.completed":
                    return [RunEvent("tool_result", "error" if item.get("error") else "", item.get("tool", ""), obj)]
                return [RunEvent("info", "tool call update", data=obj)]
            if it == "agent_message" and kind == "item.completed":
                return [RunEvent("message", item.get("text", ""), data=obj)]
            return [RunEvent("info", it, data=obj)]
        return [RunEvent("unknown", str(kind), data=obj)]

    def output(self, events, workdir):
        """The last message is the schema output (S2); the -o file holds the same."""
        last = next((e.text for e in reversed(events) if e.kind == "message"), None)
        if last is None and (workdir / "last.txt").exists():
            last = (workdir / "last.txt").read_text()
        try:
            return json.loads(last) if last else None
        except json.JSONDecodeError:
            return None

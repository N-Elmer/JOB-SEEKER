"""One event format for both CLIs, for the console, the log replay and the watchdog."""

from __future__ import annotations

from dataclasses import dataclass, field

# init, message, tool_call, tool_result, result, info, error: normal events
# forbidden: something outside any role (a shell command, a file change, a web search, a sub-agent,
# a refused permission, a configuration warning); unknown: an event the parser does not know.
# The watchdog stops a run on either (contract 1).
KINDS = ("init", "message", "tool_call", "tool_result", "result", "info", "error", "forbidden", "unknown")


@dataclass(frozen=True)
class RunEvent:
    kind: str
    text: str = ""
    tool: str = ""  # tool calls: our MCP tool's own name (no engine prefix), or the engine's tool name
    data: dict = field(default_factory=dict, compare=False)  # the raw event

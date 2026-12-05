"""Agent roles: what each one may call and what it must return. A role's tool set is as narrow as its
task (contract 1): its exact tool names on our MCP server, nothing else. Prompts and schemas are code
(prompts/<role>.md, schemas/<role>.json): they change only with a check on invented data. Roles
join the table with the tasks that build them."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent

# name: (tools, timeout in seconds)
TABLE = {
    "check": ((), 180),  # Settings: is the CLI installed, signed in and answering?
    "profile": ((), 600),  # onboarding: CV and replies in the prompt, so no tools
    # D2: the app reads the page (robots.txt, its pace) and gives its text and links in the prompt.
    # ponytail: no browser yet, so a page built by scripts is not read; the browser tools join with A1
    "discover": ((), 600),
    # D3: the searches and summary in the prompt; the app checks each website before the user sees it
    "suggest": ((), 600),
    # D5: a few jobs per run with the CV (no name or contact lines) and searches in the prompt
    "match": ((), 900),
    # T2: suggestions and questions only; the CV and the user's letter (no name or contact lines),
    # the match's reasons and gaps, one job, and earlier answers in the prompt
    "tailor": ((), 900),
}


@dataclass(frozen=True)
class Role:
    name: str
    tools: tuple[str, ...]
    timeout: float
    prompt: str
    schema: dict


class RoleRegistry:
    def __init__(self, table: dict = TABLE, folder: Path = HERE):
        self.roles = {name: Role(name, tuple(tools), timeout, (folder / "prompts" / f"{name}.md").read_text(),
                                 json.loads((folder / "schemas" / f"{name}.json").read_text()))
                      for name, (tools, timeout) in table.items()}

    def get(self, name: str) -> Role:
        if name not in self.roles:
            raise KeyError(f"no role {name!r}")
        return self.roles[name]

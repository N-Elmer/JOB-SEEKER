"""Start with the computer: a desktop entry in ~/.config/autostart/ that runs `app.py --minimized`
(verified in S6). Written and removed by the Settings switch; it lives only on this computer."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from src.database.paths import ROOT

ICON = ROOT / "static/icons/job-seeker.svg"


def exec_arg(arg: str) -> str:
    """One Exec argument, quoted as the desktop entry spec asks: inside double quotes, \\ " ` $ are
    escaped with a backslash; then the value's own escapes (\\ doubled) and % doubled."""
    quoted = '"' + re.sub(r'([\\"`$])', r"\\\1", arg) + '"'
    return quoted.replace("\\", "\\\\").replace("%", "%%")


class Autostart:
    FILE = "job-seeker.desktop"

    def __init__(self, folder: Path | None = None, argv: list[str] | None = None):
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        self.file = (folder or config / "autostart") / self.FILE
        self.argv = argv or [sys.executable, str(ROOT / "app.py"), "--minimized"]

    def enabled(self) -> bool:
        return self.file.exists()

    def entry(self) -> str:
        return ("[Desktop Entry]\nType=Application\nName=Job Seeker\nComment=Local job-search agent\n"
                f"Exec={' '.join(exec_arg(a) for a in self.argv)}\nIcon={ICON}\nTerminal=false\n"
                "X-GNOME-Autostart-enabled=true\n")

    def set(self, on: bool) -> None:
        if on:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(self.entry())
        else:
            self.file.unlink(missing_ok=True)

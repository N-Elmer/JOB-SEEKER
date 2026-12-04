"""The Console page: every agent run, live or replayed, readable or raw (F4)."""

from __future__ import annotations

from flask import Blueprint, redirect, render_template

from src.database.settings_repository import SettingsRepository


class ConsoleController:
    def __init__(self, token: str, settings: SettingsRepository):
        self.token, self.settings = token, settings
        bp = self.blueprint = Blueprint("console", __name__)
        bp.get("/console")(self.page)
        # ponytail: the start page until the Inbox exists (D6)
        bp.get("/")(lambda: redirect("/console"))

    def page(self):
        return render_template("console.html", token=self.token, page="console",
                               raw=self.settings.preference("console_view") == "raw")

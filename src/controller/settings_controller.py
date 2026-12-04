"""The Settings page (F5): engine, background work, the Console's view, autostart. Its data comes from
and goes to /api/settings."""

from __future__ import annotations

from flask import Blueprint, render_template


class SettingsController:
    def __init__(self, token: str):
        self.token = token
        self.blueprint = Blueprint("settings", __name__)
        self.blueprint.get("/settings")(lambda: render_template("settings.html", token=self.token, page="settings"))

"""The Console page: every agent run, live or replayed, readable or raw (F4)."""

from __future__ import annotations

from flask import Blueprint, redirect, render_template


class ConsoleController:
    def __init__(self, token: str):
        self.token = token
        bp = self.blueprint = Blueprint("console", __name__)
        bp.get("/console")(self.page)
        # ponytail: the start page until the Inbox exists (D6)
        bp.get("/")(lambda: redirect("/console"))

    def page(self):
        return render_template("console.html", token=self.token, page="console")

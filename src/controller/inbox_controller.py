"""The Inbox page (D6): the jobs found, scored ones first, each with its source's credit, and the
search rounds. Its data comes from /api/jobs and /api/search."""

from __future__ import annotations

from flask import Blueprint, render_template


class InboxController:
    def __init__(self, token: str):
        self.token = token
        self.blueprint = Blueprint("inbox", __name__)
        self.blueprint.get("/inbox")(lambda: render_template("inbox.html", token=self.token, page="inbox"))

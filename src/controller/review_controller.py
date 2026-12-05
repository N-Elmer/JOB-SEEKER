"""The Review page (T3): one job, its match, the changes to its CV and letter, the PDFs, the answers
a form may use, and the user's decision. Its data comes from /api/jobs/<id> and /api/profile."""

from __future__ import annotations

from flask import Blueprint, render_template


class ReviewController:
    def __init__(self, token: str):
        self.token = token
        self.blueprint = Blueprint("review", __name__)
        self.blueprint.get("/review")(lambda: render_template("review.html", token=self.token, page="inbox"))

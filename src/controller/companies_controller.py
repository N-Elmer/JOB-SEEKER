"""The Companies page (D2): the watchlist. Its data comes from and goes to /api/companies."""

from __future__ import annotations

from flask import Blueprint, render_template


class CompaniesController:
    def __init__(self, token: str):
        self.token = token
        self.blueprint = Blueprint("companies", __name__)
        self.blueprint.get("/companies")(lambda: render_template("companies.html", token=self.token, page="companies"))

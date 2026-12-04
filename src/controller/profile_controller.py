"""The Profile page (F6): onboarding on the first start (CV, the profile agent's questions, the
draft to review) and profile edits afterwards. Its data comes from and goes to /api/profile."""

from __future__ import annotations

from flask import Blueprint, redirect, render_template

from src.database.profile_repository import ProfileRepository


class ProfileController:
    def __init__(self, token: str, profiles: ProfileRepository):
        self.token, self.profiles = token, profiles
        bp = self.blueprint = Blueprint("profile", __name__)
        bp.get("/profile")(lambda: render_template("profile.html", token=self.token, page="profile"))
        bp.get("/")(self.start)

    def start(self):
        """Onboarding until a profile is saved. ponytail: then the console, until the Inbox exists (D6)."""
        return redirect("/console" if self.profiles.searches() else "/profile")

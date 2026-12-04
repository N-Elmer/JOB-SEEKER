"""Company job boards on applicant tracking systems: each company's public board, read through the
keyless endpoint the vendor documents for building careers pages (terms checked 2026-12-05).
Lever's docs say third parties may read published postings; Greenhouse, Ashby and Workable publish
their endpoints for careers pages, and nothing in their terms forbids reading them. SmartRecruiters
is left out: its API host's robots.txt allows only one named crawler (contract 4)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import quote

from src.agent.tools.sources.job_source import JobSource, Posting, html_to_text

CHECKED = "2026-12-05"


def _remote(*texts) -> bool | None:
    """True when a location says remote; None when the source does not say."""
    return True if any(t and "remote" in str(t).lower() for t in texts) else None


class GreenhouseSource(JobSource):
    name, label, kind = "greenhouse", "Greenhouse", "ats"
    terms_url, terms_checked_on = "https://docs.greenhouse.io/job-board.html", CHECKED
    api = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
    # ponytail: EU boards (job-boards.eu.greenhouse.io) have no API host anyone could confirm; add one when found
    patterns = (r"https?://(?:boards|job-boards)\.greenhouse\.io/embed/job_board(?:/js)?\?for=([\w-]+)",
                r"https?://(?:boards|job-boards)\.greenhouse\.io/(?!embed\b)([\w-]+)")

    def fetch(self, board: str = "") -> list[Posting]:
        data = self.fetcher.json(self.api.format(board=quote(board)), self.robots)
        return [Posting(self.name, board, str(j["id"]), j["absolute_url"], j["title"], j.get("company_name"),
                        (j.get("location") or {}).get("name"), _remote((j.get("location") or {}).get("name")),
                        j.get("first_published") or j.get("updated_at"), html_to_text(j.get("content")))
                for j in data.get("jobs", [])]


class LeverSource(JobSource):
    """A board is the site name, or "eu:<site>" for a board on Lever's EU host."""
    name, label, kind = "lever", "Lever", "ats"
    terms_url, terms_checked_on = "https://github.com/lever/postings-api", CHECKED
    api = {"": "https://api.lever.co/v0/postings/{board}?mode=json",
           "eu": "https://api.eu.lever.co/v0/postings/{board}?mode=json"}
    patterns = (r"https?://jobs\.(eu\.)?lever\.co/([\w-]+)",)

    @classmethod
    def board_from_url(cls, url: str) -> str | None:
        m = re.match(cls.patterns[0], url.strip(), re.I)
        return (("eu:" if m.group(1) else "") + m.group(2)) if m else None

    def fetch(self, board: str = "") -> list[Posting]:
        region, _, site = board.rpartition(":")
        data = self.fetcher.json(self.api[region].format(board=quote(site)), self.robots)
        out = []
        for j in data:
            cat = j.get("categories") or {}
            lists = "\n\n".join(f"{x.get('text', '')}\n{html_to_text(x.get('content'))}" for x in j.get("lists") or [])
            text = "\n\n".join(t for t in (j.get("descriptionPlain"), lists, j.get("additionalPlain")) if t)
            created = j.get("createdAt")
            out.append(Posting(self.name, board, j["id"], j["hostedUrl"], j["text"], None, cat.get("location"),
                               True if j.get("workplaceType") == "remote" else False if j.get("workplaceType") in ("on-site", "hybrid") else None,
                               datetime.fromtimestamp(created / 1000, timezone.utc).isoformat() if created else None,
                               text.strip()))
        return out


class AshbySource(JobSource):
    name, label, kind = "ashby", "Ashby", "ats"
    terms_url, terms_checked_on = "https://developers.ashbyhq.com/docs/public-job-posting-api", CHECKED
    api = "https://api.ashbyhq.com/posting-api/job-board/{board}"
    # its API host answers robots.txt with 401 (the API's own login wall, not crawler rules); the
    # endpoint is documented as public, so robots.txt does not apply to it
    robots = False
    patterns = (r"https?://jobs\.ashbyhq\.com/([\w.-]+)",)

    def fetch(self, board: str = "") -> list[Posting]:
        data = self.fetcher.json(self.api.format(board=quote(board)), self.robots)
        return [Posting(self.name, board, j["id"], j["jobUrl"], j["title"], None, j.get("location"),
                        j.get("isRemote") if j.get("isRemote") is not None else _remote(j.get("location")),
                        j.get("publishedAt"), j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")))
                for j in data.get("jobs", []) if j.get("isListed", True)]  # unlisted: meant for direct links only


class WorkableSource(JobSource):
    name, label, kind = "workable", "Workable", "ats"
    terms_url, terms_checked_on = "https://help.workable.com/hc/en-us/articles/115012771647", CHECKED
    api = "https://apply.workable.com/api/v1/widget/accounts/{board}?details=true"
    patterns = (r"https?://apply\.workable\.com/(?!api/|j/)([\w-]+)",
                r"https?://(?!www\.|apply\.|help\.|resources\.)([\w-]+)\.workable\.com")

    def fetch(self, board: str = "") -> list[Posting]:
        data = self.fetcher.json(self.api.format(board=quote(board)), self.robots)
        out = []
        for j in data.get("jobs", []):
            place = ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x) or None
            remote = True if j.get("telecommuting") or j.get("workplace_type") == "remote" else None
            out.append(Posting(self.name, board, j["shortcode"], j.get("url") or j.get("shortlink"), j["title"],
                               data.get("name"), place, remote, j.get("published_on") or j.get("created_at"),
                               html_to_text(j.get("description"))))
        return out


ATS = (GreenhouseSource, LeverSource, AshbySource, WorkableSource)

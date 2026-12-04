"""Company job boards on applicant tracking systems: each company's public board, read through the
keyless endpoint the vendor documents for building careers pages (terms checked 2026-12-05).
Lever's docs say third parties may read published postings; Greenhouse, Ashby and Workable publish
their endpoints for careers pages, and nothing in their terms forbids reading them. Oracle Recruiting
Cloud (a documented REST resource; no robots.txt on its hosts) and Teamtailor (the RSS feed each
careers site links; nothing in its terms on automated reading) joined for employers in the UAE.
SmartRecruiters is left out: its API host's robots.txt allows only one named crawler (contract 4)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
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


class OracleSource(JobSource):
    """A board is "<host>/<site>": the company's Oracle Recruiting Cloud host and its career site.
    Its list has no description, so each new job is described with one more request."""
    name, label, kind = "oracle", "Oracle Recruiting Cloud", "ats"
    guessable = False  # a board is a host of its own
    terms_url = "https://docs.oracle.com/en/cloud/saas/human-resources/farws/op-recruitingcejobrequisitions-get.html"
    terms_checked_on = CHECKED
    scheme = "https"
    api = ("{scheme}://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
           "&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},limit=25,offset={offset},"
           "sortBy=POSTING_DATES_DESC")
    detail = ("{scheme}://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
              "&finder=ById;Id=%22{id}%22,siteNumber={site}")
    page = "{scheme}://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{id}"
    patterns = (r"https?://([\w-]+\.fa\.[\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/[\w-]+/sites/([\w-]+)",)
    pages = 8  # the 200 newest

    @classmethod
    def board_from_url(cls, url: str) -> str | None:
        m = re.match(cls.patterns[0], url.strip(), re.I)
        return f"{m.group(1)}/{m.group(2)}" if m else None

    def fetch(self, board: str = "") -> list[Posting]:
        host, _, site = board.partition("/")
        out = []
        for page in range(self.pages):
            data = self.fetcher.json(self.api.format(scheme=self.scheme, host=host, site=site, offset=25 * page), self.robots)
            item = (data.get("items") or [{}])[0]
            jobs = item.get("requisitionList") or []
            for j in jobs:
                kind = str(j.get("WorkplaceTypeCode") or "").upper()
                remote = True if "REMOTE" in kind else False if kind.startswith("ORA_") else _remote(j.get("PrimaryLocation"))
                out.append(Posting(self.name, board, str(j["Id"]), self.page.format(scheme=self.scheme, host=host, site=site, id=j["Id"]),
                                   j["Title"], None, j.get("PrimaryLocation"), remote, j.get("PostedDate"),
                                   html_to_text(j.get("ShortDescriptionStr"))))
            if not jobs or 25 * (page + 1) >= (item.get("TotalJobsCount") or 0):
                break
        return out

    def describe(self, posting: Posting) -> Posting:
        host, _, site = posting.board.partition("/")
        data = self.fetcher.json(self.detail.format(scheme=self.scheme, host=host, site=site, id=posting.external_id), self.robots)
        d = (data.get("items") or [{}])[0]
        text = "\n\n".join(html_to_text(d.get(k)) for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr",
                                                            "ExternalQualificationsStr") if d.get(k))
        return replace(posting, description=text or posting.description)


class TeamtailorSource(JobSource):
    """A board is the careers site's host (<company>.teamtailor.com, or the company's own domain whose
    page links its /jobs.rss)."""
    name, label, kind = "teamtailor", "Teamtailor", "ats"
    guessable = False  # mostly on the company's own domain
    terms_url, terms_checked_on = "https://www.teamtailor.com/en/terms-and-conditions/", CHECKED
    scheme = "https"
    feed = "{scheme}://{board}/jobs.rss"
    patterns = (r"https?://([\w-]+\.teamtailor\.com)", r"https?://([\w.:-]+)/jobs\.rss")
    TT = "{https://teamtailor.com/locations}"
    remote = {"fully": True, "none": False, "hybrid": False}

    def fetch(self, board: str = "") -> list[Posting]:
        root = ET.fromstring(self.fetcher.get(self.feed.format(scheme=self.scheme, board=board), self.robots))
        out = []
        for i in root.iter("item"):
            places = [", ".join(x for x in (loc.findtext(f"{self.TT}city"), loc.findtext(f"{self.TT}country")) if x)
                      for loc in i.iter(f"{self.TT}location")]
            when = i.findtext("pubDate")
            try:
                when = parsedate_to_datetime(when).isoformat() if when else None
            except (TypeError, ValueError):
                pass
            out.append(Posting(self.name, board, i.findtext("guid") or i.findtext("link"), i.findtext("link"), i.findtext("title"),
                               i.findtext("company_name"), "; ".join(p for p in places if p) or None,
                               self.remote.get(i.findtext("remoteStatus")), when, html_to_text(i.findtext("description"))))
        return [p for p in out if p.url and p.title]


ATS = (GreenhouseSource, LeverSource, AshbySource, WorkableSource, OracleSource, TeamtailorSource)

"""Company job boards on applicant tracking systems: each company's public board, read through the
keyless endpoint the vendor documents for building careers pages (terms checked 2026-12-05).
Lever's docs say third parties may read published postings; Greenhouse, Ashby and Workable publish
their endpoints for careers pages, and nothing in their terms forbids reading them. Oracle Recruiting
Cloud (a documented REST resource; no robots.txt on its hosts) and Teamtailor (the RSS feed each
careers site links; nothing in its terms on automated reading) joined for employers in the UAE.
SmartRecruiters is left out: its API host's robots.txt allows only one named crawler (contract 4).
Workday and Phenom career sites joined 2026-12-09, by the user's rule that only an explicit refusal
keeps a source out: each career site's robots.txt allows its pages, and no career site links terms.
Workday's own site terms forbid robots on "our Sites" (workday.com and associated pages); the
career sites on myworkdayjobs.com belong to the employers and do not reference those terms, so the
user may switch Workday off in Settings if they read them otherwise. Phenom's terms say they do not
apply to the platform as provided to its customers (the career sites). A site that refuses our own
User-Agent is reported, never disguised past."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime, timedelta, timezone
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


class WorkdaySource(JobSource):
    """A board is "<host>/<site>": <tenant>.wdN.myworkdayjobs.com and its career site. The list is newest
    first and has no description, so each new job is described with one more request."""
    name, label, kind = "workday", "Workday", "ats"
    guessable = False  # the host's wdN differs per tenant
    terms_url, terms_checked_on = "https://www.workday.com/en-us/legal/site-terms.html", "2026-12-09"
    scheme = "https"
    patterns = (r"https?://([\w-]+\.wd\d+\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)",)
    pages = 10  # ponytail: the 200 newest; a large employer's older jobs in the user's place are missed, search by place if that bites

    @classmethod
    def board_from_url(cls, url: str) -> str | None:
        m = re.match(cls.patterns[0], url.strip(), re.I)
        return f"{m.group(1)}/{m.group(2)}" if m and m.group(2).lower() not in ("wday", "en", "job") else None

    def _api(self, board: str) -> str:
        host, _, site = board.partition("/")
        return f"{self.scheme}://{host}/wday/cxs/{host.split('.')[0]}/{site}"

    def fetch(self, board: str = "") -> list[Posting]:
        host, _, site = board.partition("/")
        out = []
        for page in range(self.pages):
            data = self.fetcher.json(self._api(board) + "/jobs", self.robots,
                                     body={"appliedFacets": {}, "limit": 20, "offset": 20 * page, "searchText": ""})
            jobs = data.get("jobPostings") or []
            for j in jobs:
                if not j.get("externalPath"):
                    continue
                out.append(Posting(self.name, board, j["externalPath"], f"{self.scheme}://{host}/{site}{j['externalPath']}",
                                   j["title"], None, j.get("locationsText"), _remote(j.get("locationsText")),
                                   _posted(j.get("postedOn")), ""))
            if not jobs or 20 * (page + 1) >= (data.get("total") or 0):
                break
        return out

    def describe(self, posting: Posting) -> Posting:
        d = self.fetcher.json(self._api(posting.board) + posting.external_id, self.robots).get("jobPostingInfo") or {}
        remote = True if "remote" in str(d.get("remoteType") or "").lower() else posting.remote
        return replace(posting, description=html_to_text(d.get("jobDescription")) or posting.description,
                       location=d.get("location") or posting.location, remote=remote,
                       posted_at=d.get("startDate") or posting.posted_at,
                       company=(d.get("hiringOrganization") or {}).get("name") or posting.company)


def _posted(text: str | None) -> str | None:
    """Workday's "Posted Today", "Posted Yesterday", "Posted 6 Days Ago", "Posted 30+ Days Ago" as a date."""
    t = (text or "").lower()
    days = 0 if "today" in t else 1 if "yesterday" in t else int(m.group(1)) if (m := re.search(r"(\d+)", t)) else None
    return None if days is None else (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()


class PhenomSource(JobSource):
    """A board is "<host>/<locale>", e.g. careers.example.com/en_us: a Phenom career site, known by its
    page (no URL names the vendor). The list is read from the endpoint the site's own pages use; each
    new job is described with one more request."""
    name, label, kind = "phenom", "Phenom", "ats"
    guessable = False
    terms_url, terms_checked_on = "https://www.phenom.com/terms--conditions", "2026-12-09"
    scheme = "https"
    size, pages = 50, 4  # the 200 the site shows first

    @classmethod
    def board_in_page(cls, markup: str, url: str) -> str | None:
        if "phApp.ddo" not in markup and "phenompeople.com" not in markup:
            return None
        m = re.search(r'"locale"\s*:\s*"([a-z]{2}_[a-z]+)"', markup, re.I)
        host = re.match(r"https?://([\w.:-]+)", url)
        return f"{host.group(1)}/{m.group(1).lower()}" if m and host else None

    def _post(self, board: str, body: dict) -> dict:
        host, _, locale = board.partition("/")
        return self.fetcher.json(f"{self.scheme}://{host}/widgets", self.robots, body={
            "lang": locale, "country": locale.split("_", 1)[1], "deviceType": "desktop", "siteType": "external", **body})

    def fetch(self, board: str = "") -> list[Posting]:
        host, _, locale = board.partition("/")
        lang, country = locale.split("_", 1)
        out = []
        for page in range(self.pages):
            r = self._post(board, {"pageName": "search-results", "ddoKey": "refineSearch", "from": self.size * page,
                                   "size": self.size, "jobs": True, "counts": False, "all_fields": [], "keywords": "",
                                   "global": True, "selected_fields": {}}).get("refineSearch") or {}
            jobs = (r.get("data") or {}).get("jobs") or []
            for j in jobs:
                out.append(Posting(self.name, board, str(j["jobId"]), f"{self.scheme}://{host}/{country}/{lang}/job/{j['jobId']}",
                                   j["title"], None, j.get("location") or j.get("cityStateCountry"), _remote(j.get("location")),
                                   j.get("postedDate") or j.get("dateCreated"), j.get("descriptionTeaser") or ""))
            if not jobs or self.size * (page + 1) >= (r.get("totalHits") or 0):
                break
        return out

    def describe(self, posting: Posting) -> Posting:
        j = ((self._post(posting.board, {"pageName": "job", "ddoKey": "jobDetail", "jobId": posting.external_id})
              .get("jobDetail") or {}).get("data") or {}).get("job") or {}
        return replace(posting, description=html_to_text(j.get("description")) or posting.description,
                       company=j.get("companyName") or posting.company)


ATS = (GreenhouseSource, LeverSource, AshbySource, WorkableSource, OracleSource, TeamtailorSource, WorkdaySource, PhenomSource)

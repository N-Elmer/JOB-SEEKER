"""Public job boards with a keyless feed whose terms allow this use: a personal assistant that reads
the feed a few times a day and shows the jobs to its one user, with the credit and link each board
asks for (terms checked 2026-12-05; their notices are quoted in the attribution). A board is read as
its recent feed, filtered by the app (D4); Himalayas and JobTech, too large to read whole, are
searched with the user's job titles (`query`).

The UAE's boards (added 2026-12-09, after a check of each candidate's terms and robots.txt): Dubai
Careers, GulfJobs' published XML feeds and Michael Page's UAE listings; and two remote boards whose
jobs are mostly open worldwide (We Work Remotely, Working Nomads). Bayt, NaukriGulf, Dubizzle,
Hays, Dr.Job, SmartRecruiters and others forbid automated access in their terms or robots.txt
and are never read."""

from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urlencode

from src.agent.tools.sources.job_source import JobSource, Posting, html_to_text

CHECKED = "2026-12-05"


def _iso(seconds) -> str | None:
    return datetime.fromtimestamp(int(seconds), timezone.utc).isoformat() if seconds else None


def _rfc822(text: str | None) -> str | None:
    """An RSS date ("Wed, 09 Dec 2026 00:40:20 +0000") as ISO 8601."""
    try:
        return parsedate_to_datetime(text).isoformat() if text else None
    except (TypeError, ValueError):
        return None


class RemotiveSource(JobSource):
    name, label, kind = "remotive", "Remotive", "api"
    terms_url, terms_checked_on = "https://github.com/remotive-com/remote-jobs-api", CHECKED
    attribution = "Link to the job on Remotive and name Remotive as the source; at most 4 reads a day"
    min_hours = 6  # "max. 4 times a day"
    api = "https://remotive.com/api/remote-jobs"

    def fetch(self, query: str = "") -> list[Posting]:
        data = self.fetcher.json(self.api, self.robots)
        return [Posting(self.name, "", str(j["id"]), j["url"], j["title"], (j.get("company_name") or "").strip() or None,
                        j.get("candidate_required_location"), True, j.get("publication_date"), html_to_text(j.get("description")))
                for j in data.get("jobs", [])]


class ArbeitnowSource(JobSource):
    name, label, kind = "arbeitnow", "Arbeitnow", "api"
    terms_url, terms_checked_on = "https://www.arbeitnow.com/terms", CHECKED
    attribution = "Link back to Arbeitnow.com; free for personal, non-commercial use"
    api = "https://www.arbeitnow.com/api/job-board-api?page={page}"
    pages = 3  # 900 jobs, newest first

    def fetch(self, query: str = "") -> list[Posting]:
        out = []
        for page in range(1, self.pages + 1):
            data = self.fetcher.json(self.api.format(page=page), self.robots)
            out += [Posting(self.name, "", j["slug"], j["url"], j["title"], j.get("company_name"), j.get("location"),
                            bool(j.get("remote")), _iso(j.get("created_at")), html_to_text(j.get("description")))
                    for j in data.get("data", [])]
            if not (data.get("links") or {}).get("next"):
                break
        return out


class RemoteOkSource(JobSource):
    name, label, kind = "remoteok", "Remote OK", "api"
    terms_url, terms_checked_on = "https://remoteok.com/api", CHECKED  # the terms are the feed's first item
    attribution = "Link to the job on Remote OK (a followed link) and name Remote OK as the source"
    api = "https://remoteok.com/api"

    def fetch(self, query: str = "") -> list[Posting]:
        data = self.fetcher.json(self.api, self.robots)
        return [Posting(self.name, "", str(j["id"]), j["url"], j["position"], j.get("company"), j.get("location"), True,
                        j.get("date"), html_to_text(j.get("description")))
                for j in data if isinstance(j, dict) and j.get("id") and j.get("position")]  # item 0 is the legal notice


class HimalayasSource(JobSource):
    name, label, kind = "himalayas", "Himalayas", "api"
    terms_url, terms_checked_on = "https://himalayas.app/docs/remote-jobs-api", CHECKED
    attribution = "Credit Himalayas with a link; apply through its link"
    takes_query = True
    api = "https://himalayas.app/jobs/api/search?"
    pages = 2  # 40 results per job title

    def fetch(self, query: str = "") -> list[Posting]:
        if not query:
            return []  # the whole feed is too large to read; a search needs a job title
        out = []
        for page in range(1, self.pages + 1):
            data = self.fetcher.json(self.api + urlencode({"q": query, "page": page}), self.robots)
            jobs = data.get("jobs", [])
            out += [Posting(self.name, "", j["guid"], j["applicationLink"], j["title"], j.get("companyName"),
                            ", ".join(j.get("locationRestrictions") or []) or "Anywhere", True, _iso(j.get("pubDate")),
                            html_to_text(j.get("description") or j.get("excerpt")))
                    for j in jobs]
            if len(jobs) < data.get("limit", 20):
                break
        return out


class JobicySource(JobSource):
    name, label, kind = "jobicy", "Jobicy", "api"
    terms_url, terms_checked_on = "https://jobicy.com/jobs-rss-feed", CHECKED
    attribution = "Credit Jobicy with a direct link; apply through the job's original URL"
    api = "https://jobicy.com/api/jobs?count=100"

    def fetch(self, query: str = "") -> list[Posting]:
        data = self.fetcher.json(self.api, self.robots)
        return [Posting(self.name, "", str(j["id"]), j["url"], j["jobTitle"], j.get("companyName"), j.get("jobGeo"), True,
                        j.get("pubDate"), html_to_text(j.get("jobDescription") or j.get("jobExcerpt")))
                for j in data.get("jobs", [])]


class JobTechSource(JobSource):
    """Sweden's public employment service's open ads (Platsbanken), mostly in Swedish, for jobs in Sweden."""
    name, label, kind = "jobtech", "JobTech (Arbetsförmedlingen)", "api"
    terms_url, terms_checked_on = "https://data.arbetsformedlingen.se/dataset/job-ads/", CHECKED
    attribution = "Open data from Arbetsförmedlingen (CC0); link to the ad on Platsbanken"
    takes_query = True
    api = "https://jobsearch.api.jobtechdev.se/search?"
    # its workplace model, in Swedish: remote, on site, hybrid
    remote = {"Distansarbete": True, "Arbete på plats": False, "Hybridarbete": False}

    def fetch(self, query: str = "") -> list[Posting]:
        if not query:
            return []  # 42,000 ads: a search needs a job title
        data = self.fetcher.json(self.api + urlencode({"q": query, "limit": 100, "sort": "pubdate-desc"}), self.robots)
        out = []
        for j in data.get("hits", []):
            a = j.get("workplace_address") or {}
            place = ", ".join(dict.fromkeys(x for x in (a.get("city") or a.get("municipality"), a.get("region"), a.get("country")) if x))
            out.append(Posting(self.name, "", str(j["id"]), j["webpage_url"], j["headline"], (j.get("employer") or {}).get("name"),
                               place or None, self.remote.get((j.get("workplace_model") or {}).get("label")),
                               j.get("publication_date"), (j.get("description") or {}).get("text") or ""))
        return out


class DubaiCareersSource(JobSource):
    """Dubai Government's jobs portal (its entities' openings, on Taleo), searched with the user's job
    titles. Its list gives the title, the date and who may apply; each new job is described from its
    page (the description and the hiring entity), one request each."""
    name, label, kind = "dubaicareers", "Dubai Careers", "api"
    terms_url, terms_checked_on = "https://dubaicareers.ae/en/Pages/TermsConditions.aspx", CHECKED
    attribution = "Dubai Government's jobs portal; link to the job on Dubai Careers"
    takes_query = True
    api = "https://jobs.dubaicareers.ae/careersection/rest/jobboard/searchjobs?lang=en&portal=40505100456"
    page = "https://jobs.dubaicareers.ae/careersection/dubaicareers/jobdetail.ftl?job={no}&lang=en"
    pages = 4  # 100 results per job title
    place = "Dubai, United Arab Emirates (UAE)"

    @staticmethod
    def _open_to(value: str) -> str:
        return "UAE nationals only" if value.strip() == "UAE Only" else value.strip()

    def fetch(self, query: str = "") -> list[Posting]:
        if not query:
            return []  # searched with a job title, like the other large boards
        out = []
        for page in range(1, self.pages + 1):
            body = {"multilineEnabled": False, "sortingSelection": {"sortBySelectionParam": "3", "ascendingSortingOrder": "false"},
                    "fieldData": {"fields": {"KEYWORD": query, "LOCATION": ""}, "valid": True},
                    "filterSelectionParam": {"searchFilterSelections": []},
                    "advancedSearchFiltersSelectionParam": {"searchFilterSelections": []}, "pageNo": page}
            data = self.fetcher.json(self.api, self.robots, body, {"tz": "GMT+04:00"})  # its time zone, or HTTP 500
            jobs = data.get("requisitionList") or []
            for j in jobs:
                col = j.get("column") or []
                day, month, year = (col[1].split("/") + ["", "", ""])[:3] if len(col) > 1 else ("", "", "")
                out.append(Posting(self.name, "", str(j["jobId"]), self.page.format(no=j["contestNo"]), col[0] if col else "",
                                   None, self.place, None, f"{year}-{month}-{day}" if year else None,
                                   f"Open to: {self._open_to(col[2])}" if len(col) > 2 else ""))
            if len(jobs) < (data.get("pagingData") or {}).get("pageSize", 25):
                break
        return [p for p in out if p.title]

    def describe(self, posting: Posting) -> Posting:
        """ponytail: Taleo keeps the page's data in one field split by "!|!": the description parts
        start with "!*!", and the hiring entity is the third value after them; re-check if it moves."""
        markup = self.fetcher.get(posting.url, self.robots).decode("utf-8", "replace")
        m = re.search(r'id="initialHistory"[^>]*value="([^"]*)"', markup)
        if not m:
            return posting
        parts = html.unescape(m.group(1)).split("!|!")
        at = [i for i, p in enumerate(parts) if p.startswith("!*!")]
        if not at:
            return posting
        text = "\n\n".join(dict.fromkeys(html_to_text(unquote(parts[i][3:]).replace("\\:", ":")) for i in at))
        entity = unquote(parts[at[-1] + 3]).strip() if len(parts) > at[-1] + 3 else ""
        return replace(posting, company=entity or posting.company, description=f"{posting.description}\n\n{text}".strip())


class GulfJobsSource(JobSource):
    """GulfJobs' own XML job feeds, one per Gulf country (advertised as "Job XML Feeds" in its
    footer; robots.txt empty; no clause on automated access in its terms). Mostly trade and small
    business jobs."""
    name, label, kind = "gulfjobs", "GulfJobs", "api"
    terms_url, terms_checked_on = "https://www.gulfjobs.com/terms-of-use", "2026-12-09"
    attribution = "Link to the job on GulfJobs"
    api = "https://www.gulfjobs.com/jobfeeds-{country}"
    countries = ("uae", "saudi-arabia", "qatar", "oman", "kuwait", "bahrain")  # the app's place filter keeps the user's
    min_hours = 12

    def fetch(self, query: str = "") -> list[Posting]:
        out = []
        for country in self.countries:
            root = ET.fromstring(self.fetcher.get(self.api.format(country=country), self.robots))
            for i in root.findall(".//{*}item"):
                text = lambda tag: (i.findtext(f"{{*}}{tag}") or "").strip() or None  # noqa: E731
                link = (i.find("{*}link").attrib.get("href") if i.find("{*}link") is not None else "").split("?")[0]
                no = re.search(r"-(\d+)$", link)
                where = ", ".join(x for x in (text("city"), text("country")) if x)
                out.append(Posting(self.name, "", no.group(1) if no else link, link, text("title") or "", None,
                                   where or None, None, text("posted_date"), html_to_text(text("description"))))
        return [p for p in out if p.url.startswith("https://") and p.title]


class MichaelPageSource(JobSource):
    """Michael Page's UAE listings (a recruiter: the employer is not named). Its terms ask for
    personal use and forbid storing copies of protected material without permission; robots.txt
    allows the listings and job pages. Each new job is described from its page's JobPosting data,
    one request each."""
    name, label, kind = "michaelpage", "Michael Page UAE", "api"
    terms_url, terms_checked_on = "https://www.michaelpage.ae/terms-and-conditions", "2026-12-09"
    attribution = "For personal use, as Michael Page's terms ask; link to the job on michaelpage.ae"
    site = "https://www.michaelpage.ae"
    api = site + "/jobs/united-arab-emirates?page={page}"
    pages = 12  # 30 a page; about 260 open
    min_hours = 12  # ponytail: twice a day, gently; personal use

    def fetch(self, query: str = "") -> list[Posting]:
        out = []
        for page in range(self.pages):
            markup = self.fetcher.get(self.api.format(page=page), self.robots).decode("utf-8", "replace")
            tiles = markup.split('class="views-row"')[1:]
            for tile in tiles:
                link = re.search(r'<h3><a href="(/job-detail/[^"]+)"[^>]*>(.*?)</a>', tile, re.S)
                if not link:
                    continue
                place = re.search(r'class="job-location">(?:<i[^>]*></i>)?\s*([^<]+)', tile)
                summary = re.search(r'class="job-summary">(.*?)</div></div>', tile, re.S)
                ref = link.group(1).rsplit("/", 1)[-1]
                out.append(Posting(self.name, "", ref, self.site + link.group(1), html_to_text(link.group(2)), None,
                                   html.unescape(place.group(1)).strip() if place else None, None, None,
                                   html_to_text(summary.group(1)) if summary else ""))
            if len(tiles) < 30:
                break
        return out

    def describe(self, posting: Posting) -> Posting:
        markup = self.fetcher.get(posting.url, self.robots).decode("utf-8", "replace")
        for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', markup, re.S):
            try:
                data = json.loads(m.group(1), strict=False)  # its descriptions hold raw line breaks
            except ValueError:
                continue
            job = next((d for d in (data if isinstance(data, list) else data.get("@graph", [data]))
                        if isinstance(d, dict) and d.get("@type") == "JobPosting"), None)
            if job:
                return replace(posting, posted_at=job.get("datePosted") or posting.posted_at,
                               description=html_to_text(job.get("description")) or posting.description)
        return posting


class WeWorkRemotelySource(JobSource):
    """We Work Remotely's RSS feed: "Anyone can use the feed, all we ask is that you attribute the
    links back to We Work Remotely." Its region says who may apply ("Anywhere in the World")."""
    name, label, kind = "weworkremotely", "We Work Remotely", "api"
    terms_url, terms_checked_on = "https://weworkremotely.com/remote-job-rss-feed", "2026-12-09"
    attribution = "Link back to the job on We Work Remotely, as its feed asks"
    api = "https://weworkremotely.com/remote-jobs.rss"
    min_hours = 6  # the feed's ttl is an hour

    def fetch(self, query: str = "") -> list[Posting]:
        out = []
        for i in ET.fromstring(self.fetcher.get(self.api, self.robots)).iter("item"):
            company, _, title = (i.findtext("title") or "").partition(": ")
            url = (i.findtext("guid") or i.findtext("link") or "").split("?")[0]
            out.append(Posting(self.name, "", url, url, title.strip() or company.strip(), company.strip() if title else None,
                               (i.findtext("region") or "").strip() or None, True, _rfc822(i.findtext("pubDate")),
                               html_to_text(i.findtext("description"))))
        return [p for p in out if p.url.startswith("https://") and p.title]


class WorkingNomadsSource(JobSource):
    """Working Nomads' open jobs API (linked from its footer; robots.txt allows all; its terms only
    forbid reselling the service)."""
    name, label, kind = "workingnomads", "Working Nomads", "api"
    terms_url, terms_checked_on = "https://www.workingnomads.com/terms-and-conditions", "2026-12-09"
    attribution = "Link to the job on Working Nomads"
    api = "https://www.workingnomads.com/api/exposed_jobs/"

    def fetch(self, query: str = "") -> list[Posting]:
        return [Posting(self.name, "", j["url"], j["url"], j["title"], j.get("company_name"), j.get("location"), True,
                        j.get("pub_date"), html_to_text(j.get("description")))
                for j in self.fetcher.json(self.api, self.robots) if j.get("url") and j.get("title")]


BOARDS = (RemotiveSource, ArbeitnowSource, RemoteOkSource, HimalayasSource, JobicySource, JobTechSource, DubaiCareersSource,
          GulfJobsSource, MichaelPageSource, WeWorkRemotelySource, WorkingNomadsSource)

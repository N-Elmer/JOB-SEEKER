"""Public job boards with a keyless feed whose terms allow this use: a personal assistant that reads
the feed a few times a day and shows the jobs to its one user, with the credit and link each board
asks for (terms checked 2026-12-05; their notices are quoted in the attribution). A board is read as
its recent feed, filtered by the app (D4); Himalayas and JobTech, too large to read whole, are
searched with the user's job titles (`query`)."""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlencode

from src.agent.tools.sources.job_source import JobSource, Posting, html_to_text

CHECKED = "2026-12-05"


def _iso(seconds) -> str | None:
    return datetime.fromtimestamp(int(seconds), timezone.utc).isoformat() if seconds else None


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


BOARDS = (RemotiveSource, ArbeitnowSource, RemoteOkSource, HimalayasSource, JobicySource, JobTechSource)

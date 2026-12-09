"""Job intake (D4): every posting a source gives becomes a job once. Each new job is normalised and
fingerprinted (`Job`), skipped when already stored (same fingerprint, or the same address), then
prefiltered in plain code before any agent sees it:

1. Place: the job is where one of the user's active searches looks (`Search.fits_place`).
2. Near-duplicate: the same company, the same place (or no place on one side), an almost
   identical title and a close embedding to a job stored before it (the same job on a company site
   and a job board). The same job in another city or country is another posting: the user may want
   the one where they are, so it is kept.
3. Relevance: words of the user's job titles or keywords in the job, or an embedding close enough to
   the CV or a search (S8). Words alone never filter a job out while the embedding can speak for it
   (a posting in another language has none of the user's words).

Filtered jobs are kept with their reason, so the user can see why. When the searches change (remote
turned on, a place added), `recheck_places` gives jobs filtered out for their place steps 2 and 3. While Ollama is not running,
step 2 is skipped (the fingerprint still finds exact repeats), step 3 uses words only, and the
summary says so."""

from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher

from src.agent.LLM.ollama_client import OllamaError
from src.agent.tools.sources.fetcher import FetchError
from src.agent.tools.sources.job_source import JobSource, Posting
from src.agent.tools.vector_store import VectorStore
from src.database.job_repository import JobRepository
from src.database.profile_repository import ProfileRepository
from src.database.source_repository import SourceRepository
from src.model.company import Company
from src.model.job import Job, norm_company, norm_place, norm_title

# ponytail: bars measured on S8's invented postings with embeddinggemma (good 0.50+, partial 0.38 to
# 0.55, poor 0.16 to 0.47; one job against its own shortened copy 0.87 to 0.97, two different jobs up
# to 0.905); tune on the user's own jobs once D6 has gathered some. Live on six job boards, a title
# bar of 0.8 without the place took "Front End" for "Back End" and one job per country for one
FLOOR = 0.35  # relevance: below this, and none of the user's words, the job is filtered out
DUPLICATE = 0.88  # near-duplicate: this close, at the same company, with a title this alike
TITLE_ALIKE = 0.9
CV_CHARS = 6000  # what of the CV the embedding query gets (the model reads about 2,000 tokens)

PLACE, OFF_TOPIC, SAME = "not in your search locations", "far from your CV and searches", "the same job as #{}"


class JobIntake:
    def __init__(self, jobs: JobRepository, vectors: VectorStore, profiles: ProfileRepository, register: SourceRepository,
                 sources: dict[str, JobSource] | None = None):
        """`sources` by name: a new job from a source with a short list is described by it first."""
        self.jobs, self.vectors, self.profiles, self.register = jobs, vectors, profiles, register
        self.sources = sources or {}

    def ingest(self, postings: list[Posting], company: Company | None = None) -> dict:
        """Store the new ones and prefilter them. Returns {"seen", "new", "kept", "filtered":
        {"place" | "duplicate" | "off_topic": n}, "similarity": bool}; the jobs it kept are `discovered`, best first."""
        searches = [s for s in self.profiles.searches() if s.active]
        new: list[Job] = []
        made = lambda p: Job.from_posting(p, self.register.id_of(p.source), company.id if company else None,  # noqa: E731
                                          company.name if company else None)
        for p in postings:
            own_url = p.url != p.board
            if self.jobs.known(made(p), own_url):
                continue
            if p.source in self.sources:
                try:
                    p = self.sources[p.source].describe(p)  # once: next time its address finds it
                except FetchError:
                    pass  # ponytail: kept without its details; the match role sees a short job
            job = made(p)
            if not self.jobs.known(job, own_url):
                new.append(self.jobs.add(job))
        if searches:
            for j in new:
                if not any(s.fits_place(j.location, j.remote) for s in searches):
                    j.filter_out(PLACE)
        kept = [j for j in new if j.state == "discovered"]
        similarity = True
        try:
            self._embed_and_score(kept, searches)
        except OllamaError:
            similarity = False
        self._off_topic(kept, searches)
        self.jobs.save(new)
        reasons = Counter("duplicate" if j.duplicate_of else {PLACE: "place", OFF_TOPIC: "off_topic"}[j.filter_reason]
                          for j in new if j.filter_reason)
        return {"seen": len(postings), "new": len(new), "kept": sum(j.state == "discovered" for j in new),
                "filtered": dict(reasons), "similarity": similarity}

    def recheck_places(self) -> int:
        """Jobs filtered out for their place that the active searches now take go through steps 2 and 3
        again. ponytail: a scan of every such job each round, cheap in SQLite; on change if it ever is not."""
        searches = [s for s in self.profiles.searches() if s.active]
        back = [j for j in self.jobs.filtered_for(PLACE) if searches and any(s.fits_place(j.location, j.remote) for s in searches)]
        if not back:
            return 0
        for j in back:
            j.filter_back()
        try:
            self._embed_and_score(back, searches)
        except OllamaError:
            pass
        self._off_topic(back, searches)
        self.jobs.save(back)
        return sum(j.state == "discovered" for j in back)

    def _off_topic(self, kept: list[Job], searches) -> None:
        for j in kept:
            if j.state == "discovered" and searches and (j.prefilter_score is None or j.prefilter_score < FLOOR) \
                    and not any(s.fits_words(j.title, j.description_text) for s in searches):
                j.filter_out(OFF_TOPIC)

    def _embed_and_score(self, kept: list[Job], searches) -> None:
        if not kept:
            return
        self.vectors.add("job", {str(j.id): j.text() for j in kept})
        for j in kept:
            if dup := self._duplicate(j):
                j.filter_out(SAME.format(dup), duplicate_of=dup)
                self.vectors.remove("job", str(j.id))
        cv = "\n".join(p["text"] for p in self.profiles.cv()["paragraphs"])[:CV_CHARS]
        queries = [q for q in [cv, *(f"{', '.join(s.titles)}. {', '.join(s.keywords)}" for s in searches)] if q.strip()]
        rest = [j for j in kept if j.state == "discovered"]
        if queries and rest:
            scores = self.vectors.score("job", [str(j.id) for j in rest], queries)
            for j in rest:
                j.prefilter_score = scores.get(str(j.id))

    def _duplicate(self, job: Job) -> int | None:
        """An earlier job that is this one: the same company and place, an alike title, a close embedding."""
        close = [(int(ref), s) for ref, s in self.vectors.similar("job", str(job.id), k=5) if s >= DUPLICATE and int(ref) < job.id]
        for other in self.jobs.get([ref for ref, _ in close]):
            places = norm_place(other.location), norm_place(job.location)
            if norm_company(other.company) == norm_company(job.company) and (places[0] == places[1] or not all(places)) \
                    and SequenceMatcher(None, norm_title(other.title), norm_title(job.title)).ratio() >= TITLE_ALIKE:
                return other.id
        return None

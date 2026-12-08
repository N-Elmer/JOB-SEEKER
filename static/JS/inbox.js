// The Inbox: the jobs found (scored ones first, best first), each credited to its source, and the
// search rounds: Search now, the last round's reads, the next one.
import { ApiClient, button, el, link, list, when } from "./common.js";

class InboxPage {
  constructor(api) {
    this.api = api;
    this.state = "scored";
    this.search = null;
    this.button = document.getElementById("search-button");
    this.button.addEventListener("click", () => this.searchNow());
    for (const tab of document.querySelectorAll(".tabs button")) {
      tab.addEventListener("click", () => {
        this.state = tab.dataset.state;
        document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-pressed", String(b === tab)));
        this.loadJobs();
      });
    }
    // a match batch's end: its verdicts are stored before the end is announced
    new EventSource("/api/runs/stream").onmessage = (msg) => {
      if (JSON.parse(msg.data).kind === "end") this.loadJobs();
    };
  }

  note(text) {
    document.getElementById("note").textContent = text;
  }

  async load() {
    await Promise.all([this.loadSearch(), this.loadJobs()]);
  }

  async searchNow() {
    this.button.disabled = true;
    try {
      await this.api.post("/api/search");
    } catch (err) {
      this.note(err.message);
    }
    await this.loadSearch();
  }

  async loadSearch() {
    try {
      this.search = await this.api.get("/api/search");
    } catch (err) {
      document.getElementById("search-state").textContent = err.message;
      return;
    }
    const s = this.search;
    this.button.disabled = s.running;
    const parts = [];
    if (s.running) parts.push(`Searching… ${s.reads.length} read so far.`);
    else if (s.finished) {
      const m = s.matched;
      parts.push(`Last search ${when(s.finished)}:`, `${s.reads.reduce((n, r) => n + (r.kept || 0), 0)} new jobs kept`
                 + (m ? `, ${m.scored} matches, ${m.archived} below your bar.` : "."));
      if (m && m.stopped && !/no new jobs/.test(m.stopped)) parts.push(`Scoring stopped: ${m.stopped}.`);
    }
    if (s.note) parts.push(s.note + ".");
    if (s.error) parts.push(`Failed: ${s.error}.`);
    if (!s.running) parts.push(s.held ? `Background searches wait: ${s.held}.` : `Next search ${when(s.next)}.`);
    const state = document.getElementById("search-state");
    state.textContent = parts.join(" ");
    state.className = s.error ? "bad" : "muted";
    const reads = document.getElementById("reads");
    reads.hidden = !s.reads.length;
    reads.querySelector("ul").replaceChildren(...s.reads.map((r) => el("li", `${r.what}: ` + (
      r.error ? `failed (${r.error})` : r.skipped ? `skipped, ${r.skipped}`
        : r.run ? "the agent reads the page; its jobs are scored next time"
          : `${r.seen} seen, ${r.new} new, ${r.kept} kept`))));
    if (s.running) setTimeout(() => this.loadSearch().then(() => this.search.running || this.loadJobs()), 3000);
  }

  async loadJobs() {
    let data;
    try {
      data = await this.api.get(`/api/jobs?state=${this.state}&limit=300`);
    } catch (err) {
      this.note(err.message);
      return;
    }
    const jobs = data.jobs;
    if (jobs.every((j) => j.match)) jobs.sort((a, b) => b.match.score - a.match.score);
    this.tailoring = data.tailoring;
    for (const b of document.querySelectorAll(".tabs button")) {
      b.textContent = `${b.textContent.replace(/ \(\d+\)$/, "")} (${data.counts[b.dataset.state] || 0})`;
    }
    this.note(jobs.length ? "" : {
      scored: "No matches yet. Jobs found are scored a few at a time; Search now starts a round.",
      tailored: "No suggestions waiting. The best matches get some after each search, or ask on a match.",
      ready_for_review: "Nothing made yet: tick the suggestions you want on a job's Review page, then make its CV and letter.",
      snoozed: "No jobs snoozed.", rejected: "No jobs rejected.",
      ready_to_fill: "Nothing approved yet: approve a job on its Review page.",
      discovered: "No jobs waiting to be scored.", archived: "No jobs below your bar.",
      filtered_out: "No jobs filtered out."}[this.state]);
    document.getElementById("jobs").replaceChildren(...jobs.map((j) => this.card(j)));
  }

  tailorButton(j) {
    const busy = this.tailoring && this.tailoring.job !== null;
    const b = button(busy && this.tailoring.job === j.id ? "Working…" : "Suggest CV and letter changes", () =>
      this.act(b, () => this.api.post(`/api/jobs/${j.id}/tailor`),
               "The tailor agent is reading the job. Its suggestions and questions appear under Suggestions to review."));
    b.disabled = busy;
    const row = el("div", "", "row");
    row.append(b);
    const last = this.tailoring && this.tailoring.last;
    if (last && last.job === j.id && last.error) row.append(el("span", `Last try failed: ${last.error}`, "bad"));
    return row;
  }

  async act(b, work, done) {
    b.disabled = true;
    try {
      await work();
      this.note(done);
    } catch (err) {
      this.note(err.message);
    }
    this.loadJobs();
  }

  // T3: decisions on a job are taken on its Review page; the card says what waits there
  reviewLink(j) {
    const t = j.tailoring, p = el("p");
    const a = el("a", "Review");
    a.href = `/review?job=${j.id}`;
    const flagged = t && t.accepted ? t.suggestions.filter((s) => t.accepted.includes(s.n) && s.flags.length
      && !t.confirmed.includes(s.n)).length : 0;
    const what = j.state === "snoozed" ? `Back for review ${when(j.snooze_until)}.`
      : j.state === "ready_to_fill" ? "Approved: ready to fill."
      : j.state === "rejected" ? "Rejected."
        : t && t.accepted === null ? `${t.suggestions.length} suggested changes and ${t.questions.length} questions wait for you.`
          : t ? `CV and letter made with ${t.accepted.length} of your changes${flagged ? `; ${flagged} to confirm` : ""}.` : "";
    p.append(a, what ? ` ${what}` : "");
    return p;
  }

  card(j) {
    const li = el("li");
    const head = el("div", "", "row");
    const title = el("h3");
    title.append(link(j.title, j.url));
    head.append(title);
    if (j.match) head.append(el("span", String(j.match.score), "score"));
    const where = [j.company, j.location, j.remote ? "remote" : ""].filter(Boolean).join(" · ");
    li.append(head, el("p", where, "muted"));
    if (j.match) {
      if (j.match.reasons.length) li.append(list(j.match.reasons));
      if (j.match.gaps.length) li.append(el("p", "Gaps:", "muted"), list(j.match.gaps));
      if (j.match.flags.length) li.append(list(j.match.flags.map((f) => `${f.kind}: ${f.why}`), "flag"));
    }
    if (j.filter_reason) li.append(el("p", `Filtered out: ${j.filter_reason}.`, "muted"));
    if (j.state === "scored") li.append(this.tailorButton(j));
    if (j.tailoring || ["scored", "snoozed", "rejected", "ready_to_fill"].includes(j.state)) li.append(this.reviewLink(j));
    // contract 4: each job is credited to the source it came from, with a link to the job there
    const credit = el("p", "", "muted");
    if (j.source) {
      credit.append("Found on ", link(j.source.label || j.source.name, j.url), `, ${when(j.first_seen)}`);
      if (j.source.attribution) credit.title = j.source.attribution;
    } else credit.append(`Found ${when(j.first_seen)}`);
    li.append(credit);
    return li;
  }
}

new InboxPage(new ApiClient()).load();

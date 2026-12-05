// The Inbox: the jobs found (scored ones first, best first), each credited to its source, and the
// search rounds: Search now, the last round's reads, the next one.
import { ApiClient, el } from "./common.js";

const WHEN = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function link(text, url) {
  const a = el("a", text);
  if (/^https?:\/\//.test(url || "")) Object.assign(a, { href: url, target: "_blank", rel: "noopener noreferrer" });
  return a;
}

function button(text, onClick) {
  const b = el("button", text);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

function when(stamp) {
  return stamp ? WHEN.format(new Date(stamp)) : "";
}

function list(items, className = "") {
  const ul = el("ul", "", className);
  ul.append(...items.map((t) => el("li", t)));
  return ul;
}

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
      ready_for_review: "Nothing made yet: tick the suggestions you want on a job, then make its CV and letter.",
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

  // T2: the agent's suggestions, each accepted by the user or not; its questions; the files made
  // with the accepted ones only. The full review page is T3.
  tailored(j) {
    const t = j.tailoring;
    const out = [];
    if (t.note) out.push(el("p", t.note, "muted"));
    if (t.questions.length) out.push(this.questions(j, t));
    const box = el("details");
    box.open = t.accepted === null;
    box.append(el("summary", `Suggestions to review (${t.suggestions.length})`));
    const picks = t.suggestions.map((s) => {
      const label = el("label", "", "suggestion");
      const tick = Object.assign(el("input"), { type: "checkbox", checked: (t.accepted || []).includes(s.n) });
      tick.dataset.n = s.n;
      const text = el("div");
      text.append(el("strong", `${s.doc === "cv" ? "CV" : "Letter"} ${s.id}: `), el("del", s.before), el("br"),
                  el("ins", s.after), el("br"), el("span", s.why, "muted"));
      if (s.flags.length) text.append(el("br"), el("span", `Not in your CV: ${s.flags.map((f) => `${f.term} (${f.kind})`)
        .join(", ")}. Accept only if it is true.`, "flag"));
      label.append(tick, text);
      return label;
    });
    box.append(...picks);
    const row = el("div", "", "row");
    const all = button("Tick all", () => picks.forEach((p) => { p.querySelector("input").checked = true; }));
    const make = button(t.accepted === null ? "Make CV and letter with the ticked changes" : "Make them again", () =>
      this.act(make, async () => {
        this.note("Making your CV and letter…");
        const r = await this.api.post(`/api/jobs/${j.id}/build`, {
          accept: picks.filter((p) => p.querySelector("input").checked).map((p) => Number(p.querySelector("input").dataset.n)) });
        if (r.fit.length) throw new Error(`Made, but it does not fit: ${r.fit.join("; ")}. Untick the longest changes and make them again.`);
      }, "Made with the changes you ticked, and nothing else."));
    row.append(all, make);
    box.append(row);
    if (t.refused.length) box.append(el("p", `Left out by the app: ${t.refused.join("; ")}.`, "muted"));
    out.push(box);
    if (t.accepted !== null) {
      const files = el("p");
      const file = (name, text) => link(text, `/api/jobs/${j.id}/files/${name}`);
      files.append(`Made with ${t.accepted.length} of your ticked changes: CV `, file("cv.pdf", "PDF"), " · ",
                   file("cv.docx", "Word"), "; letter ", file("letter.pdf", "PDF"), " · ", file("letter.docx", "Word"));
      out.push(files);
      if (t.fit.length) out.push(el("p", `Does not fit: ${t.fit.join("; ")}.`, "flag"));
    }
    return out;
  }

  questions(j, t) {
    const form = el("div", "", "questions");
    form.append(el("p", "The agent asks before it suggests more (answer what you like):"));
    const boxes = t.questions.map((q) => {
      const label = el("label", q.question);
      const box = Object.assign(el("textarea"), { rows: 2, maxLength: 2000 });
      box.dataset.question = q.question;
      label.append(el("span", ` (${q.why})`, "muted"), box);
      form.append(label);
      return box;
    });
    const send = button("Send answers and ask again", () => this.act(send, () => this.api.post(`/api/jobs/${j.id}/answers`, {
      answers: boxes.filter((b) => b.value.trim()).map((b) => ({ question: b.dataset.question, answer: b.value.trim() })) }),
    "The agent is reading your answers; new suggestions follow."));
    form.append(send);
    return form;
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
    if (j.tailoring) li.append(...this.tailored(j));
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

// The Review page (T3): one job, the changes to the CV and letter (ticked and worded by the user),
// the PDFs, what to check (match, flagged changes, fit, the answers a form may use), and the
// user's decision: approve (T4), snooze or reject.
import { ApiClient, button, el, link, list, when } from "./common.js";

const DAYS = [[1, "a day"], [3, "3 days"], [7, "a week"], [14, "2 weeks"]];
const STATE = {
  scored: "A match: no changes suggested yet.",
  tailored: "Suggestions are waiting: tick the changes you want, reword any of them, then make your CV and letter.",
  ready_for_review: "Your CV and letter are made. Check them, then decide.",
  ready_to_fill: "Approved: the form may be filled with these files and your approved answers. Filling arrives with Phase 4.",
  rejected: "You rejected this job.",
};
const DOC = (s) => (s.doc === "cv" ? "CV" : "Letter");

function fileLink(text, url, download = false) {
  const a = el("a", text);
  a.href = url;
  if (download) a.download = "";
  else a.target = "_blank";
  return a;
}

class ReviewPage {
  constructor(api) {
    this.api = api;
    this.id = Number(new URLSearchParams(location.search).get("job"));
    this.tab = "changes";
    for (const b of document.querySelectorAll(".tabs button")) {
      b.addEventListener("click", () => {
        this.tab = b.dataset.tab;
        this.showDocs();
      });
    }
    // the tailor agent's round ends: its suggestions are stored before the end is announced
    new EventSource("/api/runs/stream").onmessage = (msg) => {
      if (JSON.parse(msg.data).kind === "end") this.load();
    };
  }

  note(text) {
    document.getElementById("note").textContent = text;
  }

  async load() {
    if (!this.id) return this.note("No job given: open one from the Inbox.");
    try {
      [this.job, this.profile] = await Promise.all([this.api.get(`/api/jobs/${this.id}`), this.api.get("/api/profile")]);
    } catch (err) {
      return this.note(err.message);
    }
    this.showHead();
    this.showDecide();
    this.showPosting();
    this.showCheck();
    this.showDocs();
  }

  async act(b, work, done) {
    b.disabled = true;
    try {
      await work();
      this.note(done);
    } catch (err) {
      this.note(err.message);
    }
    this.load();
  }

  showHead() {
    const j = this.job, title = el("h1"), line = el("p", "", "muted");
    title.append(link(j.title, j.url));
    line.append([j.company, j.location, j.remote ? "remote" : "", j.match ? `score ${j.match.score}` : ""]
      .filter(Boolean).join(" · "), " · ");
    // contract 4: credited to the source it came from
    if (j.source) {
      line.append("found on ", link(j.source.label || j.source.name, j.url), `, ${when(j.first_seen)}`);
      if (j.source.attribution) line.title = j.source.attribution;
    } else line.append(`found ${when(j.first_seen)}`);
    document.getElementById("head").replaceChildren(title, line);
    document.title = `${j.title} · Review · Job Seeker`;
  }

  showDecide() {
    const j = this.job, t = j.tailoring, parts = [];
    const state = el("p", j.state === "snoozed" ? `Snoozed until ${when(j.snooze_until)}.`
      : STATE[j.state] || `This job is ${j.state.replaceAll("_", " ")}.`);
    const last = j.decisions.at(-1);
    if (j.state === "rejected" && last && last.reason) state.append(` Your reason: ${last.reason}.`);
    if (j.tailor.job === j.id) state.append(" The tailor agent is working on it now…");
    parts.push(state);
    if (j.state === "ready_to_fill" && j.approval) {
      parts.push(el("p", `You approved it ${when(j.approval.approved_at)}. Making the files again, unticking a change `
        + "under To check, or changing an approved answer on the Profile page cancels the approval.", "muted"));
    }
    if (j.state === "ready_for_review") {
      const left = t.unconfirmed.length;
      parts.push(el("p", left ? `${left} change${left > 1 ? "s say" : " says"} something your CV does not: confirm or `
        + "remove each under To check before you approve." : "Approve when the CV, the letter and the answers a form "
        + "may use are right: the approval holds for exactly these.", left ? "flag" : "muted"));
      const approve = button("Approve", () => this.act(approve, () => this.api.post(`/api/jobs/${j.id}/approve`),
        "Approved. It is ready to fill."));
      approve.disabled = left > 0;
      const go = el("div", "", "row");
      go.append(approve);
      parts.push(go);
      const days = el("select");
      days.setAttribute("aria-label", "Snooze for");
      days.append(...DAYS.map(([d, text]) => new Option(text, d)));
      const snooze = button("Snooze", () => this.act(snooze, () => this.api.post(`/api/jobs/${j.id}/snooze`,
        { days: Number(days.value) }), "Snoozed. It comes back for review then, with a notification."));
      const row = el("div", "", "row");
      row.append(snooze, "for", days);
      parts.push(row);
    }
    if (["scored", "tailored", "ready_for_review", "snoozed", "ready_to_fill"].includes(j.state)) {
      const reason = Object.assign(el("input"), { type: "text", maxLength: 500, placeholder: "Why not? (helps later searches)" });
      reason.setAttribute("list", "reasons");
      reason.setAttribute("aria-label", "Why you reject this job");
      const reject = button("Reject", () => this.act(reject, () => this.api.post(`/api/jobs/${j.id}/reject`,
        { reason: reason.value }), "Rejected. It is not put forward again."));
      const row = el("div", "", "row");
      row.append(reason, reject);
      parts.push(row);
    }
    document.getElementById("decide").replaceChildren(...parts);
  }

  showPosting() {
    const j = this.job, original = el("p");
    original.append(link("Open the original posting", j.url));
    document.getElementById("posting").replaceChildren(
      original, el("div", j.description_text || "The source gave no description.", "description"));
  }

  showCheck() {
    const j = this.job, t = j.tailoring, out = [];
    if (j.match) {
      if (j.match.reasons.length) out.push(el("h3", "Why it matches"), list(j.match.reasons));
      if (j.match.gaps.length) out.push(el("h3", "Your gaps"), list(j.match.gaps));
      if (j.match.flags.length) out.push(el("h3", "Warnings"), list(j.match.flags.map((f) => `${f.kind}: ${f.why}`), "flag"));
    }
    if (t && t.accepted !== null) out.push(...this.flagged());
    if (t && t.fit.length) out.push(el("h3", "Does not fit its pages"), list(t.fit, "flag"));
    out.push(...this.answers());
    document.getElementById("check").replaceChildren(...out);
  }

  // contract 3: a change that says something the CV does not blocks approval until the user confirms it
  flagged() {
    const j = this.job, t = j.tailoring;
    const flagged = t.suggestions.filter((s) => t.accepted.includes(s.n) && s.flags.length);
    const out = [el("h3", "Changes that say something new")];
    if (!flagged.length) return [...out, el("p", "None: the changes you chose say only what your CV says.", "muted")];
    const ticks = flagged.map((s) => {
      const label = el("label", "", "suggestion");
      const tick = Object.assign(el("input"), { type: "checkbox", checked: t.confirmed.includes(s.n) });
      tick.dataset.n = s.n;
      const text = el("div");
      text.append(el("strong", `${DOC(s)}: `), s.after, el("br"), el("span",
        `New: ${s.flags.map((f) => `${f.term} (${f.kind})`).join(", ")}. Tick only if it is true.`, "flag"));
      label.append(tick, text);
      return tick;
    });
    const save = button("Save what is true", () => this.act(save, () => this.api.post(`/api/jobs/${j.id}/confirm`,
      { confirm: ticks.filter((i) => i.checked).map((i) => Number(i.dataset.n)) }), "Saved."));
    save.disabled = !["ready_for_review", "ready_to_fill"].includes(j.state);
    return [...out, el("p", "Not true? Untick it under Changes, or reword it, and make the files again.", "muted"),
            ...ticks.map((i) => i.parentNode), save];
  }

  answers() {
    const all = this.profile.answers || [], usable = all.filter((a) => a.usable);
    const out = [el("h3", "Answers a form may use")];
    if (usable.length) {
      const dl = el("dl");
      for (const a of usable) dl.append(el("dt", a.question), el("dd", a.answer));
      out.push(dl);
    } else out.push(el("p", "None approved yet.", "muted"));
    const more = el("p", "", "muted");
    more.append(all.length > usable.length ? `${all.length - usable.length} more wait for your approval on the `
      : "Add or change them on the ", fileLink("Profile page", "/profile"),
                ". A form question with no approved answer is asked to you, never guessed.");
    return [...out, more];
  }

  showDocs() {
    const j = this.job, t = j.tailoring, box = document.getElementById("docs");
    for (const b of document.querySelectorAll(".tabs button")) {
      b.setAttribute("aria-pressed", String(b.dataset.tab === this.tab));
      b.disabled = b.dataset.tab !== "changes" && !(t && t.files.includes(b.dataset.tab));
    }
    if (!t) {
      box.replaceChildren(el("p", "No changes suggested yet.", "muted"));
      if (j.state === "scored") box.append(this.suggestButton());
      return;
    }
    if (this.tab === "changes" || !t.files.includes(this.tab)) {
      box.replaceChildren(...this.changes());
      return;
    }
    const url = `/api/jobs/${j.id}/files/${this.tab}?v=${t.content_hash.slice(0, 12)}`;  // a new build is not cached
    const frame = Object.assign(el("iframe"), { src: url, title: this.tab === "cv.pdf" ? "Your CV" : "Your letter" });
    const links = el("p", "", "muted");
    const word = this.tab.replace(".pdf", ".docx");
    links.append(fileLink("Open the PDF", url), " · ");
    if (t.files.includes(word)) links.append(fileLink("Download the Word file", `/api/jobs/${j.id}/files/${word}`, true));
    box.replaceChildren(links, frame);
  }

  suggestButton() {
    const j = this.job;
    const b = button("Suggest CV and letter changes", () => this.act(b, () => this.api.post(`/api/jobs/${j.id}/tailor`),
      "The tailor agent is reading the job; its suggestions and questions appear here."));
    b.disabled = Boolean(j.tailor.job);
    return b;
  }

  // T2's suggestions: none ticked until the user ticks them; each one's wording is the user's to change
  changes() {
    const j = this.job, t = j.tailoring, out = [];
    const open = ["tailored", "ready_for_review", "ready_to_fill"].includes(j.state);
    if (t.note) out.push(el("p", t.note, "muted"));
    if (t.questions.length && open) out.push(this.questions());
    const picks = t.suggestions.map((s) => {
      const row = el("div", "", "suggestion");
      const tick = Object.assign(el("input"), { type: "checkbox", checked: (t.accepted || []).includes(s.n), disabled: !open });
      tick.setAttribute("aria-label", `Use this change to the ${DOC(s)}`);
      const words = Object.assign(el("textarea"), { value: s.after, rows: Math.min(6, Math.ceil(s.after.length / 60) + 1),
                                                    maxLength: 2000, disabled: !open });
      words.setAttribute("aria-label", `New wording for ${DOC(s)} ${s.id} (yours to change)`);
      const text = el("div");
      text.append(el("strong", `${DOC(s)} ${s.id}${s.edited ? ", in your words" : ""}`), el("del", s.before), words,
                  el("span", s.why, "muted"));
      if (s.flags.length) text.append(el("span", `Not in your CV: ${s.flags.map((f) => `${f.term} (${f.kind})`)
        .join(", ")}. Use it only if it is true.`, "flag"));
      row.append(tick, text);
      return { s, tick, words, row };
    });
    out.push(...picks.map((p) => p.row));
    if (!picks.length) out.push(el("p", "No changes suggested.", "muted"));
    if (open && picks.length) {
      const all = button("Tick all", () => picks.forEach((p) => { p.tick.checked = true; }));
      const make = button(t.accepted === null ? "Make CV and letter with the ticked changes"
        : j.state === "ready_to_fill" ? "Make them again (cancels your approval)" : "Make them again", () =>
        this.act(make, async () => {
          this.note("Making your CV and letter…");
          const chosen = picks.filter((p) => p.tick.checked);
          const r = await this.api.post(`/api/jobs/${j.id}/build`, {
            accept: chosen.map((p) => p.s.n),
            wording: chosen.filter((p) => p.words.value.trim() !== p.s.after).map((p) => ({ n: p.s.n, text: p.words.value })) });
          if (r.fit.length) throw new Error(`Made, but it does not fit: ${r.fit.join("; ")}. Untick or shorten the longest changes.`);
        }, "Made with the changes you ticked, in the words shown, and nothing else."));
      const row = el("div", "", "row");
      row.append(all, make);
      out.push(row);
    }
    if (t.refused.length) out.push(el("p", `Left out by the app: ${t.refused.join("; ")}.`, "muted"));
    return out;
  }

  questions() {
    const j = this.job, form = el("div", "", "questions");
    form.append(el("p", "The agent asks before it suggests more (answer what you like):"));
    const boxes = j.tailoring.questions.map((q) => {
      const label = el("label", q.question);
      const box = Object.assign(el("textarea"), { rows: 2, maxLength: 2000 });
      box.dataset.question = q.question;
      label.append(el("span", ` (${q.why})`, "muted"), box);
      form.append(label);
      return box;
    });
    const send = button("Send answers and ask again", () => this.act(send, () => this.api.post(`/api/jobs/${j.id}/answers`, {
      answers: boxes.filter((b) => b.value.trim()).map((b) => ({ question: b.dataset.question, answer: b.value.trim() })) }),
    "The agent is reading your answers; new suggestions follow here."));
    send.disabled = Boolean(j.tailor.job);
    form.append(send);
    return form;
  }
}

new ReviewPage(new ApiClient()).load();

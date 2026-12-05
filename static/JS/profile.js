// The Profile page: upload the CV, answer the profile agent's questions, check the draft and save.
import { ApiClient, el, fontNote } from "./common.js";

const list = (text) => text.split(",").map((s) => s.trim()).filter(Boolean);

class ProfilePage {
  constructor(api) {
    this.api = api;
    this.data = null;
    const $ = (id) => document.getElementById(id);
    this.ui = { note: $("note"), cvState: $("cv-state"), askState: $("ask-state"), questions: $("questions"),
                ask: $("ask"), draftState: $("draft-state"), useDraft: $("use-draft"), searches: $("searches"),
                answers: $("answers"), profile: $("profile-form") };
    $("cv-form").addEventListener("submit", (e) => this.upload(e));
    $("letter-form").addEventListener("submit", (e) => this.uploadLetter(e));
    $("ask-form").addEventListener("submit", (e) => this.ask(e));
    this.ui.profile.addEventListener("submit", (e) => this.save(e));
    this.ui.useDraft.addEventListener("click", () => this.fill(this.fromDraft()));
    $("add-search").addEventListener("click", () => this.addSearch({ titles: [], keywords: [], locations: [] }));
    $("add-answer").addEventListener("click", () => this.addAnswer({ key: "", question: "", answer: "" }));
    // the end of a round: its draft is stored before the end is announced
    new EventSource("/api/runs/stream").onmessage = (msg) => {
      const item = JSON.parse(msg.data);
      if (item.kind === "end" && this.data && item.run === this.data.onboarding.run) this.load();
    };
  }

  note(text) {
    this.ui.note.textContent = text;
  }

  async load(fillForm = false) {
    try {
      this.data = await this.api.get("/api/profile");
    } catch (err) {
      return this.note(`Could not load the profile: ${err.message}`);
    }
    this.note("");
    const { cv, onboarding: ob } = this.data;
    this.ui.cvState.textContent = cv.uploaded
      ? `Your CV is here: ${cv.paragraphs} paragraphs${cv.from_pdf ? ", turned from PDF into Word" : ""}. Upload again to replace it.`
      : "No CV yet.";
    this.ui.cvState.textContent += fontNote(cv.missing_fonts);
    document.getElementById("letter-state").textContent = (this.data.letter.uploaded
      ? "Your cover letter is here. Upload again to replace it." : "No cover letter yet: without one, no letters are made.")
      + fontNote(this.data.letter.missing_fonts);
    this.showRound(ob, cv.uploaded);
    const saved = this.data.searches.length > 0 || this.data.answers.length > 0;
    if (fillForm || this.ui.searches.querySelectorAll(".row").length === 0) {
      this.fill(!saved && ob.draft ? this.fromDraft() : this.fromSaved());
    }
    this.ui.useDraft.hidden = !ob.draft;
    this.ui.draftState.textContent = ob.draft
      ? "The agent's draft is ready. It is only a proposal: check every field, approve the answers you agree with, then save."
      : saved ? "Your saved profile." : "Fill this in yourself, or let the agent draft it from your CV first.";
  }

  showRound(ob, hasCv) {
    const questions = ob.draft && !ob.live ? ob.draft.questions : [];
    this.ui.questions.replaceChildren(...questions.map((q) => {
      const label = el("label", q.question);
      const box = el("textarea");
      Object.assign(box, { rows: 2, maxLength: 2000 });
      box.dataset.key = q.key;
      box.dataset.question = q.question;
      label.append(box);
      return label;
    }));
    if (ob.live) this.ui.askState.textContent = `Round ${ob.rounds} is running (run #${ob.run}; you can watch it in the Console).`;
    else if (ob.error) this.ui.askState.textContent = `The last round failed: ${ob.error}. Try again.`;
    else if (questions.length) this.ui.askState.textContent = `Round ${ob.rounds}: answer what you like and send, or go straight to step 3.`;
    else if (ob.draft) this.ui.askState.textContent = "The agent has no more questions. Check the draft in step 3.";
    else this.ui.askState.textContent = hasCv ? "The agent reads your CV, asks a few questions, then drafts your profile." : "Upload your CV first.";
    this.ui.ask.textContent = questions.length ? "Send answers" : ob.draft ? "Start the questions again" : "Draft my profile from the CV";
    this.ui.ask.disabled = !hasCv || ob.live;
  }

  async upload(event) {
    event.preventDefault();
    const file = event.target.elements.cv.files[0];
    this.note("Reading your CV…");
    try {
      const r = await this.api.upload("/api/profile/cv", "cv", file);
      this.note(`Read ${r.paragraphs} paragraphs${r.from_pdf ? " (from PDF: its layout may shift)" : ""}.`);
      event.target.reset();
      this.load();
    } catch (err) {
      this.note(`Not uploaded: ${err.message}`);
    }
  }

  async uploadLetter(event) {
    event.preventDefault();
    this.note("Reading your cover letter…");
    try {
      const r = await this.api.upload("/api/profile/letter", "letter", event.target.elements.letter.files[0]);
      this.note(`Read ${r.paragraphs} paragraphs of your cover letter.`);
      event.target.reset();
      this.load();
    } catch (err) {
      this.note(`Not uploaded: ${err.message}`);
    }
  }

  async ask(event) {
    event.preventDefault();
    const replies = [...this.ui.questions.querySelectorAll("textarea")]
      .map((t) => ({ key: t.dataset.key, question: t.dataset.question, answer: t.value.trim() }))
      .filter((r) => r.answer);
    try {
      await this.api.post("/api/profile/ask", { replies });
      this.load();
    } catch (err) {
      this.note(err.message);
    }
  }

  fromSaved() {
    const { profile, searches, answers } = this.data;
    return { profile, searches, answers: answers.map((a) => ({ ...a, approved: a.usable })) };
  }

  fromDraft() {
    // the draft's answers first; a saved answer the draft leaves out stays; nothing comes approved
    const d = this.data.onboarding.draft, saved = this.fromSaved();
    const keys = new Set(d.answers.map((a) => a.key));
    const kept = saved.answers.filter((a) => !keys.has(a.key));
    const same = (a) => saved.answers.find((s) => s.key === a.key && s.answer === a.answer && s.approved);
    return { profile: d.profile, searches: d.searches,
             answers: [...d.answers.map((a) => ({ ...a, approved: Boolean(same(a)) })), ...kept] };
  }

  fill({ profile, searches, answers }) {
    const f = this.ui.profile.elements;
    for (const k of ["name", "email", "phone", "summary"]) f[k].value = profile[k] || "";
    f.links.value = (profile.links || []).join("\n");
    this.ui.searches.querySelectorAll(".row").forEach((r) => r.remove());
    this.ui.answers.querySelectorAll(".row").forEach((r) => r.remove());
    searches.forEach((s) => this.addSearch(s));
    answers.forEach((a) => this.addAnswer(a));
  }

  static row(templateId, parent) {
    const row = document.getElementById(templateId).content.firstElementChild.cloneNode(true);
    row.querySelector(".remove").addEventListener("click", () => row.remove());
    parent.append(row);
    return row;
  }

  addSearch(s) {
    const row = ProfilePage.row("search-row", this.ui.searches);
    const f = (n) => row.querySelector(`[name=${n}]`);
    f("titles").value = s.titles.join(", ");
    f("keywords").value = s.keywords.join(", ");
    f("locations").value = s.locations.join(", ");
    f("remote").checked = Boolean(s.remote);
    f("salary_min").value = s.salary_min ?? "";
  }

  addAnswer(a) {
    const row = ProfilePage.row("answer-row", this.ui.answers);
    const f = (n) => row.querySelector(`[name=${n}]`);
    f("key").value = a.key;
    f("question").value = a.question;
    f("answer").value = a.answer;
    f("approved").checked = Boolean(a.approved);
    const tags = row.querySelector(".tags");
    const showTags = () => {
      tags.replaceChildren();
      if (this.data.sensitive.includes(f("key").value)) tags.append(el("span", "sensitive ", "tag-sensitive"));
      if (a.source) tags.append(el("span", a.source === "cv" ? "from your CV" : "from your reply"));
    };
    showTags();
    f("key").addEventListener("input", showTags);
    // new wording needs a new approval, as on the server
    for (const n of ["key", "question", "answer"]) f(n).addEventListener("input", () => { f("approved").checked = false; });
  }

  collect() {
    const f = this.ui.profile.elements, val = (row, n) => row.querySelector(`[name=${n}]`);
    const text = (n) => f[n].value.trim() || null;
    return {
      profile: { name: text("name"), email: text("email"), phone: text("phone"), summary: text("summary"),
                 links: f.links.value.split("\n").map((s) => s.trim()).filter(Boolean) },
      searches: [...this.ui.searches.querySelectorAll(".row")].map((r) => ({
        titles: list(val(r, "titles").value), keywords: list(val(r, "keywords").value),
        locations: list(val(r, "locations").value), remote: val(r, "remote").checked,
        salary_min: val(r, "salary_min").value === "" ? null : Number(val(r, "salary_min").value) })),
      answers: [...this.ui.answers.querySelectorAll(".row")].map((r) => ({
        key: val(r, "key").value.trim(), question: val(r, "question").value.trim(),
        answer: val(r, "answer").value.trim(), approved: val(r, "approved").checked })),
    };
  }

  async save(event) {
    event.preventDefault();
    try {
      await this.api.post("/api/profile", this.collect());
      this.note("Saved. Only the answers you approved will be used.");
      this.load(true);
    } catch (err) {
      this.note(`Not saved: ${err.message}`);
    }
  }
}

new ProfilePage(new ApiClient()).load();

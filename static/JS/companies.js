// The Companies page: add a company, pick its board when the name alone was given, read its jobs;
// the agent's suggestions to add or turn down.
import { ApiClient, el } from "./common.js";

const ATS = { greenhouse: "Greenhouse", lever: "Lever", ashby: "Ashby", workable: "Workable", oracle: "Oracle Recruiting Cloud",
              teamtailor: "Teamtailor", workday: "Workday", phenom: "Phenom" };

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

class CompaniesPage {
  constructor(api) {
    this.api = api;
    this.companies = [];
    this.form = document.getElementById("add");
    this.suggested = null;
    this.form.addEventListener("submit", (e) => this.add(e));
    document.getElementById("suggest-button").addEventListener("click", () => {
      this.note("Asking the agent…");
      this.call(() => this.api.post("/api/companies/suggest"), "The agent is making suggestions.");
    });
    // a run's end: its result is kept before the end is announced
    new EventSource("/api/runs/stream").onmessage = (msg) => {
      const item = JSON.parse(msg.data);
      if (item.kind === "end" && (this.companies.some((c) => c.check && c.check.run === item.run)
                                  || (this.suggested && this.suggested.run === item.run))) this.load();
    };
  }

  note(text) {
    document.getElementById("note").textContent = text;
  }

  async call(work, done) {
    try {
      const out = await work();
      await this.load();
      if (done) this.note(done);
      return out;
    } catch (err) {
      await this.load();
      this.note(err.message);
      return null;
    }
  }

  async load() {
    try {
      [this.companies, this.suggested] = await Promise.all([this.api.get("/api/companies"),
                                                            this.api.get("/api/companies/suggestions")]);
    } catch (err) {
      return this.note(`Could not load the companies: ${err.message}`);
    }
    this.note("");
    const list = document.getElementById("list");
    list.replaceChildren(...this.companies.map((c) => this.row(c)));
    if (!this.companies.length) list.append(el("li", "No companies yet. Add one above.", "hint"));
    this.showSuggestions(this.suggested);
  }

  showSuggestions(s) {
    const state = document.getElementById("suggest-state");
    document.getElementById("suggest-button").disabled = s.live;
    state.replaceChildren();
    if (s.live) state.append("The agent is thinking, then Job Seeker opens each website… ",
                             link("watch in the Console", `/console?run=${s.run}`));
    else if (s.error) state.append(el("span", `The last try failed: ${s.error}`, "bad"));
    else if (s.run) state.append(`${s.note}${s.dropped ? ` ${s.dropped} left out (already listed, or the website did not open).` : ""}`);
    document.getElementById("suggestions").replaceChildren(...s.items.map((i) => {
      const li = el("li"), head = el("div", "", "row"), name = el("h3");
      name.append(link(i.name, i.website));
      const feed = i.ats ? `has a ${ATS[i.ats] || i.ats} board "${i.board}"` : i.careers_url ? `careers page ${i.careers_url}` : "no careers page found";
      head.append(name,
                  button("Add", () => this.call(() => this.api.post("/api/companies/suggestions/add", { name: i.name }), `${i.name} added.`)),
                  button("Not for me", () => this.call(() => this.api.post("/api/companies/suggestions/dismiss", { name: i.name }),
                                                       `${i.name} will not be suggested again.`)));
      li.append(head, el("p", i.why), el("p", feed, "feed"));
      return li;
    }));
  }

  async add(event) {
    event.preventDefault();
    const f = this.form.elements, box = document.getElementById("candidates");
    box.replaceChildren();
    this.note(`Looking for ${f.name.value.trim()}'s jobs…`);
    const out = await this.call(() => this.api.post("/api/companies", { name: f.name.value, url: f.url.value.trim() || null }));
    if (!out) return;
    this.form.reset();
    const c = out.company;
    this.note(out.note || (c.feed ? `${c.name} added: ${this.feed(c)}.` : `${c.name} added.`));
    if (out.candidates.length) {
      box.append(el("p", `Boards named like ${c.name}. Pick the one that is theirs:`, "hint"),
                 ...out.candidates.map((k) => {
                   const row = el("div", "", "row");
                   row.append(button(`Use ${ATS[k.ats]} "${k.board}"`, async () => {
                     await this.call(() => this.api.post(`/api/companies/${c.id}/feed`, { ats: k.ats, board: k.board }),
                                     `${c.name} now reads ${ATS[k.ats]} "${k.board}".`);
                     box.replaceChildren();
                   }), el("span", `${k.jobs} jobs${k.company ? `, posted as ${k.company}` : ""}: ${k.titles.join("; ")}`, "feed"));
                   return row;
                 }));
    }
  }

  feed(c) {
    if (c.feed === "careers") return `reads its careers page ${c.careers_url}`;
    if (c.feed) return `reads its ${ATS[c.ats] || c.ats} board "${c.ats_board}"`;
    return "no job board or careers page found yet";
  }

  row(c) {
    const li = el("li");
    const head = el("div", "", "row");
    head.append(el("h3", c.name),
                button("Read jobs now", () => {
                  this.note(`Reading ${c.name}'s jobs…`);
                  return this.call(() => this.api.post(`/api/companies/${c.id}/check`));
                }),
                button("Remove", () => this.call(() => this.api.delete(`/api/companies/${c.id}`), `${c.name} removed.`)));
    li.append(head, el("p", this.feed(c), "feed"));
    if (!c.feed || c.feed === "careers") li.append(this.pageForm(c));
    if (c.check) li.append(...this.check(c));
    return li;
  }

  // what the job intake (D4) did with a read: new jobs, kept ones, and why the others were filtered out
  static intake(i) {
    const why = { place: "not in your locations", duplicate: "the same job as one stored", off_topic: "far from your CV and searches" };
    const filtered = Object.entries(i.filtered).map(([k, n]) => `${n} ${why[k] || k}`).join(", ");
    return `${i.new} new, ${i.kept} kept for matching${filtered ? `; filtered out: ${filtered}` : ""}.`
      + (i.similarity ? "" : " Ollama is not running, so only words were compared.");
  }

  pageForm(c) {
    const row = el("div", "", "row"), input = el("input");
    Object.assign(input, { type: "url", placeholder: "https://careers.example.com/jobs", maxLength: 2000 });
    input.setAttribute("aria-label", `Careers page for ${c.name}`);
    row.append(input, button(c.feed ? "Use another page" : "Use this page", () => this.call(
      () => this.api.post(`/api/companies/${c.id}/feed`, { careers_url: input.value.trim() }), `${c.name}: careers page saved.`)));
    return row;
  }

  check(c) {
    const k = c.check, out = [];
    if (k.live) {
      const p = el("p", "Reading its jobs… ", "feed");
      if (k.run) p.append(link("watch in the Console", `/console?run=${k.run}`));
      return [p];
    }
    if (k.error) return [el("p", `Last read ${k.at || ""}: ${k.error}`, "bad")];
    const p = el("p", `${k.count} jobs on ${k.at}, from ${k.via}.${k.note ? " " + k.note : ""}`, "feed");
    if (k.dropped) p.append(` ${k.dropped} left out: their links were not on the page.`);
    out.push(p);
    if (k.intake) out.push(el("p", CompaniesPage.intake(k.intake), "feed"));
    if (k.suggest) {
      const s = k.suggest, label = s.ats ? `${ATS[s.ats]} "${s.board}"` : s.careers_url;
      const row = el("div", "", "row");
      row.append(el("span", `More openings may be at ${label}.`, "feed"),
                 button("Use it", () => this.call(() => this.api.post(`/api/companies/${c.id}/feed`, s), `${c.name}: now reads ${label}.`)));
      out.push(row);
    }
    if (k.postings.length) {
      const ul = el("ul", "", "jobs");
      ul.append(...k.postings.map((j) => {
        const item = el("li");
        item.append(link(j.title, j.url), j.location ? ` (${j.location})` : "");
        return item;
      }));
      out.push(ul);
    }
    return out;
  }
}

new CompaniesPage(new ApiClient()).load();

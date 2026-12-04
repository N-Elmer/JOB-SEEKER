// The Console page: every agent run, replayed from its log or followed live, readable or raw.
import { ApiClient, el } from "./common.js";

const RAW_KEY = "console.raw";

class ConsolePage {
  constructor(api) {
    this.api = api;
    this.selected = null;  // the run shown on the right
    this.shown = [];       // its events, kept to redraw when the view changes
    this.lastSeq = 0;      // the highest event number shown, to join the replay and the live feed
    this.pending = null;   // live events that arrive while a replay loads
    this.runs = [];
    const $ = (id) => document.getElementById(id);
    this.ui = { runs: $("runs"), events: $("events"), title: $("run-title"), status: $("run-status"),
                raw: $("raw"), cancel: $("cancel"), note: $("note") };
    this.ui.raw.checked = localStorage.getItem(RAW_KEY) === "1";
    this.ui.raw.addEventListener("change", () => {
      localStorage.setItem(RAW_KEY, this.ui.raw.checked ? "1" : "0");
      this.redraw();
    });
    this.ui.cancel.addEventListener("click", () => this.cancel());
    for (const button of document.querySelectorAll("button[data-engine]")) {
      button.addEventListener("click", () => this.test(button.dataset.engine));
    }
  }

  start() {
    this.loadRuns();
    const stream = new EventSource("/api/runs/stream");
    stream.onopen = () => { this.note(""); this.loadRuns(); };  // catch up on anything missed
    stream.onerror = () => this.note("Live updates paused; reconnecting.");
    stream.onmessage = (msg) => this.onLive(JSON.parse(msg.data));
  }

  note(text) {
    this.ui.note.textContent = text;
  }

  async loadRuns() {
    try {
      this.runs = await this.api.get("/api/runs");
    } catch (err) {
      return this.note(`Could not load the runs: ${err.message}`);
    }
    this.ui.runs.replaceChildren(...this.runs.map((run) => {
      const button = el("button");
      button.type = "button";
      button.setAttribute("aria-current", String(run.id === this.selected));
      button.append(el("span", `#${run.id}`), el("span", `${run.role} · ${run.engine}${run.model ? " " + run.model : ""}`),
                    el("span", run.status, `status-${run.status}`));
      button.title = new Date(run.started).toLocaleString();
      button.addEventListener("click", () => this.select(run.id));
      const li = el("li");
      li.append(button);
      return li;
    }));
    this.showStatus();
  }

  showStatus() {
    const run = this.runs.find((r) => r.id === this.selected);
    if (!run) return;
    this.ui.status.textContent = run.status + (run.error ? `: ${run.error}` : "");
    this.ui.status.className = `status status-${run.status}`;
    this.ui.cancel.hidden = !run.live;
  }

  onLive(item) {
    if (item.kind === "start" || item.kind === "end") this.loadRuns();
    if (item.run !== this.selected) return;
    if (this.pending) this.pending.push(item);
    else this.show(item);
  }

  async select(id) {
    this.selected = id;
    this.shown = [];
    this.lastSeq = 0;
    this.pending = [];
    this.ui.events.replaceChildren();
    this.ui.title.textContent = `Run #${id}`;
    this.loadRuns();
    try {
      const events = await this.api.get(`/api/runs/${id}/events`);
      if (this.selected === id) events.forEach((e) => this.show(e));
    } catch (err) {
      this.note(`Could not load run #${id}: ${err.message}`);
    } finally {
      if (this.selected === id) {
        const late = this.pending;
        this.pending = null;
        late.forEach((e) => this.show(e));
      }
    }
  }

  show(item) {
    if (item.seq && item.seq <= this.lastSeq) return;           // already in the replay
    if ((item.kind === "start" || item.kind === "end") && this.shown.some((e) => e.kind === item.kind)) return;
    if (item.seq) this.lastSeq = item.seq;
    this.shown.push(item);
    this.append(item);
  }

  redraw() {
    this.ui.events.replaceChildren();
    this.shown.forEach((item) => this.append(item));
  }

  append(item) {
    const list = this.ui.events;
    const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
    const li = el("li", "", item.kind);
    if (this.ui.raw.checked && item.raw) {
      li.textContent = JSON.stringify(item.raw);
    } else if (item.kind === "start") {
      li.append(el("span", "start", "kind"), `${item.role} on ${item.engine}${item.model ? " " + item.model : ""}` +
                (item.fallback ? " (fallback: the chosen engine is not installed)" : ""));
    } else if (item.kind === "end") {
      li.append(el("span", "end", "kind"), item.status + (item.error ? `: ${item.error}` : ""));
    } else {
      li.append(el("span", item.kind, "kind"));
      if (item.tool) li.append(el("span", item.tool, "tool"));
      li.append(item.text || "");
    }
    list.append(li);
    if (atBottom) list.scrollTop = list.scrollHeight;
  }

  async test(engine) {
    try {
      const { run } = await this.api.post("/api/runs/check", { engine });
      this.note(`Started run #${run}.`);
      this.select(run);
    } catch (err) {
      this.note(err.message);
    }
  }

  async cancel() {
    try {
      await this.api.post(`/api/runs/${this.selected}/cancel`);
    } catch (err) {
      this.note(err.message);
    }
  }
}

new ConsolePage(new ApiClient()).start();

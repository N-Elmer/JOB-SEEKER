// The Settings page: reads /api/settings, saves each form on its own.
import { ApiClient, el, when } from "./common.js";

class SettingsPage {
  constructor(api) {
    this.api = api;
    this.engines = [];
    this.forms = { engine: document.getElementById("engine"), background: document.getElementById("background"),
                   private: document.getElementById("private"), telegram: document.getElementById("telegram"),
                   email: document.getElementById("email"),
                   local: document.getElementById("local"), general: document.getElementById("general") };
    this.forms.engine.addEventListener("change", (e) => {
      if (e.target.name === "engine") this.fillModels();
      if (e.target.name === "engine" || e.target.name === "model") this.fillEfforts();
    });
    this.forms.engine.addEventListener("submit", (e) => this.save(e, "/api/settings/engine", () => this.engineChoice()));
    this.forms.background.addEventListener("submit", (e) => this.save(e, "/api/settings", () => this.background()));
    this.forms.general.addEventListener("submit", (e) => this.save(e, "/api/settings", () => this.general()));
    this.forms.local.addEventListener("submit", (e) => this.save(e, "/api/settings", () => this.local()));
    this.forms.private.addEventListener("submit", (e) => this.save(e, "/api/settings", () => this.privateTerms()));
    document.getElementById("from-profile").addEventListener("click", () => this.fromProfile());
    this.forms.telegram.addEventListener("submit", (e) => {
      e.preventDefault();
      const token = this.forms.telegram.elements.token.value.trim();
      this.notifyDo(() => this.api.post("/api/notify/telegram", token ? { token } : {}), "Connected. Now pair your chat.");
    });
    document.getElementById("telegram-code").addEventListener("click",
      () => this.notifyDo(() => this.api.post("/api/notify/telegram"), "A new pairing code."));
    document.getElementById("telegram-off").addEventListener("click",
      () => this.notifyDo(() => this.api.delete("/api/notify/telegram"), "Telegram disconnected."));
    this.forms.email.addEventListener("submit", (e) => {
      e.preventDefault();
      const f = this.forms.email.elements, body = { host: f.host.value.trim(), port: Number(f.port.value),
                                                    user: f.user.value.trim(), to: f.to.value.trim() };
      if (f.password.value) body.password = f.password.value;
      this.note("Sending a test mail…");
      this.notifyDo(() => this.api.post("/api/notify/email", body), "Saved: a test mail is on its way to you.");
    });
    for (const b of document.querySelectorAll(".notify-test")) b.addEventListener("click", () => this.notifyDo(
      () => this.api.post("/api/notify/test"), "Sent: four test notifications to Telegram, and the digest by email."));
    document.getElementById("email-off").addEventListener("click",
      () => this.notifyDo(() => this.api.delete("/api/notify/email"), "Email notifications removed."));
  }

  note(text) {
    document.getElementById("note").textContent = text;
  }

  async load() {
    let s;
    try {
      s = await this.api.get("/api/settings");
    } catch (err) {
      return this.note(`Could not load the settings: ${err.message}`);
    }
    this.note("");
    this.engines = s.engines;
    this.showEngines(s.engine || { engine: "claude", model: null, effort: null });
    this.showRoles(s.roles);
    const p = s.preferences, bg = this.forms.background.elements, gen = this.forms.general.elements;
    bg.paused.checked = p.paused;
    bg.search_every_hours.value = p.search_every_hours;
    bg.quiet.checked = Boolean(p.quiet_hours);
    if (p.quiet_hours) {
      bg.quiet_from.value = p.quiet_hours.from;
      bg.quiet_to.value = p.quiet_hours.to;
    }
    bg.daily_run_budget.value = p.daily_run_budget;
    document.getElementById("held").textContent = s.held
      ? `Background work is held now: ${s.held}.`
      : `${s.budget_left} background runs left today.`;
    this.forms.private.elements.private_terms.value = p.private_terms.join("\n");
    this.showLocal(s.ollama, p);
    this.showSources(s.sources);
    gen.autostart.checked = s.autostart;
    gen.console_view.value = p.console_view;
    this.showNotify();
  }

  // Telegram and email (T5): while a pairing code waits, look again every few seconds for "Paired"
  async showNotify() {
    let n;
    try {
      n = await this.api.get("/api/notify");
    } catch (err) {
      return this.note(`Could not load the notifications: ${err.message}`);
    }
    const t = n.telegram;
    document.getElementById("telegram-state").textContent = !t.connected ? "Not connected."
      : t.paired ? `Paired with ${t.bot}. News comes to your chat with it.`
      : t.code ? `Now, in Telegram, open ${t.bot} and send: /start ${t.code} (before ${when(t.code_until)}).`
      : "The pairing code ended. Ask for a new one.";
    document.getElementById("telegram-off").hidden = !t.connected;
    document.getElementById("telegram-code").hidden = !t.connected || t.paired;
    clearTimeout(this.pairing);
    if (t.connected && !t.paired && t.code) this.pairing = setTimeout(() => this.showNotify(), 3000);
    const f = this.forms.email.elements, a = n.email;
    if (a) for (const k of ["host", "port", "user", "to"]) f[k].value = a[k];
    f.password.required = !a;
    f.password.placeholder = a ? "kept in your keyring; type a new one to change it" : "";
    document.getElementById("email-off").hidden = !a;
    const [tgTest, mailTest] = document.querySelectorAll(".notify-test");
    tgTest.hidden = !t.paired;
    mailTest.hidden = !a;
  }

  async notifyDo(call, done) {
    try {
      await call();
      this.note(done);
    } catch (err) {
      this.note(`Not done: ${err.message}`);
    }
    this.forms.telegram.elements.token.value = "";
    this.forms.email.elements.password.value = "";
    this.showNotify();
  }

  showEngines(choice) {
    const box = document.getElementById("engines");
    box.replaceChildren(el("legend", "Engine"), ...this.engines.map((e) => {
      const label = el("label", "", "check");
      const radio = el("input");
      Object.assign(radio, { type: "radio", name: "engine", value: e.name, checked: e.name === choice.engine });
      const state = e.problem ? `installed, but it does not answer: ${e.problem}`
        : e.installed ? `version ${e.version || "unknown"}, ${e.models.length} models` : "not installed";
      const test = el("button", "Test");
      test.type = "button";
      test.disabled = !e.installed;
      test.addEventListener("click", () => this.test(e.name));
      label.append(radio, e.label, el("span", `(${state})`, `engine-state${e.problem || !e.installed ? " bad" : ""}`), test);
      return label;
    }));
    this.fillModels(choice.model);
    this.fillEfforts(choice.effort);
  }

  showRoles(roles) {
    const box = document.getElementById("roles");
    box.replaceChildren(el("legend", "Per role (a role's own choice wins)"), ...Object.entries(roles).map(([role, choice]) => {
      const row = el("div", "", "check");
      const [engine, model, effort] = ["select", "select", "select"].map(() => el("select"));
      engine.setAttribute("aria-label", `Engine for the ${role} role`);
      model.setAttribute("aria-label", `Model for the ${role} role`);
      effort.setAttribute("aria-label", `Effort for the ${role} role`);
      engine.replaceChildren(new Option("As for all roles", ""), ...this.engines.map((e) => new Option(e.label, e.name)));
      engine.value = choice ? choice.engine : "";
      const fill = (m = null, f = null) => {
        const e = this.engines.find((x) => x.name === engine.value);
        model.disabled = effort.disabled = !e;
        SettingsPage.options(model, e ? e.models.map((x) => x.name) : [], m, "The CLI's default");
        const picked = e && e.models.find((x) => x.name === model.value);
        SettingsPage.options(effort, picked ? picked.efforts : e ? e.efforts : [], f, "The CLI's default");
      };
      engine.addEventListener("change", () => fill());
      model.addEventListener("change", () => fill(model.value));
      fill(choice && choice.model, choice && choice.effort);
      const save = el("button", "Save");
      save.type = "button";
      save.addEventListener("click", (e) => this.save(e, "/api/settings/engine", () => (
        { role, engine: engine.value || null, model: model.value || null, effort: effort.value || null })));
      row.append(el("span", role), engine, model, effort, save);
      return row;
    }));
  }

  engine() {
    return this.engines.find((e) => e.name === this.forms.engine.elements.engine.value) || this.engines[0];
  }

  static options(select, values, chosen, first) {
    select.replaceChildren(new Option(first, ""), ...values.map((v) => new Option(v, v)));
    if (chosen && !values.includes(chosen)) select.append(new Option(chosen, chosen));  // a full model name
    select.value = chosen || "";
  }

  fillModels(chosen = null) {
    SettingsPage.options(this.forms.engine.elements.model, this.engine().models.map((m) => m.name), chosen,
                         "The CLI's default");
  }

  fillEfforts(chosen = null) {
    const e = this.engine(), name = this.forms.engine.elements.model.value;
    const model = e.models.find((m) => m.name === name);
    SettingsPage.options(this.forms.engine.elements.effort, model ? model.efforts : e.efforts, chosen,
                         "The CLI's default");
  }

  engineChoice() {
    const f = this.forms.engine.elements;
    return { engine: f.engine.value, model: f.model.value || null, effort: f.effort.value || null };
  }

  background() {
    const f = this.forms.background.elements;
    return { paused: f.paused.checked, search_every_hours: Number(f.search_every_hours.value),
             quiet_hours: f.quiet.checked ? { from: f.quiet_from.value, to: f.quiet_to.value } : null,
             daily_run_budget: Number(f.daily_run_budget.value) };
  }

  showLocal(ollama, p) {
    const f = this.forms.local.elements, names = ollama.models.filter((m) => m.local).map((m) => m.name);
    for (const key of ["decision_model", "judge_model", "embedding_model"]) {
      const installed = names.includes(p[key]) || names.includes(`${p[key]}:latest`);
      f[key].replaceChildren(...names.map((n) => new Option(n, n)));
      if (!installed) f[key].prepend(new Option(`${p[key]} (not installed)`, p[key]));
      f[key].value = installed && !names.includes(p[key]) ? `${p[key]}:latest` : p[key];
    }
    f.local_ai_device.value = p.local_ai_device;
    const loaded = ollama.loaded.map((m) => `${m.name} on ${m.processor}`).join(", ");
    document.getElementById("ollama-state").textContent = ollama.running
      ? `Ollama ${ollama.version} is running; ${names.length} local models installed; ${loaded ? "loaded now: " + loaded : "none loaded now"}.`
      : `Ollama is not running (${ollama.error}). Until it runs, mail is sorted by header rules only and replies may be missed.`;
  }

  showSources(sources) {
    document.getElementById("source-list").replaceChildren(...sources.map((s) => {
      const label = el("label", "", "check");
      const box = el("input");
      Object.assign(box, { type: "checkbox", checked: s.enabled });
      box.addEventListener("change", async () => {
        try {
          await this.api.post("/api/sources", { name: s.name, enabled: box.checked });
          this.note(`${s.name} ${box.checked ? "on" : "off"}.`);
        } catch (err) {
          box.checked = !box.checked;
          this.note(`Not saved: ${err.message}`);
        }
      });
      const terms = el("a", "terms");
      if (/^https:\/\//.test(s.terms_url)) Object.assign(terms, { href: s.terms_url, target: "_blank", rel: "noopener noreferrer" });
      const kind = { ats: "company job boards", api: "job board", careers: "each company's own site" }[s.kind];
      label.append(box, `${s.label || s.name} (${kind})`,
                   el("span", `checked ${s.terms_checked_on}${s.attribution ? "; " + s.attribution : ""}`, "engine-state"), terms);
      return label;
    }));
  }

  local() {
    const f = this.forms.local.elements;
    return { decision_model: f.decision_model.value, judge_model: f.judge_model.value,
             embedding_model: f.embedding_model.value, local_ai_device: f.local_ai_device.value };
  }

  privateTerms() {
    const lines = this.forms.private.elements.private_terms.value.split("\n").map((t) => t.trim()).filter(Boolean);
    return { private_terms: [...new Set(lines)] };
  }

  // the profile's name, email, phone and links added to the list; saved only with Save
  async fromProfile() {
    let p;
    try {
      ({ profile: p } = await this.api.get("/api/profile"));
    } catch (err) {
      return this.note(`Could not read your profile: ${err.message}`);
    }
    const box = this.forms.private.elements.private_terms, have = box.value.split("\n").map((t) => t.trim()).filter(Boolean);
    const known = new Set(have.map((t) => t.toLowerCase()));
    const add = [p.name, p.email, p.phone, ...(p.links || [])].map((t) => (t || "").trim())
      .filter((t) => t.length >= 2 && !known.has(t.toLowerCase()) && known.add(t.toLowerCase()));
    box.value = [...have, ...add].join("\n");
    this.note(add.length ? `${add.length} added from your profile. Press Save private details to keep them.`
      : "Nothing new to add: your profile's name, email, phone and links are listed already, or not filled in.");
  }

  general() {
    const f = this.forms.general.elements;
    return { autostart: f.autostart.checked, console_view: f.console_view.value };
  }

  async save(event, path, body) {
    event.preventDefault();
    try {
      await this.api.post(path, body());
      this.note("Saved.");
      this.load();
    } catch (err) {
      this.note(`Not saved: ${err.message}`);
    }
  }

  async test(engine) {
    try {
      const { run } = await this.api.post("/api/runs/check", { engine });
      location.href = `/console?run=${run}`;
    } catch (err) {
      this.note(err.message);
    }
  }
}

new SettingsPage(new ApiClient()).load();

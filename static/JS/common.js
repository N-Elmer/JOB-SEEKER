// Shared by every page: the JSON API with the install token (contract 7) and small DOM helpers.

export class ApiClient {
  constructor(doc = document) {
    this.token = doc.querySelector('meta[name="job-seeker-token"]').content;
  }

  async get(path) {
    return ApiClient.#json(await fetch(path));
  }

  async post(path, body = {}) {
    return ApiClient.#json(await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Job-Seeker-Token": this.token },
      body: JSON.stringify(body),
    }));
  }

  async delete(path) {
    return ApiClient.#json(await fetch(path, { method: "DELETE", headers: { "X-Job-Seeker-Token": this.token } }));
  }

  async upload(path, field, file) {
    const form = new FormData();
    form.append(field, file);
    return ApiClient.#json(await fetch(path, { method: "POST", headers: { "X-Job-Seeker-Token": this.token },
                                               body: form }));
  }

  static async #json(res) {
    if (res.ok) return res.json();
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || `${res.status} ${res.statusText}`);
  }
}

// An element with text set through textContent only: page data is never parsed as HTML.
export function el(tag, text = "", className = "") {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

// A note on the fonts of the user's Word file that this computer lacks: its PDFs use look-alikes.
export function fontNote(missing) {
  const pairs = Object.entries(missing || {});
  if (!pairs.length) return "";
  return ` Its fonts ${pairs.map(([f, s]) => `${f} (drawn as ${s})`).join(", ")} are not on this computer, so PDFs made`
    + " here look different from your Word file. Install them, or send employers the Word file.";
}

const WHEN = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

// A link that opens outside the app (http and https only; anything else stays plain text).
export function link(text, url) {
  const a = el("a", text);
  if (/^https?:\/\//.test(url || "")) Object.assign(a, { href: url, target: "_blank", rel: "noopener noreferrer" });
  return a;
}

export function button(text, onClick) {
  const b = el("button", text);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

export function when(stamp) {
  return stamp ? WHEN.format(new Date(stamp)) : "";
}

export function list(items, className = "") {
  const ul = el("ul", "", className);
  ul.append(...items.map((t) => el("li", t)));
  return ul;
}

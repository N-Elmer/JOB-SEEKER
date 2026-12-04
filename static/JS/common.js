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

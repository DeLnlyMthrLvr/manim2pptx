/* manim2pptx: talking to the local helper. The page is served by the helper itself, so calls are
 * same-origin. The helper's key comes in this page's address (?k=), from the add-in's manifest; next to
 * Impress and with `m2p open`, a ticket comes there (?t=) that is exchanged for the key once. The helper never
 * writes the key into a page, since anyone on this computer can fetch those. */
"use strict";

const API = (() => {
  const page = new URLSearchParams(location.search);
  let token = page.get("k") || "";
  const keyed = page.get("t") ? exchange(page.get("t")) : null; // calls wait for it
  async function exchange(ticket) {
    try { token = sessionStorage.getItem("m2p.key") || ""; } catch (e) { /* no storage: a reload needs a new ticket */ }
    const res = await fetch("/api/key", { method: "POST", body: JSON.stringify({ ticket }), headers: { "Content-Type": "application/json" } }).catch(() => null);
    if (!res || !res.ok) return; // a reload: the ticket is used up, and the key is the one from before
    token = (await res.json()).key;
    try { sessionStorage.setItem("m2p.key", token); } catch (e) { /* as above */ }
  }
  const base = () => "";

  class HelperError extends Error {
    constructor(msg, extra) { super(msg); Object.assign(this, extra || {}); }
  }

  /** One call to the helper: `body` is sent as JSON, or as it is when it is bytes (a presentation). */
  async function call(method, path, body, { timeout = 30000 } = {}) {
    if (keyed) await keyed;
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), timeout);
    let res;
    try {
      res = await fetch(base() + path, {
        method, signal: ctl.signal,
        headers: { "Content-Type": body instanceof Uint8Array ? "application/octet-stream" : "application/json", "X-M2P-Token": token },
        body: body === undefined || body instanceof Uint8Array ? body : JSON.stringify(body),
      });
    } catch (e) {
      throw new HelperError(e.name === "AbortError" ? "The helper did not answer in time." :
        "Cannot reach the helper. Is it running? Start it with: m2p restart", { offline: true });
    } finally { clearTimeout(t); }
    let data = {};
    try { data = await res.json(); } catch (e) { /* empty body */ }
    if (!res.ok) throw new HelperError(data.error || `${res.status} ${res.statusText}`, { status: res.status });
    return data;
  }

  /** Start a job and resolve with its finished state; onProgress(job) is called while it runs. */
  async function run(spec, onProgress, { signal } = {}) {
    if (PPT.app === "Impress") { // made for Impress, at the size its slides have now
      const { w, h } = await PPT.slideSize();
      spec = { ...spec, options: { ...spec.options, app: "impress", slide_w: w, slide_h: h } };
    }
    // a big animation sends its code, helpers and pictures: allow time for that, not just for the answer
    const size = (spec.source || "").length + JSON.stringify(spec.files || {}).length + JSON.stringify(spec.deps || {}).length;
    let job = await call("POST", "/api/jobs", spec, { timeout: 30000 + size / 50 });
    const t0 = Date.now();
    let misses = 0;
    while (job.state === "queued" || job.state === "running") {
      if (signal && signal.aborted) {
        call("DELETE", `/api/jobs/${job.id}`).catch(() => {});
        throw new HelperError("cancelled", { cancelled: true });
      }
      if (onProgress) onProgress(job);
      await new Promise((r) => setTimeout(r, Date.now() - t0 < 3000 ? 200 : 450));
      try {
        job = await call("GET", `/api/jobs/${job.id}`, undefined, { timeout: 15000 });
        misses = 0;
      } catch (e) {
        // one slow or dropped answer (a busy machine, a closed connection) is not a failed job: ask again
        if (e.status === 404 || ++misses > 8) throw e;
        await new Promise((r) => setTimeout(r, 1000));
      }
    }
    if (onProgress) onProgress(job);
    if (job.state === "error") throw new HelperError(job.error.message, { field: job.error.field, errors: job.error.errors, detail: job.error.detail });
    if (job.state === "cancelled") throw new HelperError("cancelled", { cancelled: true });
    return job;
  }

  /** The finished slides; retried once, since this is the one large download. */
  const slides = (jobId, type) => call("GET", `/api/jobs/${jobId}/${type}`, undefined, { timeout: 180000 })
    .catch((e) => (e.status ? Promise.reject(e) : call("GET", `/api/jobs/${jobId}/${type}`, undefined, { timeout: 180000 })));
  const pptx = (jobId) => slides(jobId, "pptx"), odp = (jobId) => slides(jobId, "odp");

  return {
    HelperError, call, run, pptx, odp,
    health: () => call("GET", "/api/health", undefined, { timeout: 4000 }),
    presets: () => call("GET", "/api/presets"),
    palettes: () => call("GET", "/api/palettes"),
    savePalettes: (custom) => call("POST", "/api/palettes", { custom }),
    /** A finished job's slides, with what you added to the old ones (slides = their places in the deck, from 0). */
    keep: (jobId, uid, slides, deck) => call("POST", `/api/jobs/${jobId}/keep?uid=${encodeURIComponent(uid)}&slides=${slides.join(",")}`,
      deck, { timeout: 60000 + deck.length / 5000 }),
    validate: (preset, values) => call("POST", "/api/validate", { preset, values }),
    theme: (pptx_b64) => call("POST", "/api/theme", { pptx_b64 }, { timeout: 120000 }),
    source: (id) => call("GET", `/api/source/${id}`),
    sceneSource: (preset, values) => call("POST", "/api/scene-source", { preset, values }),
    completions: () => call("GET", "/api/completions"),
    liveOpen: (body) => call("POST", "/api/live/open", body),
    trusted: (source, deps) => call("POST", "/api/trust", { source, deps: deps || {} }),
    liveFile: (file, deps = []) => call("GET", `/api/live/file?file=${encodeURIComponent(file)}&deps=${encodeURIComponent(deps.join(","))}`),
    savePreset: (name, source) => call("POST", "/api/user-presets", { name, source }),
  };
})();

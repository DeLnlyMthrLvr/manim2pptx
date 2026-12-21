/* manim2pptx task pane: gallery, generated forms, live preview, insert/update, code, deck, settings.
 * Runs in PowerPoint (with Office.js) and in a plain browser tab as the "studio". */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  kids.flat().forEach((k) => k != null && e.append(k));
  return e;
};
const store = {
  get(k, d) { try { const v = localStorage.getItem("m2p." + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("m2p." + k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
};

// Jobs in one group replace each other while queued; the id keeps two open panels from cancelling each other's.
const PANEL = Math.random().toString(36).slice(2, 10);
const GROUP_ORDER = ["Basic", "Custom", "Style", "Camera", "Timing", "Advanced", "Slide"];
const STAGES = { queued: "Waiting for a worker…", starting: "Starting…", preparing: "Preparing…", recording: "Recording the animation…",
                 preview: "Drawing the preview…", compiling: "Building slides…", done: "Done" };

const App = {
  catalog: null, byId: {}, preset: null, values: {}, errors: {}, editing: null,
  studio: false, deckTheme: null, slide: null, previewCtl: null, busy: false,
  sv: { uid: null, scene: null, original: "", sceneName: null, keep: 0, selKey: null, syncing: false },

  // ------------------------------------------------------------------ start-up
  async init() {
    this.studio = new URLSearchParams(location.search).has("studio");
    this.bindTabs();
    this.bindForm();
    this.bindCode();
    this.bindDeck();
    this.bindSettings();
    this.bindSlide();
    document.addEventListener("keydown", (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.key !== "Enter") return;
      if (this.view === "form") { e.preventDefault(); this.insert(); }
      if (this.view === "slide") { e.preventDefault(); this.updateSlide(); }
    });
    const info = await PPT.ready().catch(() => ({ host: null }));
    this.inPPT = PPT.inPowerPoint();
    $("#opt-theme").value = store.get("look", this.inPPT ? "deck" : "dark");
    if (this.inPPT) {
      $("#tab-slide").classList.remove("hidden");
      try { if (Office.context.officeTheme && isDark(Office.context.officeTheme.bodyBackgroundColor)) document.documentElement.classList.add("dark"); } catch (e) { /* */ }
      this.deckTheme = PPT.docSettings.get("m2p.theme");
      this.slide = PPT.docSettings.get("m2p.slide");
      if (!PPT.supported()) this.notice("This PowerPoint is too old for the add-in's slide commands (PowerPoint API 1.5). Use Microsoft 365, or the studio in a browser.", "bad");
    } else {
      this.studio = true;
      document.title = "Manim studio";
      $("#tab-deck").classList.add("hidden");
      $("#set-match").classList.add("hidden");
      $("#set-upload-label").classList.remove("hidden");
      $("#btn-insert").textContent = "Download .pptx";
      $("#code-insert").textContent = "Download .pptx";
      $("#insert-info").textContent = "Ctrl+Enter downloads. Open the file and copy the slides into your deck, or use the add-in inside PowerPoint.";
      if (matchMedia("(prefers-color-scheme: dark)").matches) document.documentElement.classList.add("dark");
      this.deckTheme = store.get("studioTheme", null);
      this.slide = store.get("studioSlide", null);
    }
    this.registerCommands();
    this.updateThemeHelp();
    await this.connect();
    const hash = new URLSearchParams(location.hash.slice(1));
    if (hash.get("preset")) this.openPreset(hash.get("preset"));
    else if (hash.get("view")) this.show(hash.get("view"));
    else if (this.inPPT) this.show("slide");
    if (this.inPPT) this.trackSelection();
  },

  async connect() {
    const st = $("#status");
    try {
      const h = await API.health();
      $("#set-helper").textContent = `Helper ${h.version}, Manim ${h.manim}, Python ${h.python}; ${h.workers.length} workers.`;
      if (!this.catalog) {
        this.catalog = await API.presets();
        this.catalog.presets.forEach((p) => { this.byId[p.id] = p; });
        $("#set-userdir").textContent = this.catalog.user_dir;
        this.renderChips();
        this.renderGallery();
        this.renderTemplates();
        const errs = Object.entries(this.catalog.user_errors || {});
        if (errs.length) this.notice(`Some of your presets did not load: ${errs.map(([f, e]) => f + ": " + e).join("; ")}`, "bad");
      }
      st.className = h.ready ? "ok" : "busy"; // "ready" only once the catalog is in
      $("#status-text").textContent = h.ready ? "ready" : "starting…";
      if (!h.ready) setTimeout(() => this.connect(), 1500);
      else if ($("#notice").dataset.kind === "offline") this.clearNotice();
    } catch (e) {
      st.className = "bad";
      $("#status-text").textContent = "offline";
      this.notice(e.status === 401 ? "The helper refused the request (token). Reload the add-in from the helper's address." :
        "The Manim helper is not running. Start it from a terminal with <code>m2p start</code>, then press Retry.", "bad", "offline",
        el("button", { class: "btn small", text: "Retry", onclick: () => this.connect() }));
      setTimeout(() => this.connect(), 5000);
    }
  },

  // ------------------------------------------------------------------ notices & tabs
  notice(html, kind = "", tag = "", ...kids) {
    const n = $("#notice");
    n.className = kind;
    n.dataset.kind = tag;
    n.innerHTML = html;
    kids.forEach((k) => { n.append(el("div"), k); });
  },
  clearNotice() { const n = $("#notice"); n.className = "hidden"; n.dataset.kind = ""; },

  bindTabs() {
    $$("#tabs button").forEach((b) => b.addEventListener("click", () => this.show(b.dataset.view)));
    $("#status").addEventListener("click", () => this.connect());
  },
  show(view) {
    this.view = view;
    $$("#tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === view)));
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
    if (view === "deck") this.refreshDeck();
    if (view === "slide") { this.sv.selKey = null; this.syncSlide(); }
    if (view === "gallery") setTimeout(() => $("#search").focus(), 0);
  },

  // ------------------------------------------------------------------ gallery
  renderChips() {
    const chips = $("#chips");
    chips.innerHTML = "";
    const cats = ["All", ...this.catalog.categories.filter((c) => this.catalog.presets.some((p) => p.category === c))];
    if (this.catalog.presets.some((p) => p.user)) cats.push("Mine");
    cats.forEach((c) => chips.append(el("button", { class: "chip", "aria-pressed": String(c === (this.cat || "All")), text: c,
      onclick: () => { this.cat = c; this.renderChips(); this.renderGallery(); } })));
    $("#search").oninput = () => this.renderGallery();
  },
  renderGallery() {
    const q = $("#search").value.trim().toLowerCase();
    const cat = this.cat || "All";
    const g = $("#gallery");
    g.innerHTML = "";
    const match = (p) => (!q || [p.name, p.description, p.category, ...(p.keywords || [])].join(" ").toLowerCase().includes(q)) &&
      (cat === "All" || p.category === cat || (cat === "Mine" && p.user));
    const cats = [...this.catalog.categories, "Other"];
    let shown = 0;
    for (const c of cats) {
      const items = this.catalog.presets.filter((p) => (p.category === c || (c === "Other" && !cats.includes(p.category))) && match(p));
      if (!items.length) continue;
      if (cat === "All") g.append(el("div", { class: "cat-title", text: c }));
      const cards = el("div", { class: "cards" });
      items.forEach((p) => {
        shown++;
        const th = el("div", { class: "thumb", style: p.thumb ? `background-image:url(${p.thumb})` : "" }, p.thumb ? "" : "∿");
        cards.append(el("button", { class: "card", title: p.description, onclick: () => this.openPreset(p.id) }, th,
          el("div", { class: "meta" }, el("div", { class: "title" }, p.name, p.user ? el("span", { class: "badge", text: "mine" }) : null),
            el("div", { class: "desc", text: p.description }))));
      });
      g.append(cards);
    }
    $("#gallery-foot").textContent = shown ? `${shown} animations` : "Nothing matches. Try another word, or write your own in Code.";
  },

  // ------------------------------------------------------------------ form
  async openPreset(id, values = null, editing = null) {
    if (!this.catalog) await this.waitCatalog(); // a ribbon click can arrive before the catalog does
    const p = this.byId[id];
    if (!p) { this.notice(`Unknown animation '${id}'. Is it one of your presets that failed to load?`, "bad"); return; }
    this.preset = p;
    this.editing = editing;
    const remembered = store.get("values." + id, {});
    this.values = {};
    p.schema.forEach((f) => { this.values[f.name] = f.default; });
    Object.assign(this.values, editing ? {} : remembered, values || {});
    this.errors = {};
    $("#form-empty").classList.add("hidden");
    $("#form-body").classList.remove("hidden");
    $("#form-title").textContent = p.name;
    $("#form-desc").textContent = p.description;
    $("#editing").classList.toggle("hidden", !editing);
    if (editing) $("#editing").textContent = `Editing the animation on slides ${editing.first}–${editing.last}. Update replaces those slides.`;
    $("#btn-insert").textContent = editing ? "Update slides" : (this.studio ? "Download .pptx" : "Insert slides");
    $("#btn-insert-new").classList.toggle("hidden", !editing);
    if (editing && editing.theme && editing.theme.name) $("#opt-theme").value = ["dark", "light", "chalk"].includes(editing.theme.name) ? editing.theme.name : "deck";
    if (editing && editing.options && editing.options.pacing) $("#opt-pacing").value = editing.options.pacing;
    this.renderForm();
    this.show("form");
    this.setPreview(null);
    this.schedulePreview(0);
  },

  renderForm() {
    const form = $("#form");
    form.innerHTML = "";
    const groups = {};
    this.preset.schema.forEach((f) => { (groups[f.group || "Basic"] = groups[f.group || "Basic"] || []).push(f); });
    const order = [...GROUP_ORDER, ...Object.keys(groups).filter((g) => !GROUP_ORDER.includes(g))];
    const customActive = Object.values(this.values).includes("custom");
    for (const g of order) {
      if (!groups[g]) continue;
      if (g === "Custom" && !customActive) continue;
      const box = el("details", { class: "group", open: g === "Basic" || g === "Custom" || g === "Slide" }, el("summary", { text: g === "Basic" ? "Content" : g }));
      const fields = el("div", { class: "fields" });
      groups[g].forEach((f) => fields.append(this.field(f)));
      box.append(fields);
      form.append(box);
    }
  },

  field(f) {
    const id = "f-" + f.name, v = this.values[f.name];
    const wrap = el("div", { class: "field", "data-name": f.name });
    const set = (val, { preview = true } = {}) => {
      this.values[f.name] = val;
      // a "custom" choice reveals the Custom group's fields (and hides them again)
      if (f.kind === "choice" && this.preset.schema.some((x) => x.group === "Custom")) this.renderForm();
      this.validateSoon();
      if (preview) this.schedulePreview();
    };
    let input;
    const label = el("label", { for: id, text: f.label });
    switch (f.kind) {
      case "bool":
        input = el("input", { type: "checkbox", id, checked: !!v, onchange: (e) => set(e.target.checked) });
        wrap.append(el("label", { class: "toggle", for: id }, input, f.label));
        break;
      case "choice":
        input = el("select", { id, onchange: (e) => set(e.target.value) },
          (f.options || []).map((o) => { const [val, txt] = Array.isArray(o) ? o : [o, o]; return el("option", { value: val, text: txt, selected: val === v }); }));
        wrap.append(label, input);
        break;
      case "number": case "int": {
        const num = el("input", { type: "number", id, value: v, step: f.step || (f.kind === "int" ? 1 : "any"), min: f.min, max: f.max,
          oninput: (e) => { if (rng) rng.value = e.target.value; set(e.target.value === "" ? null : Number(e.target.value)); } });
        let rng = null;
        if (f.min !== undefined && f.max !== undefined && f.max - f.min <= 1000) {
          rng = el("input", { type: "range", min: f.min, max: f.max, step: f.step || (f.kind === "int" ? 1 : (f.max - f.min) / 100), value: v,
            "aria-label": f.label, oninput: (e) => { num.value = e.target.value; set(Number(e.target.value)); } });
          wrap.append(label, el("div", { class: "slider" }, rng, num));
        } else wrap.append(label, num);
        input = num;
        break;
      }
      case "color": {
        const sw = el("div", { class: "swatches", role: "radiogroup", "aria-label": f.label });
        const theme = this.themeFor();
        const accents = theme.accents || ["#58C4DD", "#F4D35E", "#FC6255", "#83C167", "#F2A65A", "#9A72AC"];
        const pick = (val) => { $$(".swatch", sw).forEach((s) => s.setAttribute("aria-checked", String(s.dataset.v === val))); set(val); };
        accents.forEach((c, i) => sw.append(el("button", { type: "button", class: "swatch", role: "radio", "data-v": `accent${i + 1}`,
          "aria-checked": String(v === `accent${i + 1}`), title: `Theme accent ${i + 1}`, style: `background:${c}`, onclick: () => pick(`accent${i + 1}`) })));
        const custom = el("input", { type: "color", value: /^#[0-9a-f]{6}$/i.test(v) ? v : "#ffffff", title: "Custom colour",
          oninput: (e) => { $$(".swatch", sw).forEach((s) => s.setAttribute("aria-checked", "false")); set(e.target.value); } });
        sw.append(custom);
        wrap.append(label, sw);
        input = custom;
        break;
      }
      case "range": {
        const a = el("input", { type: "number", step: "any", id, value: Array.isArray(v) ? v[0] : "", "aria-label": f.label + " from" });
        const b = el("input", { type: "number", step: "any", value: Array.isArray(v) ? v[1] : "", "aria-label": f.label + " to" });
        const upd = () => set([a.value === "" ? null : Number(a.value), b.value === "" ? null : Number(b.value)]);
        a.oninput = upd; b.oninput = upd;
        wrap.append(label, el("div", { class: "pair" }, a, el("span", { text: "to", class: "hint" }), b));
        input = a;
        break;
      }
      case "numbers":
        input = el("input", { type: "text", id, class: "mono", value: Array.isArray(v) ? v.join(" ") : (v || ""),
          oninput: (e) => set(e.target.value) });
        wrap.append(label, input);
        break;
      case "text":
        if (String(v || "").includes("\n") || /lines?|one per line|steps/i.test(f.label + f.help)) {
          input = el("textarea", { id, rows: 4, class: f.kind === "latex" ? "mono" : "", oninput: (e) => set(e.target.value) });
          input.value = v || "";
        } else input = el("input", { type: "text", id, value: v || "", oninput: (e) => set(e.target.value) });
        wrap.append(label, input);
        break;
      default:   // expr, latex
        input = el("input", { type: "text", id, class: "mono", value: v || "", spellcheck: "false", oninput: (e) => set(e.target.value) });
        wrap.append(label, input);
    }
    if (f.help) wrap.append(el("div", { class: "help", text: f.help + (f.kind === "expr" ? "" : "") }));
    else if (f.kind === "expr") wrap.append(el("div", { class: "help", text: `Variables: ${(f.vars || ["x"]).join(", ")}. Write 2x, x^2, sin(x), e^x as exp(x).` }));
    wrap.append(el("div", { class: "error hidden" }));
    return wrap;
  },

  showErrors(errors) {
    this.errors = errors || {};
    $$("#form .field").forEach((w) => {
      const msg = this.errors[w.dataset.name];
      w.classList.toggle("invalid", !!msg);
      const e = $(".error", w);
      e.textContent = msg || "";
      e.classList.toggle("hidden", !msg);
      if (msg) w.closest("details").open = true;
    });
  },
  validateSoon() {
    clearTimeout(this._vt);
    this._vt = setTimeout(async () => {
      try { const r = await API.validate(this.preset.id, this.values); this.showErrors(r.errors); } catch (e) { /* offline: shown elsewhere */ }
    }, 250);
  },

  bindForm() {
    $("#form-back").onclick = () => this.show("gallery");
    $("#opt-theme").onchange = () => { this.updateThemeHelp(); this.renderForm(); this.schedulePreview(); };
    $("#opt-pacing").onchange = () => {};
    $("#btn-play").onclick = () => this.play();
    $("#btn-insert").onclick = () => this.insert();
    $("#btn-insert-new").onclick = () => this.insert({ asNew: true });
    $("#btn-cancel").onclick = () => { if (this.insertCtl) this.insertCtl.abort(); };
    $("#opt-pacing").value = store.get("pacing", "markers");
    $("#opt-theme").value = store.get("look", this.inPPT ? "deck" : "dark");
    $("#opt-pacing").addEventListener("change", (e) => store.set("pacing", e.target.value));
    $("#opt-theme").addEventListener("change", (e) => store.set("look", e.target.value));
  },

  themeFor() {
    const look = $("#opt-theme").value;
    if (look === "deck") return this.deckTheme || { name: "deck" };
    return { name: look };
  },
  /** Theme for re-rendering a scene: ones that follow the deck pick up its current theme; fixed looks stay. */
  sceneTheme(sc) {
    const t = sc.theme || {};
    return !t.name || t.name === "deck" ? (this.deckTheme || { name: "deck" }) : t;
  },
  updateThemeHelp() {
    const look = $("#opt-theme").value;
    const t = this.deckTheme;
    $("#theme-help").textContent = look !== "deck" ? "" : t ? `Colours and fonts read from this presentation (background ${t.background}).` :
      "Not read yet: Settings > Read theme from this presentation. Until then: dark.";
    $("#set-theme-info").textContent = t ? `Theme in use: background ${t.background}, text ${t.text}, accents ${t.accents.join(" ")}; fonts ${t.title_font} / ${t.font}.` +
      (this.slide ? ` Slide size ${(this.slide.w / 914400).toFixed(2)} × ${(this.slide.h / 914400).toFixed(2)} in.` : "") : "No theme read yet.";
  },

  spec(extra = {}) {
    const opts = { pacing: $("#opt-pacing").value, ...extra };
    if (this.slide) { opts.slide_w = this.slide.w; opts.slide_h = this.slide.h; }
    return { kind: "preset", preset: this.preset.id, values: this.values, theme: this.themeFor(), options: opts };
  },

  // ------------------------------------------------------------------ preview
  setPreview(src, info = "") {
    const img = $("#preview-img");
    if (src) { img.src = src; img.classList.remove("hidden"); $("#stage-empty").classList.add("hidden"); }
    else { img.removeAttribute("src"); img.classList.add("hidden"); $("#stage-empty").classList.remove("hidden"); }
    $("#preview-info").textContent = info;
  },
  busyStage(on, text) {
    $("#stage-busy").classList.toggle("hidden", !on);
    $("#stage-empty").style.visibility = on ? "hidden" : "";
    if (text) $("#stage-busy-text").textContent = text;
  },
  schedulePreview(delay = 450) {
    if (store.get("livePreview", "still") === "off") return;
    clearTimeout(this._pt);
    this._pt = setTimeout(() => this.preview("still"), delay);
  },
  async preview(mode) {
    if (!this.preset) return;
    if (this.previewCtl) this.previewCtl.abort();
    const ctl = this.previewCtl = new AbortController();
    const spec = { ...this.spec({ preview: mode, compile: false }), group: `${PANEL}:preview` };
    this.busyStage(true, mode === "animation" ? "Rendering the animation…" : "Rendering preview…");
    try {
      const job = await API.run(spec, (j) => { if (mode === "animation") this.busyStage(true, `${STAGES[j.stage] || j.stage}`); }, { signal: ctl.signal });
      if (ctl !== this.previewCtl) return;
      const r = job.result;
      this.showErrors({});
      this.setPreview(mode === "animation" ? r.animation : r.still,
        `${mode === "animation" ? "Animation" : "Final frame"} · ${job.cached ? "cached" : job.elapsed_s + " s"}`);
      if (r.warnings && r.warnings.length) $("#preview-info").textContent += ` · ${r.warnings[0]}`;
    } catch (e) {
      if (e.cancelled || ctl !== this.previewCtl) return;
      if (e.field || e.errors) this.showErrors(e.errors || { [e.field]: e.message.replace(/^[^:]+:\s*/, "") });
      else if (!e.offline) $("#preview-info").textContent = "Preview failed: " + e.message;
    } finally {
      if (ctl === this.previewCtl) this.busyStage(false);
    }
  },
  play() { this.preview("animation"); },

  // ------------------------------------------------------------------ insert / update
  async insert({ asNew = false } = {}) {
    if (!this.preset || this.busy) return;
    if (Object.keys(this.errors).length) { this.notice("Fix the highlighted fields first.", "bad"); return; }
    store.set("values." + this.preset.id, this.values);
    await this.compileAndPlace(this.spec({ preview: "none" }), asNew ? null : this.editing, $("#insert-progress"), $("#btn-insert"), this.preset.id);
  },

  async compileAndPlace(spec, replaceScene, bar, button, name) {
    this.busy = true;
    const label = button.textContent;
    button.disabled = true;
    $("#btn-cancel").classList.remove("hidden");
    bar.classList.remove("hidden");
    const fill = bar.firstElementChild;
    this.insertCtl = new AbortController();
    try {
      const job = await API.run(spec, (j) => { fill.style.width = `${Math.round((j.progress || 0) * 90)}%`; button.textContent = STAGES[j.stage] || "Working…"; },
        { signal: this.insertCtl.signal });
      button.textContent = this.studio ? "Preparing download…" : "Placing slides…";
      const { pptx_b64, report } = await API.pptx(job.id);
      fill.style.width = "100%";
      if (this.studio || !this.inPPT) {
        download(pptx_b64, `${name || "animation"}.pptx`);
        this.notice(`Downloaded ${report.slides} slides (${Math.round(report.bytes / 1024)} KB).`, "ok");
      } else if (replaceScene) {
        await PPT.replace(replaceScene, pptx_b64);
        this.editing = null;
        $("#btn-insert-new").classList.add("hidden");
        $("#editing").classList.add("hidden");
        this.notice(`Updated: ${report.slides} slides replace the old ones.`, "ok");
      } else {
        const ids = await PPT.insert(pptx_b64);
        this.notice(`Inserted ${report.slides} slides (${Math.round(report.bytes / 1024)} KB). Press F5 or Shift+F5 to watch.`, "ok");
        return ids;
      }
    } catch (e) {
      if (e.cancelled) this.notice("Cancelled.");
      else if (e.field || e.errors) { this.showErrors(e.errors || { [e.field]: e.message.replace(/^[^:]+:\s*/, "") }); this.notice(e.message, "bad"); }
      else this.notice(esc(e.message) + (e.detail ? `<details><summary>Details</summary><pre style="white-space:pre-wrap">${esc(e.detail)}</pre></details>` : ""), "bad");
    } finally {
      this.busy = false;
      button.disabled = false;
      button.textContent = button.id !== "btn-insert" ? label :
        this.editing ? "Update slides" : (this.studio ? "Download .pptx" : "Insert slides");
      $("#btn-cancel").classList.add("hidden");
      setTimeout(() => { bar.classList.add("hidden"); fill.style.width = "0"; }, 600);
    }
  },

  // ------------------------------------------------------------------ code
  bindCode() {
    const ed = $("#code-editor");
    ed.value = store.get("code", BLANK_SCENE);
    ed.addEventListener("input", () => store.set("code", ed.value));
    ed.addEventListener("keydown", (e) => {
      if (e.key === "Tab") { e.preventDefault(); const s = ed.selectionStart; ed.setRangeText("    ", s, ed.selectionEnd, "end"); }
    });
    $("#code-load").onclick = async () => {
      const id = $("#code-template").value;
      if (ed.value.trim() && ed.value !== BLANK_SCENE && !confirm("Replace the code in the editor?")) return;
      ed.value = id ? (await API.source(id)).source : BLANK_SCENE;
      store.set("code", ed.value);
    };
    const run = (mode) => this.codeJob(mode);
    $("#code-preview").onclick = () => run("still");
    $("#code-play").onclick = () => run("animation");
    $("#code-insert").onclick = () => this.codeInsert();
    $("#code-save").onclick = () => this.savePreset();
  },
  renderTemplates() {
    const s = $("#code-template");
    s.innerHTML = "";
    s.append(el("option", { value: "", text: "Blank scene" }));
    this.catalog.categories.forEach((c) => {
      const og = el("optgroup", { label: c });
      this.catalog.presets.filter((p) => p.category === c).forEach((p) => og.append(el("option", { value: p.id, text: "Preset: " + p.name })));
      s.append(og);
    });
  },
  codeSpec(extra) {
    const opts = { pacing: "click", ...extra };
    if (this.slide) { opts.slide_w = this.slide.w; opts.slide_h = this.slide.h; }
    return { kind: "code", source: $("#code-editor").value, scene: $("#code-scene").value.trim() || null,
             values: {}, theme: this.themeFor(), options: opts };
  },
  async codeJob(mode) {
    const err = $("#code-error");
    err.classList.add("hidden");
    $("#code-busy").classList.remove("hidden");
    try {
      const job = await API.run({ ...this.codeSpec({ preview: mode, compile: false }), group: `${PANEL}:code-preview` });
      $("#code-img").src = mode === "animation" ? job.result.animation : job.result.still;
      $("#code-empty").classList.add("hidden");
    } catch (e) {
      err.textContent = e.message + (e.detail ? "\n\n" + e.detail : "");
      err.classList.remove("hidden");
    } finally { $("#code-busy").classList.add("hidden"); }
  },
  async codeInsert() {
    $("#code-error").classList.add("hidden");
    await this.compileAndPlace(this.codeSpec({ preview: "none" }), null, $("#code-progress"), $("#code-insert"), "scene");
  },
  async savePreset() {
    const name = prompt("Save as preset. File name (letters, digits, _):", "my_preset");
    if (!name) return;
    try {
      const r = await API.savePreset(name, $("#code-editor").value);
      const errs = Object.entries(r.errors || {});
      if (errs.length) { this.notice(`Saved ${r.saved}, but it did not load: ${esc(errs.map(([f, e]) => e).join("; "))}`, "bad"); return; }
      this.catalog = null;
      await this.connect();
      this.notice(`Saved ${r.saved}. It is in the Gallery under its category and under Mine.`, "ok");
    } catch (e) { this.notice(esc(e.message), "bad"); }
  },

  // ------------------------------------------------------------------ slide: the animation in view, as code
  bindSlide() {
    const ed = $("#slide-editor");
    ed.addEventListener("input", () => this.slideDirty());
    ed.addEventListener("keydown", (e) => {
      if (e.key === "Tab") { e.preventDefault(); ed.setRangeText("    ", ed.selectionStart, ed.selectionEnd, "end"); this.slideDirty(); }
    });
    $$("#slide-empty [data-go]").forEach((b) => { b.onclick = () => this.show(b.dataset.go); });
    $("#slide-update").onclick = () => this.updateSlide();
    $("#slide-preview").onclick = () => this.previewSlide();
    $("#slide-revert").onclick = () => { ed.value = this.sv.original; this.slideDirty(); };
    $("#slide-follow").onclick = () => { ed.value = this.sv.original; this.slideDirty(); this.sv.selKey = null; this.syncSlide(); };
    $("#slide-form").onclick = () => this.sv.scene && this.editScene(this.sv.scene);
  },
  /** Follow the slide in view: Office's selection event, plus a slow poll while the Slide tab shows. */
  trackSelection() {
    let t = null;
    const later = () => { clearTimeout(t); t = setTimeout(() => this.view === "slide" && this.syncSlide(), 150); };
    PPT.onSelectionChanged(later);
    setInterval(() => { if (this.view === "slide" && !document.hidden) this.syncSlide(); }, 2000);
  },
  isDirty() { return $("#slide-editor").value !== this.sv.original; },
  slideDirty() {
    const dirty = this.isDirty();
    $("#slide-update").disabled = !dirty || this.busy;
    $("#slide-revert").disabled = !dirty;
    $("#tab-slide").textContent = dirty ? "Slide •" : "Slide";
    if (!dirty) $("#slide-moved").classList.add("hidden");
  },
  async syncSlide() {
    if (!this.inPPT || this.sv.syncing || this.busy) return;
    this.sv.syncing = true;
    try {
      const { ids, scenes } = await PPT.selectedScenes();
      const key = ids.join(",");
      if (key === this.sv.selKey) return;
      this.sv.selKey = key;
      const current = scenes.find((s) => s.uid === this.sv.uid);
      if (this.isDirty() && this.sv.uid && !current) { $("#slide-moved").classList.remove("hidden"); return; }
      $("#slide-moved").classList.add("hidden");
      if (!scenes.length) return this.showSlideEmpty(ids.length ? "This slide has no Manim animation." : null);
      const sc = current || scenes[0];
      this.renderSlidePick(scenes, sc);
      const pos = sc.slides.findIndex((x) => ids.includes(x.id));
      this.sv.keep = Math.max(0, pos);
      if (sc.uid !== this.sv.uid) await this.loadSlideScene(sc);
      else this.sv.scene = sc;
      this.setSlideWhere(sc);
    } catch (e) {
      this.notice("Could not read the selection: " + esc(e.message), "bad");
    } finally { this.sv.syncing = false; }
  },
  showSlideEmpty(text) {
    Object.assign(this.sv, { uid: null, scene: null, original: "" });
    $("#slide-editor").value = "";
    this.slideDirty();
    $("#slide-body").classList.add("hidden");
    $("#slide-empty").classList.remove("hidden");
    $("#slide-empty-text").textContent = text || "Select a slide made with Manim to see and edit its code here.";
  },
  renderSlidePick(scenes, sc) {
    const pick = $("#slide-pick");
    pick.innerHTML = "";
    pick.classList.toggle("hidden", scenes.length < 2);
    if (scenes.length < 2) return;
    scenes.forEach((s) => pick.append(el("button", { class: "chip", "aria-pressed": String(s.uid === sc.uid),
      text: `${s.values.title || s.name} (${s.first === s.last ? s.first : s.first + "–" + s.last})`,
      onclick: async () => {
        if (s.uid === this.sv.uid) return;
        if (this.isDirty() && !confirm("Discard your edits to this animation's code?")) return;
        this.renderSlidePick(scenes, s);
        await this.loadSlideScene(s);
        this.setSlideWhere(s);
      } })));
  },
  setSlideWhere(sc) {
    const n = sc.slides.length;
    const from = sc.kind === "preset" ? `from the ${(this.byId[sc.preset] || {}).name || sc.preset} preset` : "from code";
    $("#slide-where").textContent = `${n === 1 ? "Slide " + sc.first : `Slides ${sc.first}–${sc.last}`} · ${from}` +
      (n > 1 ? ` · you are on step ${this.sv.keep + 1} of ${n}` : "");
  },
  async loadSlideScene(sc) {
    Object.assign(this.sv, { uid: sc.uid, scene: sc });
    $("#slide-empty").classList.add("hidden");
    $("#slide-body").classList.remove("hidden");
    $("#slide-error").classList.add("hidden");
    $("#slide-stage").classList.add("hidden");
    $("#slide-name").textContent = sc.values.title || sc.name;
    $("#slide-form").classList.toggle("hidden", sc.kind !== "preset");
    const ed = $("#slide-editor");
    ed.value = "# Loading this animation's code…";
    ed.disabled = true;
    try {
      if (sc.kind === "preset") {
        await this.waitCatalog();
        const r = await API.sceneSource(sc.preset, sc.values);
        this.sv.original = r.source;
        this.sv.sceneName = r.scene;
      } else {
        this.sv.original = await gunzipB64(sc.sourceGz);
        this.sv.sceneName = sc.scene || null;
        if (!this.sv.original) throw new Error("This animation has no code stored in it (its metadata was removed).");
      }
      ed.value = this.sv.original;
      ed.disabled = false;
    } catch (e) {
      this.sv.original = "";
      ed.value = "";
      $("#slide-error").textContent = e.message;
      $("#slide-error").classList.remove("hidden");
    }
    this.slideDirty();
  },
  slideSpec(extra) {
    const sc = this.sv.scene;
    const source = $("#slide-editor").value;
    const name = this.sv.sceneName && new RegExp(`^class ${this.sv.sceneName}\\b`, "m").test(source) ? this.sv.sceneName : null;
    const opts = { pacing: (sc.options || {}).pacing || (sc.kind === "preset" ? "markers" : "click"), ...extra };
    if (this.slide) { opts.slide_w = this.slide.w; opts.slide_h = this.slide.h; }
    return { kind: "code", source, scene: name, values: {}, theme: this.sceneTheme(sc), options: opts };
  },
  async previewSlide() {
    if (!this.sv.scene) return;
    const err = $("#slide-error");
    err.classList.add("hidden");
    $("#slide-stage").classList.remove("hidden");
    $("#slide-busy").classList.remove("hidden");
    try {
      const job = await API.run({ ...this.slideSpec({ preview: "still", compile: false }), group: `${PANEL}:slide-preview` });
      $("#slide-img").src = job.result.still;
    } catch (e) {
      err.textContent = e.message + (e.detail ? "\n\n" + e.detail : "");
      err.classList.remove("hidden");
      $("#slide-stage").classList.add("hidden");
    } finally { $("#slide-busy").classList.add("hidden"); }
  },
  async updateSlide() {
    const sc = this.sv.scene;
    if (!sc || this.busy || !this.isDirty()) return;
    const err = $("#slide-error"), bar = $("#slide-progress"), fill = bar.firstElementChild, btn = $("#slide-update");
    err.classList.add("hidden");
    this.busy = true;
    btn.disabled = true;
    bar.classList.remove("hidden");
    try {
      const job = await API.run(this.slideSpec({ preview: "none" }),
        (j) => { fill.style.width = `${Math.round((j.progress || 0) * 90)}%`; btn.textContent = STAGES[j.stage] || "Working…"; });
      btn.textContent = "Placing slides…";
      const { pptx_b64, report } = await API.pptx(job.id);
      await PPT.replace(sc, pptx_b64, this.sv.keep);
      fill.style.width = "100%";
      this.sv.original = $("#slide-editor").value;
      Object.assign(this.sv, { uid: null, selKey: null });
      this.notice(`Updated: ${report.slides} slides replace the old ones.`, "ok");
    } catch (e) {
      err.textContent = e.message + (e.detail ? "\n\n" + e.detail : "");
      err.classList.remove("hidden");
    } finally {
      this.busy = false;
      btn.textContent = "Update slides";
      this.slideDirty();
      setTimeout(() => { bar.classList.add("hidden"); fill.style.width = "0"; }, 600);
      if (this.view === "slide") this.syncSlide();
    }
  },

  // ------------------------------------------------------------------ deck
  bindDeck() {
    $("#deck-refresh").onclick = () => this.refreshDeck();
    $("#deck-update-all").onclick = () => this.updateAll();
    $("#deck-strip").onclick = async () => {
      if (!confirm("Remove the data that makes these animations editable? They keep playing, but Edit and Re-render will no longer find them.")) return;
      const n = await PPT.removeMetadata();
      this.notice(`Removed ${n} metadata entries.`, "ok");
      this.refreshDeck();
    };
  },
  async refreshDeck() {
    if (!this.inPPT) return;
    const list = $("#deck-list");
    list.innerHTML = "<p class='hint'>Reading slides…</p>";
    try {
      this.scenes = await PPT.scenes();
    } catch (e) { list.innerHTML = ""; this.notice("Could not read the slides: " + esc(e.message), "bad"); return; }
    list.innerHTML = "";
    $("#deck-sub").textContent = this.scenes.length ? `${this.scenes.length} animations, in slide order.` : "No Manim animations in this presentation yet.";
    const deckKey = JSON.stringify(this.deckTheme || { name: "deck" });
    this.scenes.forEach((sc) => {
      const stale = (sc.theme || {}).name === "deck" && this.deckTheme && JSON.stringify(sc.theme) !== deckKey;
      const known = sc.kind !== "preset" || this.byId[sc.preset];
      list.append(el("div", { class: "scene" },
        el("div", { class: "top" }, el("span", { class: "nm", text: sc.values.title || sc.name }),
          el("span", { class: "where", text: sc.first === sc.last ? `slide ${sc.first}` : `slides ${sc.first}–${sc.last}` })),
        el("div", { class: "tags", text: sc.kind === "preset" ? `${(this.byId[sc.preset] || {}).name || sc.preset}` : `Code: ${sc.scene}` }),
        !sc.complete ? el("div", { class: "warn", text: "Some of its slides were deleted or moved; Update rebuilds it whole." }) : null,
        stale ? el("div", { class: "warn", text: "Drawn with a different theme than the presentation's current one." }) : null,
        !known ? el("div", { class: "warn", text: `Preset '${sc.preset}' is not installed here.` }) : null,
        el("div", { class: "row" },
          el("button", { class: "btn small", text: "Edit", disabled: !known, onclick: () => this.editScene(sc) }),
          el("button", { class: "btn small", text: "Re-render", disabled: !known, onclick: () => this.rerender([sc]) }),
          el("button", { class: "btn small", text: "Select", onclick: () => PPT.selectSlides(sc.slides.map((s) => s.id)) }),
          el("button", { class: "btn small danger", text: "Delete", onclick: async () => {
            if (confirm(`Delete slides ${sc.first}–${sc.last}?`)) { await PPT.deleteScene(sc); this.refreshDeck(); } } }))));
    });
  },
  async editScene(sc) {
    if (sc.kind === "preset") return this.openPreset(sc.preset, sc.values, sc);
    $("#code-editor").value = await gunzipB64(sc.sourceGz);
    $("#code-scene").value = sc.scene;
    this.show("code");
    this.notice("This animation was made from code. Edit it here and Insert; then delete the old slides from the Deck view.");
  },
  async rerender(list) {
    const bar = $("#deck-progress"), fill = bar.firstElementChild;
    bar.classList.remove("hidden");
    let done = 0, failed = [];
    for (const sc of list) {
      try {
        const spec = sc.kind === "preset"
          ? { kind: "preset", preset: sc.preset, values: sc.values, theme: this.sceneTheme(sc),
              options: { pacing: sc.options.pacing || "markers", slide_w: (this.slide || {}).w, slide_h: (this.slide || {}).h, preview: "none" } }
          : { kind: "code", source: await gunzipB64(sc.sourceGz), scene: sc.scene, values: {}, theme: this.sceneTheme(sc),
              options: { pacing: sc.options.pacing || "click", slide_w: (this.slide || {}).w, slide_h: (this.slide || {}).h, preview: "none" } };
        const job = await API.run(spec, (j) => { fill.style.width = `${Math.round(((done + (j.progress || 0)) / list.length) * 100)}%`; });
        const { pptx_b64 } = await API.pptx(job.id);
        await PPT.replace(sc, pptx_b64);
      } catch (e) { failed.push(`${sc.name} (slide ${sc.first}): ${e.message}`); }
      done++;
    }
    fill.style.width = "100%";
    setTimeout(() => { bar.classList.add("hidden"); fill.style.width = "0"; }, 600);
    this.notice(failed.length ? `Re-rendered ${done - failed.length} of ${done}. Failed: ${esc(failed.join("; "))}` : `Re-rendered ${done} animations.`, failed.length ? "bad" : "ok");
    this.refreshDeck();
  },
  async updateAll() {
    const scenes = await PPT.scenes();
    if (!scenes.length) return this.notice("No animations to re-render.");
    if (!confirm(`Re-render all ${scenes.length} animations? Ones that follow the presentation's theme pick up its current colours, and all fit the current slide size. Each one's slides are replaced.`)) return;
    await this.rerender(scenes);
  },

  // ------------------------------------------------------------------ settings & theme
  bindSettings() {
    $("#set-match").onclick = () => this.matchTheme();
    $("#set-upload").onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const b64 = PPT.bytesToB64(new Uint8Array(await f.arrayBuffer()));
      await this.applyTheme(await API.theme(b64));
    };
    $("#set-preview").value = store.get("livePreview", "still");
    $("#set-preview").onchange = (e) => store.set("livePreview", e.target.value);
    $("#set-url").value = localStorage.getItem("m2p.helper") || "";
    $("#set-save").onclick = () => {
      const u = $("#set-url").value.trim();
      u ? localStorage.setItem("m2p.helper", u) : localStorage.removeItem("m2p.helper");
      const t = $("#set-token").value.trim();
      if (t) API.setToken(t);
      this.catalog = null;
      this.connect();
    };
  },
  async matchTheme() {
    if (!this.inPPT) return;
    this.notice("Reading the presentation's theme…");
    try {
      const b64 = await PPT.fileBase64();
      await this.applyTheme(await API.theme(b64));
    } catch (e) { this.notice("Could not read the theme: " + esc(e.message), "bad"); }
  },
  async applyTheme(r) {
    this.deckTheme = r.theme;
    this.slide = r.slide;
    if (this.inPPT) { await PPT.docSettings.set("m2p.theme", r.theme); await PPT.docSettings.set("m2p.slide", r.slide); }
    else { store.set("studioTheme", r.theme); store.set("studioSlide", r.slide); }
    $("#opt-theme").value = "deck";
    store.set("look", "deck");
    this.updateThemeHelp();
    if (this.preset) { this.renderForm(); this.schedulePreview(0); }
    this.notice(`Theme read: ${r.theme.background} background, accents ${r.theme.accents.slice(0, 3).join(", ")}…; ` +
      `slides ${(r.slide.w / 914400).toFixed(2)} × ${(r.slide.h / 914400).toFixed(2)} in.`, "ok");
  },

  // ------------------------------------------------------------------ ribbon commands (shared runtime)
  registerCommands() {
    if (typeof Office === "undefined" || !Office.actions || !Office.actions.associate) return;
    const wrap = (fn) => async (event) => {
      try { if (Office.addin && Office.addin.showAsTaskpane) await Office.addin.showAsTaskpane(); await fn(); }
      catch (e) { this.notice(esc(e.message), "bad"); }
      finally { if (event && event.completed) event.completed(); }
    };
    const cmds = window.M2P_COMMANDS || { presets: [], categories: [] };
    const assoc = (name, fn) => { try { Office.actions.associate(name, wrap(fn)); } catch (e) { /* duplicate */ } };
    assoc("showGallery", () => { this.cat = "All"; this.renderChips && this.catalog && this.renderChips(); this.show("gallery"); });
    assoc("showCode", () => this.show("code"));
    assoc("showSlide", () => this.show("slide"));
    assoc("showDeck", () => this.show("deck"));
    assoc("showSettings", () => this.show("settings"));
    assoc("matchTheme", () => { this.show("settings"); return this.matchTheme(); });
    assoc("editSelected", () => this.editSelected());
    assoc("rerenderAll", () => { this.show("deck"); return this.updateAll(); });
    assoc("rerenderSelected", async () => { const sc = await PPT.selectedScene(); if (!sc) throw new Error("Select a slide of a Manim animation first."); this.show("deck"); return this.rerender([sc]); });
    (cmds.categories || []).forEach((c, i) => assoc(`cat${i}`, () => { this.cat = c; if (this.catalog) { this.renderChips(); this.renderGallery(); } this.show("gallery"); }));
    (cmds.presets || []).forEach((id) => assoc(`p_${id}`, async () => { await this.waitCatalog(); this.openPreset(id); }));
  },
  async waitCatalog() { for (let i = 0; i < 100 && !this.catalog; i++) await new Promise((r) => setTimeout(r, 100)); },
  async editSelected() {
    const sc = await PPT.selectedScene();
    if (!sc) { this.notice("Select one of the slides of a Manim animation, then press Edit selected."); return; }
    await this.waitCatalog();
    return this.editScene(sc);
  },
};

const BLANK_SCENE = `from manim import *


class MyScene(Scene):
    def construct(self):
        ax = Axes(x_range=[-3, 3], y_range=[-2, 2])
        graph = ax.plot(lambda x: np.sin(2 * x), color=BLUE)
        self.play(Create(ax))
        self.play(Create(graph), run_time=2)
`;

function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]); }
function isDark(hex) {
  if (!hex) return false;
  const h = hex.replace("#", ""); const r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 110;
}
function download(b64, filename) {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.presentationml.presentation" }));
  const a = el("a", { href: url, download: filename });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
async function gunzipB64(b64) {
  if (!b64) return "";
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  return await new Response(stream).text();
}

window.App = App;
document.addEventListener("DOMContentLoaded", () => App.init());

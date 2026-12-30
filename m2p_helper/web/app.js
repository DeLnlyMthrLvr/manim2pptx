/* manim2pptx task pane: gallery, generated forms, live preview, insert/update, code, deck, settings.
 * Runs in PowerPoint (with Office.js), next to LibreOffice Impress in a window of its own, and in a plain
 * browser tab as the "studio". `PPT` stands for the presentation in either app (ppt.js, impress.js). */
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
/** Ask in the panel: resolves to the chosen button's value, or null (Escape, or a click outside).
 *  `body`: text or nodes. buttons: [{label, value, kind: "primary" | "danger"}]. */
function ask(title, body, buttons) {
  const box = $("#ask");
  $("#ask-title").textContent = title;
  const b = $("#ask-body");
  b.replaceChildren(...[body].flat().map((x) => (typeof x === "string" ? el("p", { text: x }) : x)));
  return new Promise((resolve) => {
    const done = (v) => { box.classList.add("hidden"); document.removeEventListener("keydown", key); resolve(v); };
    const key = (e) => { if (e.key === "Escape") done(null); };
    $("#ask-buttons").replaceChildren(...buttons.map((x) =>
      el("button", { class: `btn small ${x.kind || ""}`, text: x.label, onclick: () => done(x.value) })));
    box.onclick = (e) => { if (e.target === box) done(null); };
    document.addEventListener("keydown", key);
    box.classList.remove("hidden");
    const first = $("#ask-buttons .primary") || $("#ask-buttons button");
    if (first) first.focus();
  });
}
/** Ask for a line of text in the panel; null if cancelled. */
async function askText(title, text, value = "") {
  const input = el("input", { type: "text", value, class: "ask-input", "aria-label": title });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") $("#ask-buttons .primary").click(); });
  setTimeout(() => { input.focus(); input.select(); }, 0);
  const ok = await ask(title, [text, input], [{ label: "Cancel", value: false }, { label: "Save", value: true, kind: "primary" }]);
  return ok ? input.value.trim() : null;
}
const yes = async (title, text, label = "OK", kind = "primary") =>
  (await ask(title, text, [{ label: "Cancel", value: false }, { label, value: true, kind }])) === true;

const store = {
  get(k, d) { try { const v = localStorage.getItem("m2p." + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("m2p." + k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
};

// Jobs in one group replace each other while queued; the id keeps two open panels from cancelling each other's.
const PANEL = Math.random().toString(36).slice(2, 10);
const GROUP_ORDER = ["Basic", "Custom", "Style", "Camera", "Timing", "Advanced", "Slide"];
const STAGES = { queued: "Waiting for a worker…", starting: "Starting…", preparing: "Preparing…", recording: "Recording the animation…",
                 preview: "Drawing the preview…", compiling: "Building slides…", done: "Done" };
/** What a job is doing, for a button or status line: "recording:5" -> "Recording step 5…". */
function stageText(stage, other = "Working…") {
  const [name, at] = String(stage || "").split(":");
  if (at && name === "recording") return `Recording step ${at}…`;
  if (at && name === "compiling") return `Building slides, step ${at}…`;
  return STAGES[name] || other;
}

const App = {
  catalog: null, byId: {}, preset: null, values: {}, errors: {}, editing: null,
  studio: false, deckTheme: null, slide: null, previewCtl: null, busy: false,
  sv: { uid: null, scene: null, original: "", sceneName: null, keep: 0, selKey: null, syncing: false,
        mode: "step", edits: new Map(), allText: null, region: null, link: null, base: "", map: null },

  // ------------------------------------------------------------------ start-up
  trustedUids: new Set(), // animations whose stored code you agreed to run, this session

  async init() {
    $("#form").addEventListener("submit", (e) => e.preventDefault()); // Enter in a field must not submit
    this.studio = new URLSearchParams(location.search).has("studio");
    this.words = [];
    const words = () => this.words, submit = () => this.submit();
    this.ed = {
      code: codeEditor("#code-editor", { words, onSubmit: submit }),
      slide: codeEditor("#slide-editor", { words, onSubmit: submit }),
      values: codeEditor("#slide-values", { words, onSubmit: submit }),
    };
    this.bindTabs();
    this.bindForm();
    this.bindCode();
    this.bindDeck();
    this.bindSettings();
    this.bindSlide();
    document.addEventListener("keydown", (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.key !== "Enter" || e.defaultPrevented) return; // the code editors handle their own
      e.preventDefault();
      this.submit();
    });
    const info = await PPT.ready().catch(() => ({ host: null }));
    this.inPPT = PPT.inPowerPoint();
    $("#opt-theme").value = store.get("look", this.inPPT ? "deck" : "dark");
    if (this.inPPT) {
      $("#tab-slide").classList.remove("hidden");
      const look = () => { this.deckTheme = PPT.docSettings.get("m2p.theme"); this.slide = PPT.docSettings.get("m2p.slide"); };
      look();
      const readLook = async () => { // Impress tells its look at once, so there is no need to ask for it
        if (PPT.app !== "Impress" || this.deckTheme) return;
        const r = await PPT.theme().catch(() => null);
        if (!r || this.deckTheme) return;
        Object.assign(this, { deckTheme: r.theme, slide: r.slide });
        this.updateThemeHelp();
        if (this.pal) this.renderPalettes();
        if (this.preset) this.schedulePreview(0);
      };
      readLook();
      PPT.onSwitched(() => { // next to Impress the panel stays open while you change presentations
        look();
        readLook();
        this.footerSig = null;
        this.editing = null;
        $("#editing").classList.add("hidden");
        this.updateThemeHelp();
        this.renderPalettes();
        if (this.view === "deck") this.refreshDeck();
      });
      $("#set-footer").classList.toggle("hidden", !PPT.syncFooter);
      if (!PPT.supported()) this.notice("This PowerPoint is too old for the add-in's slide commands (PowerPoint API 1.5). Use Microsoft 365, or the studio in a browser.", "bad");
    } else {
      this.studio = true;
      document.title = "Manim studio";
      $("#tab-deck").classList.add("hidden");
      $("#set-match").classList.add("hidden");
      $("#set-upload-label").classList.remove("hidden");
      $("#btn-insert").textContent = "Download .pptx";
      $("#code-insert").textContent = "Download .pptx";
      for (const b of [$("#btn-odp"), $("#code-odp")]) { b.classList.remove("hidden"); b.title = "An .odp file for LibreOffice Impress"; }
      $("#insert-info").textContent = "Ctrl+Enter downloads. Open the file and copy the slides into your deck, or use the add-in inside PowerPoint.";
      this.deckTheme = store.get("studioTheme", null);
      this.slide = store.get("studioSlide", null);
    }
    this.followTheme();
    if (this.inPPT) setInterval(() => this.syncFooter(), 3000); // slides added, moved or deleted by hand
    this.registerCommands();
    this.updateThemeHelp();
    await this.connect();
    const hash = new URLSearchParams(location.hash.slice(1));
    if (hash.get("preset")) this.openPreset(hash.get("preset"));
    else if (hash.get("view")) this.show(hash.get("view"));
    else if (this.inPPT) this.show("slide");
    if (this.inPPT) this.trackSelection();
  },

  /** Ctrl/Cmd+Enter: the main action of the view in front. */
  submit() {
    if (this.view === "form") this.insert();
    else if (this.view === "slide") this.updateSlide();
    else if (this.view === "code") this.codeJob("still");
  },

  async connect() {
    const st = $("#status");
    try {
      const h = await API.health();
      const inst = h.install || {};
      $("#set-helper").textContent = `Helper ${h.version}${inst.commit ? " (git " + inst.commit + ")" : ""}, Manim ${h.manim}, ` +
        `Python ${h.python}; ${h.workers.length} workers.` + (inst.source ? ` Code: ${inst.source}.` : "");
      if (inst.frozen && !this.warnedFrozen) {
        this.warnedFrozen = true;
        this.notice(`The helper runs a frozen copy of your code, so <code>git pull</code> does not reach it. ` +
          `In a terminal, run <code>m2p restart</code> once.`, "bad");
      }
      if (h.behind && !this.warnedBehind) {
        this.warnedBehind = true;
        this.notice("The helper is still running the code from before your last <code>git pull</code>, so new " +
          "features are missing. In a terminal, run <code>m2p restart</code>.", "bad");
      }
      const rib = (PPT.app === "PowerPoint" && h.ribbon) || {};
      if (rib.state === "waiting" && !this.warnedRibbon) {
        this.warnedRibbon = true;
        this.notice("The Manim tab has new buttons. Quit PowerPoint completely (Cmd+Q on a Mac) and open it again " +
          "to see them: the helper refreshes the tab while PowerPoint is closed.");
      } else if (rib.state === "failed" && !this.warnedRibbonFail) {
        this.warnedRibbonFail = true;
        this.notice(`The Manim tab could not be refreshed: ${esc(rib.message)} Run <code>m2p restart</code> in a terminal.`, "bad");
      }
      if (!this.pal) {
        try { this.pal = await API.palettes(); } catch (e) { this.pal = { builtin: [], custom: [], fonts: [] }; }
        this.renderLookOptions();
        this.renderPalettes();
        this.renderFontSelect();
      }
      if (!this.catalog) {
        this.catalog = await API.presets();
        API.completions().then((r) => { this.words = r.words || []; }).catch(() => {});
        this.catalog.presets.forEach((p) => { this.byId[p.id] = p; });
        $("#set-userdir").textContent = this.catalog.user_dir;
        this.renderChips();
        this.renderGallery();
        this.renderTemplates();
        const errs = Object.entries(this.catalog.user_errors || {});
        if (errs.length) this.notice(`Some of your presets did not load: ${esc(errs.map(([f, e]) => f + ": " + e).join("; "))}`, "bad");
      }
      st.className = h.ready ? "ok" : "busy"; // "ready" only once the catalog is in
      $("#status-text").textContent = h.ready ? "ready" : "starting…";
      if (!h.ready) setTimeout(() => this.connect(), 1500);
      else if ($("#notice").dataset.kind === "offline") this.clearNotice();
    } catch (e) {
      st.className = "bad";
      $("#status-text").textContent = "offline";
      this.notice(e.status === 401 ? "The add-in was opened without its key, or with an old one. " + (PPT.app === "Impress" ?
        "Run <code>m2p restart</code> in a terminal and restart LibreOffice." : "Quit PowerPoint completely and " +
        "open it again (the helper refreshes the Manim tab while it is closed); in a browser, use <code>m2p open</code>.") :
        "The Manim helper is not running. Start it from a terminal with <code>m2p restart</code>, then press Retry.", "bad", "offline",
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
    $$("#tabs button").forEach((b) => b.addEventListener("click", () => this.openTab(b.dataset.view)));
    $("#status").addEventListener("click", () => this.connect());
  },
  /** A tab click. The Gallery tab comes back to the animation you had open; clicked again while it shows
   *  (like ←), it goes to the list. */
  openTab(view) {
    if (view === "gallery" && this.view !== "form" && this.galleryPage === "form" && this.preset) view = "form";
    this.show(view);
  },
  show(view) {
    if (view === "form" || view === "gallery") this.galleryPage = view === "form" ? "form" : "list";
    this.view = view;
    const tab = view === "form" ? "gallery" : view; // a preset's form is a page of the gallery, not a tab
    $$("#tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === tab)));
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
    if (view === "deck") this.refreshDeck();
    if (view === "slide") { this.sv.selKey = null; this.syncSlide(); }
    if (view === "gallery") setTimeout(() => $("#search").focus(), 0);
  },

  /** Light or dark like PowerPoint around it, and keep following when that changes. Office's own theme
   *  comes first (it can differ from the system's); the change event isn't sent by every PowerPoint, so the
   *  theme is also checked every two seconds; outside Office, or if Office says nothing, the system setting. */
  /** This presentation's id (kept in it) and name: VS Code gets the folder of this presentation's code only. */
  async deckRef() {
    let id = PPT.docSettings.get("m2p.deckId");
    if (typeof id !== "string" || !/^[a-z0-9]{6,16}$/.test(id)) {
      id = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => "abcdefghijklmnopqrstuvwxyz0123456789"[b % 36]).join("");
      await PPT.docSettings.set("m2p.deckId", id);
    }
    return { deck: id, deck_title: PPT.title() || "presentation" };
  },

  // ---- footer and slide numbers (stored in the presentation, kept in step with its slides)
  footerConfig() {
    const c = (this.inPPT && PPT.docSettings.get("m2p.footer")) || {};
    return { text: typeof c.text === "string" ? c.text : "", numbers: !!c.numbers, skipFirst: c.skipFirst !== false };
  },
  /** Bring every slide's footer up to date; `force` after a settings change, else only when the slides changed
   *  (checked every few seconds, and right after the add-in adds or removes slides). */
  async syncFooter(force = false) {
    if (!this.inPPT || !PPT.supported() || !PPT.syncFooter || this.footerBusy) return;
    const cfg = this.footerConfig();
    let ids;
    try { ids = (await PPT.slideIds()).join(","); } catch (e) { return; }
    const sig = JSON.stringify([ids, cfg, this.fontChoice()]);
    if (!force && sig === this.footerSig) return;
    if (!cfg.text && !cfg.numbers && !this.footerSig && !force) { this.footerSig = sig; return; } // never used here
    this.footerBusy = true;
    try {
      if (!this.slide) { // the slide size, read once from the file
        this.slide = await PPT.slideSize();
        await PPT.docSettings.set("m2p.slide", this.slide);
      }
      const muted = {};
      (await PPT.scenes()).forEach((sc) => { if (sc.theme && /^#[0-9a-f]{6}$/i.test(sc.theme.muted || "")) muted[sc.uid] = sc.theme.muted; });
      const plain = (this.deckTheme && this.deckTheme.muted) || "#8C8C8C";
      await PPT.syncFooter({ ...cfg, slide: this.slide, font: this.fontChoice() || (this.deckTheme && this.deckTheme.font) || "",
                             colour: (uid) => (uid && muted[uid]) || plain });
      this.footerSig = sig;
    } catch (e) {
      if (force) this.notice("The footer could not be updated: " + esc(e.message || String(e)), "bad");
    } finally { this.footerBusy = false; }
  },

  followTheme() {
    const media = matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const o = this.inPPT ? PPT.isDark() : null;
      document.documentElement.classList.toggle("dark", o === null ? media.matches : o);
    };
    apply();
    media.addEventListener("change", apply);
    if (this.inPPT) {
      PPT.onThemeChanged(apply);
      setInterval(apply, 2000);
    }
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
    if (!p) { this.notice(`Unknown animation '${esc(id)}'. Is it one of your presets that failed to load?`, "bad"); return; }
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
    this.slidesTheme = null;
    if (editing && editing.theme && editing.theme.name && editing.theme.name !== "deck") {
      // its own palette if this computer has it, else exactly the colours stored in its slides
      if (!this.palette(editing.theme.name)) this.slidesTheme = editing.theme;
    }
    this.renderLookOptions();
    if (editing && editing.theme) $("#opt-theme").value = !editing.theme.name || editing.theme.name === "deck" ? "deck" : this.slidesTheme ? "slides" : editing.theme.name;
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
    $("#btn-odp").onclick = () => this.insert({ app: "impress" });
    $("#btn-cancel").onclick = () => { if (this.insertCtl) this.insertCtl.abort(); };
    $("#opt-pacing").value = store.get("pacing", "markers");
    $("#opt-theme").value = store.get("look", this.inPPT ? "deck" : "dark");
    $("#opt-pacing").addEventListener("change", (e) => store.set("pacing", e.target.value));
    $("#opt-theme").addEventListener("change", (e) => { // a new animation's choice becomes the default
      if (!this.editing && e.target.value !== "slides") { store.set("look", e.target.value); this.renderPalettes(); } });
  },

  /** The theme sent with a job: the presentation's, or a palette with all its colours (so the slides keep
   *  them, and re-render the same where that palette doesn't exist), with the chosen font. */
  themeFor() {
    const look = $("#opt-theme").value;
    let t;
    if (look === "deck") t = { ...(this.deckTheme || { name: "deck" }) };
    else if (look === "slides" && this.slidesTheme) t = { ...this.slidesTheme };
    else {
      const p = this.palette(look);
      t = p ? { name: p.id, background: p.background, text: p.text, muted: p.muted, grid: p.grid, accents: [...p.accents] } : { name: look };
    }
    const font = this.fontChoice();
    if (font) Object.assign(t, { font, title_font: font });
    return t;
  },
  palette(id) {
    const pal = this.pal || { builtin: [], custom: [] };
    return [...pal.builtin, ...pal.custom].find((p) => p.id === id) || null;
  },
  fontChoice() {
    const f = store.get("font", "");
    return f === "__other" ? store.get("fontOther", "").trim() : f;
  },
  renderLookOptions() {
    const sel = $("#opt-theme");
    const was = sel.value || store.get("look", this.inPPT ? "deck" : "dark");
    const pal = this.pal || { builtin: [], custom: [] };
    const opt = (value, text) => el("option", { value, text });
    const groups = [opt("deck", "Match this presentation")];
    if (this.slidesTheme) groups.push(opt("slides", `As on its slides (${this.slidesTheme.name})`));
    if (pal.builtin.length) groups.push(el("optgroup", { label: "Palettes" }, ...pal.builtin.map((p) => opt(p.id, p.label))));
    if (pal.custom.length) groups.push(el("optgroup", { label: "My palettes" }, ...pal.custom.map((p) => opt(p.id, p.label))));
    sel.replaceChildren(...groups);
    sel.value = [...sel.options].some((o) => o.value === was) ? was : "deck";
  },
  swatch(p) {
    return el("span", { class: "pal-swatch", style: `background:${p.background}`, title: p.label },
      ...p.accents.slice(0, 4).map((a) => el("i", { style: `background:${a}` })));
  },
  /** The palettes in Settings: the one in use for new animations is marked; Use makes another the default. */
  renderPalettes() {
    const pal = this.pal || { builtin: [], custom: [] };
    const current = store.get("look", this.inPPT ? "deck" : "dark");
    const use = (id) => el("button", { class: "btn small", text: "Use", title: "Use for new animations", onclick: () => this.useLook(id) });
    const row = (p, extra) => el("div", { class: "pal-row" + (p.id === current ? " current" : "") },
      p.accents ? this.swatch(p) : el("span", { class: "pal-swatch", text: "Aa" }), el("span", { class: "name", text: p.label }),
      p.id === current ? el("span", { class: "in-use", text: "In use" }) : use(p.id), ...extra);
    const edit = (p) => el("button", { class: "btn small", text: "Edit", onclick: () => this.editPalette(p) });
    const copy = (p) => el("button", { class: "btn small", text: "Copy", title: "Start a palette of your own from this one",
      onclick: () => this.editPalette({ ...p, id: null, label: `${p.label} (mine)` }) });
    const rows = pal.custom.map((p) => row(p, [edit(p)])).concat(pal.builtin.map((p) => row(p, [copy(p)])));
    if (this.inPPT) rows.unshift(row({ id: "deck", label: "Match this presentation", ...(this.deckTheme || {}) }, []));
    $("#pal-list").replaceChildren(...rows);
  },
  useLook(id) {
    store.set("look", id);
    if (!this.editing) { $("#opt-theme").value = id; this.updateThemeHelp(); if (this.view === "form") { this.renderForm(); this.schedulePreview(); } }
    this.renderPalettes();
    const p = id === "deck" ? { label: "the presentation's own colours" } : this.palette(id);
    this.notice(`New animations use ${esc(p ? p.label : id)}.`, "ok");
  },
  /** The palette editor: background, text, secondary text, grid and six accents, with a live sample. */
  editPalette(p) {
    const base = p || { ...(this.palette("dark") || {}), id: null, label: "My palette" };
    const box = $("#pal-editor");
    this.palEdit = { id: base.id || null };
    $("#pal-name").value = base.label || "My palette";
    const names = [["background", "Background"], ["text", "Text"], ["muted", "Secondary text"], ["grid", "Grid lines"],
      ...[0, 1, 2, 3, 4, 5].map((i) => [`a${i}`, `Accent ${i + 1}`])];
    const value = (k) => (k[0] === "a" && k.length === 2 ? base.accents[Number(k[1])] : base[k]) || "#888888";
    $("#pal-colours").replaceChildren(...names.map(([k, label]) =>
      el("label", {}, el("input", { type: "color", value: value(k), "data-k": k, oninput: () => this.paletteSample() }), label)));
    $("#pal-delete").classList.toggle("hidden", !base.id);
    box.classList.remove("hidden");
    this.paletteSample();
    box.scrollIntoView({ block: "nearest" });
  },
  paletteFromEditor() {
    const v = (k) => $(`#pal-colours input[data-k="${k}"]`).value.toUpperCase();
    return { id: this.palEdit.id || `custom-${Date.now().toString(36)}`, label: $("#pal-name").value.trim() || "My palette",
             background: v("background"), text: v("text"), muted: v("muted"), grid: v("grid"),
             accents: [0, 1, 2, 3, 4, 5].map((i) => v(`a${i}`)) };
  },
  paletteSample() {
    const p = this.paletteFromEditor();
    $("#pal-sample").replaceChildren(el("b", { text: "Title", style: `color:${p.text}` }), el("span", { text: "note", style: `color:${p.muted}` }),
      ...p.accents.map((a) => el("i", { style: `background:${a}` })));
    $("#pal-sample").style.background = p.background;
    $("#pal-sample").style.borderColor = p.grid;
  },
  async savePalettes(custom, message) {
    try {
      this.pal.custom = (await API.savePalettes(custom)).custom;
      this.renderPalettes();
      this.renderLookOptions();
      $("#pal-editor").classList.add("hidden");
      this.notice(message, "ok");
    } catch (e) { this.notice("The palette was not saved: " + esc(e.message), "bad"); }
  },
  renderFontSelect() {
    const sel = $("#set-font");
    const fonts = (this.pal && this.pal.fonts) || [];
    sel.replaceChildren(el("option", { value: "", text: "The presentation's (or Calibri)" }),
      ...fonts.map((f) => el("option", { value: f, text: f })), el("option", { value: "__other", text: "Other…" }));
    const cur = store.get("font", "");
    sel.value = [...sel.options].some((o) => o.value === cur) ? cur : "";
    $("#set-font-other").value = store.get("fontOther", "");
    $("#set-font-other").classList.toggle("hidden", sel.value !== "__other");
  },
  /** Theme for re-rendering a scene: ones that follow the deck pick up its current theme; fixed looks stay. */
  sceneTheme(sc) {
    const t = sc.theme || {};
    return !t.name || t.name === "deck" ? (this.deckTheme || { name: "deck" }) : t;
  },
  updateThemeHelp() {
    const look = $("#opt-theme").value;
    const shown = look === "deck" ? (this.deckTheme ? { label: "This presentation", ...this.deckTheme } : null)
      : look === "slides" ? this.slidesTheme && { label: this.slidesTheme.name, ...this.slidesTheme } : this.palette(look);
    $("#look-swatch").replaceChildren(...(shown && shown.accents ? [this.swatch(shown)] : []));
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
      const job = await API.run(spec, (j) => { if (mode === "animation") this.busyStage(true, stageText(j.stage, j.stage)); }, { signal: ctl.signal });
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
  /** app: "impress" downloads the slides as an .odp file for LibreOffice Impress (studio only). */
  async insert({ asNew = false, app } = {}) {
    if (!this.preset || this.busy) return;
    if (Object.keys(this.errors).length) { this.notice("Fix the highlighted fields first.", "bad"); return; }
    store.set("values." + this.preset.id, this.values);
    await this.compileAndPlace(this.spec({ preview: "none", app }), asNew ? null : this.editing, $("#insert-progress"), app ? $("#btn-odp") : $("#btn-insert"), this.preset.id);
  },

  /** Put a rebuilt animation (a finished job) in place of its old slides, with everything you added to them.
   *  Asks before anything of yours would be lost. Returns the text for the notice, or null if you cancelled. */
  async rebuild(sc, job, keep = 0) {
    let got = null, problem = null;
    for (let tries = 0; !got && !problem; tries++) {
      try {
        const now = (await PPT.scenes()).find((s) => s.uid === sc.uid); // slides may have moved meanwhile
        if (!now) throw new Error("its slides are no longer in the presentation");
        sc = now;
        got = await PPT.additions(job, sc);
      } catch (e) { if (e.status !== 409 || tries >= 2) problem = e; }
    }
    const name = sc.values.title || sc.name;
    if (problem || got.lost.length) {
      const where = new Map();
      (problem ? [] : got.lost).forEach((x) => where.set(x.what, [...(where.get(x.what) || []), x.slide]));
      const what = [...where].map(([w, on]) => `${w} (slide${on.length > 1 ? "s" : ""} ${on.join(", ")})`);
      const choice = await ask(`Update "${name}"?`, problem
        ? [`What you added to its slides could not be read (${problem.message}), so replacing them would delete it.`]
        : ["The animation is drawn again, and this can't be kept:", el("ul", {}, ...what.map((w) => el("li", { text: w }))), "Everything else you added stays."],
      [{ label: "Cancel", value: null }, { label: problem ? "Replace, lose additions" : "Replace", value: "replace", kind: "danger" },
        { label: "Keep both versions", value: "both", kind: "primary" }]);
      if (!choice) return null;
      if (choice === "both" || problem) {
        const { slides, report } = await PPT.fetchSlides(job);
        if (choice === "replace") { await PPT.replace(sc, slides, keep); return `Updated: ${report.slides} slides replace the old ones.`; }
        await PPT.insert(got ? got.slides : slides, sc.slides[sc.slides.length - 1].id);
        return `Added ${report.slides} new slides after the old ones. Delete the version you don't need.`;
      }
    }
    await PPT.replace(sc, got.slides, keep, got.groups);
    const k = got.kept, n = (count, one, many) => (count ? [`${count} ${count === 1 ? one : many}`] : []);
    const yours = [...n(k.shapes, "shape", "shapes"), ...n(k.titles, "edited title", "edited titles"), ...n(k.notes, "page of notes", "pages of notes"),
      ...n(k.other, "slide setting", "slide settings")];
    return `Updated: ${got.report.slides} slides replace the old ones.` + (yours.length ? ` Kept what you added: ${yours.join(", ")}.` : "");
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
      const job = await API.run(spec, (j) => { fill.style.width = `${Math.round((j.progress || 0) * 90)}%`; button.textContent = stageText(j.stage); },
        { signal: this.insertCtl.signal });
      button.textContent = this.studio ? "Preparing download…" : "Placing slides…";
      fill.style.width = "100%";
      if (this.studio || !this.inPPT) {
        const impress = spec.options.app === "impress";
        const { pptx_b64, odp_b64, report } = await (impress ? API.odp : API.pptx)(job.id);
        download(pptx_b64 || odp_b64, `${name || "animation"}.${impress ? "odp" : "pptx"}`);
        this.notice(`Downloaded ${report.slides} slides (${Math.round(report.bytes / 1024)} KB).`, "ok");
      } else if (replaceScene) {
        const done = await this.rebuild(replaceScene, job);
        if (!done) return;
        this.syncFooter();
        this.editing = null;
        $("#btn-insert-new").classList.add("hidden");
        $("#editing").classList.add("hidden");
        this.notice(esc(done), "ok");
      } else {
        const { slides, report } = await PPT.fetchSlides(job);
        const ids = await PPT.insert(slides);
        this.syncFooter();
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
    this.ed.code.load(store.get("code", BLANK_SCENE));
    ed.addEventListener("input", () => store.set("code", ed.value));
    ed.addEventListener("keydown", (e) => {
      if (e.key === "Tab") { e.preventDefault(); const s = ed.selectionStart; ed.setRangeText("    ", s, ed.selectionEnd, "end"); }
    });
    $("#code-load").onclick = async () => {
      const id = $("#code-template").value;
      if (ed.value.trim() && ed.value !== BLANK_SCENE && !(await yes("Replace the code?", "The code in the editor is replaced by this template.", "Replace"))) return;
      this.ed.code.load(id ? (await API.source(id)).source : BLANK_SCENE);
      this.codeDeps = {};
      this.codeFiles = {};
      this.setCodeOrigin(null); // a template: this program's own code
      store.set("code", ed.value);
    };
    const run = (mode) => this.codeJob(mode);
    $("#code-preview").onclick = () => run("still");
    $("#code-play").onclick = () => run("animation");
    $("#code-insert").onclick = () => this.codeInsert();
    $("#code-odp").onclick = () => this.codeInsert("impress");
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
  /** Where the Code view's code came from: null (you wrote it, or a template) or an animation of the
   *  presentation, whose code runs only once you agree. Kept with the code, which survives a reload. */
  setCodeOrigin(origin) {
    this.codeOrigin = origin;
    store.set("codeOrigin", origin);
  },
  async codeAllowed() {
    const o = this.codeOrigin !== undefined ? this.codeOrigin : store.get("codeOrigin", null);
    if (!o) return true;
    return this.allowCode(o.sc, o.st || { source: $("#code-editor").value, deps: this.codeDeps || {} });
  },
  codeSpec(extra) {
    const opts = { pacing: "click", ...extra };
    if (this.slide) { opts.slide_w = this.slide.w; opts.slide_h = this.slide.h; }
    return { kind: "code", source: $("#code-editor").value, scene: $("#code-scene").value.trim() || null, trust: true,
             values: {}, theme: this.themeFor(), options: opts, deps: this.codeDeps || {}, files: this.codeFiles || {} };
  },
  async codeJob(mode) {
    const err = $("#code-error");
    err.classList.add("hidden");
    if (!(await this.codeAllowed())) return;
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
  async codeInsert(app) {
    $("#code-error").classList.add("hidden");
    if (!(await this.codeAllowed())) return;
    await this.compileAndPlace(this.codeSpec({ preview: "none", app }), null, $("#code-progress"), app ? $("#code-odp") : $("#code-insert"), "scene");
  },
  async savePreset() {
    if (!(await this.codeAllowed())) return; // saving loads it: the helper runs the file
    const name = await askText("Save as preset", "File name: letters, digits and _.", "my_preset");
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

  // ------------------------------------------------------------------ live code: the slide in view, as code
  // The code is split into regions: the values (PARAMS) and the step behind the slide in view (the lines
  // between the click points around it). Edits are kept per region of the code as it was loaded, so moving
  // between slides of one animation keeps them; Update puts the whole file back together.
  // sv.original is the code on the slides; sv.base the code the regions refer to: the same, unless the file
  // changed as a whole (saved in VS Code, or edits reaching into other slides' code). Then sv.map says where
  // each line of the slides' code went, so each slide still shows its own lines.
  bindSlide() {
    const ed = $("#slide-editor"), vals = $("#slide-values");
    ed.addEventListener("input", () => {
      if (this.sv.mode === "whole") this.sv.allText = ed.value;
      else if (this.sv.region) this.sv.edits.set(this.sv.region.key, ed.value);
      this.slideDirty();
    });
    vals.addEventListener("input", () => { this.sv.edits.set("values", vals.value); this.slideDirty(); });
    $$("#slide-empty [data-go]").forEach((b) => { b.onclick = () => this.show(b.dataset.go); });
    $("#slide-update").onclick = () => this.updateSlide();
    $("#slide-preview").onclick = () => this.previewSlide();
    $("#slide-revert").onclick = () => this.revertSlide();
    $("#slide-follow").onclick = () => { this.revertSlide(); this.sv.selKey = null; this.syncSlide(); };
    $("#slide-form").onclick = () => this.sv.scene && this.editScene(this.sv.scene);
    $("#slide-vscode").onclick = () => this.linkVSCode();
    $("#slide-unlink").onclick = () => this.unlinkVSCode();
  },
  /** Follow the slide in view: Office's selection event, plus a slow poll while the tab shows. */
  trackSelection() {
    let t = null;
    const later = () => { clearTimeout(t); t = setTimeout(() => (this.view === "slide" || this.sv.link) && this.syncSlide(), 150); };
    PPT.onSelectionChanged(later);
    setInterval(() => { if ((this.view === "slide" || this.sv.link) && !document.hidden) this.syncSlide(); }, 2000);
  },
  /** The animation's whole code: VS Code's or the All code text if set, else the loaded code with region edits. */
  fullSource() {
    const sv = this.sv;
    if (sv.allText !== null) return sv.allText;
    const lines = sv.base.split("\n");
    const regions = [];
    sv.edits.forEach((text, key) => {
      const r = key === "values" ? paramsRegion(lines) : parseKey(key);
      if (r) regions.push({ ...r, text });
    });
    regions.sort((a, b) => b.start - a.start).forEach((r) => {
      lines.splice(r.start, r.end - r.start, ...reindent(r.text, indentOf(lines, r.start, r.end)).split("\n"));
    });
    return lines.join("\n");
  },
  /** The code changed as a whole: regions now refer to `text`; edits so far are part of it. */
  rebase(text) {
    const sv = this.sv;
    Object.assign(sv, { base: text, map: text === sv.original ? null : lineMap(sv.original.split("\n"), text.split("\n")),
                        edits: new Map(), allText: null, mode: "step" });
  },
  /** A line (1-based) of the slides' code, in the code as it is now: 0 if it is gone. */
  toBase(line) {
    const sv = this.sv;
    if (!line || !sv.map) return line;
    return mapLine(sv.map, line - 1, sv.base.split("\n").length) + 1;
  },
  /** Unsaved: the code differs from the slides', or a helper module was edited (in VS Code). */
  isDirty() {
    const sv = this.sv;
    return !!sv.scene && (this.fullSource() !== sv.original || JSON.stringify(sv.deps || {}) !== (sv.depsSaved || "{}"));
  },
  slideDirty() {
    const dirty = this.isDirty();
    $("#slide-update").disabled = !dirty || this.busy;
    $("#slide-revert").disabled = !dirty || !!this.sv.link;
    $("#tab-slide").textContent = dirty ? "Live code •" : "Live code";
    if (!dirty) $("#slide-moved").classList.add("hidden");
  },
  revertSlide() {
    this.rebase(this.sv.original);
    $("#slide-error").classList.add("hidden");
    this.renderSlideCode();
    this.slideDirty();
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
      if (this.isDirty() && !current && !this.sv.link) { $("#slide-moved").classList.remove("hidden"); return; }
      $("#slide-moved").classList.add("hidden");
      if (!scenes.length) return this.showSlideEmpty(ids.length ? "This slide has no Manim animation." : null);
      const sc = current || scenes[0];
      this.renderSlidePick(scenes, sc);
      this.sv.keep = Math.max(0, sc.slides.findIndex((x) => ids.includes(x.id)));
      if (sc.uid !== this.sv.uid) await this.loadSlideScene(sc);
      else { this.sv.scene = sc; this.renderSlideCode(); }
      this.setSlideWhere(sc);
      if (this.sv.link && $("#slide-followvs").checked) this.followInVSCode();
    } catch (e) {
      this.notice("Could not read the selection: " + esc(e.message), "bad");
    } finally { this.sv.syncing = false; }
  },
  showSlideEmpty(text) {
    Object.assign(this.sv, { uid: null, scene: null, original: "", edits: new Map(), allText: null, region: null });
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
        if (this.isDirty() && !(await yes("Discard your edits?", "Your edits to this animation's code are not on the slides yet.", "Discard", "danger"))) return;
        this.renderSlidePick(scenes, s);
        await this.loadSlideScene(s);
        this.setSlideWhere(s);
      } })));
  },
  setSlideWhere(sc) {
    const n = sc.slides.length;
    const from = sc.kind === "preset" ? `from the ${(this.byId[sc.preset] || {}).name || sc.preset} preset` : "from code";
    $("#slide-where").textContent = `${n === 1 ? "Slide " + sc.first : `Slides ${sc.first}–${sc.last}`} · ${from}` +
      (n > 1 ? ` · slide ${this.sv.keep + 1} of ${n}` : "");
  },
  async loadSlideScene(sc) {
    const carry = this.sv.linkCarry; // an Update from VS Code: the new slides keep the same file
    Object.assign(this.sv, { uid: sc.uid, scene: sc, edits: new Map(), allText: null, mode: "step", linkCarry: false });
    if (this.sv.link && !carry && !$("#slide-followvs").checked) this.unlinkVSCode();
    $("#slide-empty").classList.add("hidden");
    $("#slide-body").classList.remove("hidden");
    $("#slide-error").classList.add("hidden");
    $("#slide-stage").classList.add("hidden");
    $("#slide-name").textContent = sc.values.title || sc.name;
    $("#slide-form").classList.toggle("hidden", sc.kind !== "preset");
    this.sv.original = this.sv.base = "";
    this.sv.stored = { source: "", deps: {} };
    this.sv.map = null;
    this.sv.deps = {};
    this.sv.files = {};
    this.sv.depsSaved = "{}";
    this.ed.slide.load("# Loading this animation's code…");
    try {
      if (sc.kind === "preset") {
        await this.waitCatalog();
        const r = await API.sceneSource(sc.preset, sc.values);
        this.sv.original = r.source;
        this.sv.sceneName = r.scene;
      } else {
        const st = await stored(sc);
        this.sv.stored = st; // as it came with the presentation: what trust is checked against
        this.sv.original = st.source;
        this.sv.deps = st.deps;
        this.sv.files = st.files;
        this.sv.depsSaved = JSON.stringify(this.sv.deps);
        this.sv.sceneName = sc.scene || null;
        if (!this.sv.original) throw new Error("This animation has no code stored in it (its metadata was removed).");
      }
    } catch (e) {
      $("#slide-error").textContent = e.message;
      $("#slide-error").classList.remove("hidden");
    }
    this.rebase(this.sv.original);
    this.renderSlideCode();
    this.slideDirty();
    if (this.sv.original && !sc.slides.some((x) => x.line)) this.findLines(sc);
  },
  /** Slides made before per-slide code carry no line numbers: run the code once, quickly, to learn which line
   *  made each step, and store them on the slides so this happens only once. */
  // ------------------------------------------------------------------ code from the presentation
  // A code animation's Python is stored in the slides, so a presentation from someone else carries code that
  // would run on this computer. The helper refuses such code until you agree (it remembers code you wrote or
  // allowed), and these ask you first. Presets are this program's own code: no question.

  /** Has this animation's stored code been allowed to run here? Asks nothing. */
  async codeTrusted(sc, st) {
    if (!sc || sc.kind === "preset" || this.trustedUids.has(sc.uid)) return true;
    try {
      if ((await API.trusted(st.source, st.deps)).trusted) { this.trustedUids.add(sc.uid); return true; }
    } catch (e) { /* the helper will refuse if it must */ }
    return false;
  },
  /** Before running an animation's stored code: allowed already, or ask. True to go ahead. */
  async allowCode(sc, st) {
    if (await this.codeTrusted(sc, st)) return true;
    const name = (sc.values && sc.values.title) || sc.name;
    const choice = await ask("Run code from this presentation?", [
      `"${name}" (slides ${sc.first}–${sc.last}) is made from Python code that came with this presentation. ` +
      "Updating it runs that code on your computer, with your permissions: it could read, change or send your files.",
      "Run it only if you made this presentation or trust whoever did. You can read the code in Live code first.",
    ], [
      { label: "Cancel", value: null },
      { label: "Run all code in this presentation", value: "all" },
      { label: "Run it", value: "one", kind: "primary" },
    ]);
    if (choice === "one") this.trustedUids.add(sc.uid);
    if (choice === "all") (await PPT.scenes()).forEach((x) => this.trustedUids.add(x.uid));
    return !!choice;
  },
  /** Fields for a job from the animation in Live code: allowed to run (and, for a preset's generated code,
   *  LaTeX kept from reading files, as for presets themselves); null if you declined. */
  async slideTrust(askFirst = true) {
    const sc = this.sv.scene;
    if (sc.kind === "preset") return { trust: true, tex_strict: true };
    const ok = askFirst ? await this.allowCode(sc, this.sv.stored) : await this.codeTrusted(sc, this.sv.stored);
    return ok ? { trust: true } : null;
  },

  async findLines(sc) {
    const allowed = await this.slideTrust(false); // never asks: this runs on its own, just from opening a slide
    if (!allowed) {
      $("#slide-step").textContent = "Made before per-slide code: this is the whole animation. Its code came with the " +
        "presentation, so it is not run on its own; once you update it, each slide shows its own code.";
      return;
    }
    $("#slide-step").textContent = "Finding the code behind each slide…";
    try {
      const spec = sc.kind === "preset"
        ? { kind: "preset", preset: sc.preset, values: sc.values, theme: this.sceneTheme(sc), options: {} }
        : this.slideSpec({});
      spec.options = { ...spec.options, preview: "none", compile: false, fps: 2 };
      spec.source = sc.kind === "preset" ? undefined : this.sv.original; // the slides' code, not unsaved edits
      if (sc.kind !== "preset") Object.assign(spec, { deps: this.sv.stored.deps, trust: true });
      const job = await API.run(spec);
      const lines = job.result.lines || [];
      const entries = sc.slides.filter((x) => x.play >= 0 && lines[x.play]).map((x) => ({ id: x.id, key: "M2P_LINE", value: lines[x.play] }));
      if (!entries.length || this.sv.uid !== sc.uid) return;
      entries.forEach((e) => { sc.slides.find((x) => x.id === e.id).line = Number(e.value); });
      await PPT.setTags(entries).catch(() => {}); // remembered in the deck; next time it's instant
      if (this.sv.uid === sc.uid && !this.isDirty()) this.renderSlideCode();
    } catch (e) {
      $("#slide-step").textContent = "Made before per-slide code, and running it to find each slide's lines failed: " + e.message;
    }
  },
  /** The line of code behind the slide in view (a slide without one, like the opening state, uses the next). */
  activeLine() {
    const sl = (this.sv.scene || { slides: [] }).slides;
    for (let i = this.sv.keep; i < sl.length; i++) if (sl[i].line) return sl[i].line;
    for (let i = this.sv.keep; i >= 0; i--) if (sl[i] && sl[i].line) return sl[i].line;
    return 0;
  },
  /** Show the code behind the slide in view. Modes: "step" (that slide's lines) and "whole" (slides made
   *  before per-slide code carry no line, or the slide's line is gone from the edited code: the whole file). */
  renderSlideCode() {
    const sv = this.sv, E = this.ed;
    let lines = sv.base.split("\n");
    E.slide.setReadOnly(!!sv.link);
    E.values.setReadOnly(!!sv.link);
    const own = this.activeLine();
    let line = this.toBase(own);
    const othersOf = (l) => [...new Set((sv.scene ? sv.scene.slides : []).map((x) => this.toBase(x.line))
      .filter((x) => x && x !== l))];
    sv.region = sv.allText === null && line ? stepRegion(lines, line, othersOf(line)) : null;
    if (sv.region) {
      const clash = [...sv.edits.keys()].filter((k) => k !== "values").map(parseKey)
        .some((r) => r && r.start < sv.region.end && sv.region.start < r.end && !(r.start === sv.region.start && r.end === sv.region.end));
      if (clash) { // edits on another slide overlap this one's lines: they become the code, and regions follow
        this.rebase(this.fullSource());
        lines = sv.base.split("\n");
        line = this.toBase(own);
        sv.region = line ? stepRegion(lines, line, othersOf(line)) : null;
      }
    }
    sv.mode = sv.region ? "step" : "whole";
    // values: the PARAMS block, if the code has one
    const pr = sv.mode === "whole" ? null : paramsRegion(lines);
    const inVS = !!sv.link; // while linked, the code is edited in VS Code only
    $("#slide-values-box").classList.toggle("hidden", !pr || inVS);
    if (pr) {
      E.values.load(sv.edits.has("values") ? sv.edits.get("values") : dedent(lines.slice(pr.start, pr.end)));
      E.values.setFirstLine(pr.start + 1);
    }
    $("#slide-code-wrap").classList.toggle("hidden", inVS);
    const changed = sv.base !== sv.original ? " · with changes not on the slides yet" : "";
    if (inVS) {
      $("#slide-step").textContent = "The code is open in VS Code. It shows here again when you close it there, or press Stop.";
    } else if (sv.region) {
      sv.region.key = `${sv.region.start}:${sv.region.end}`;
      E.slide.load(sv.edits.has(sv.region.key) ? sv.edits.get(sv.region.key) : dedent(lines.slice(sv.region.start, sv.region.end)));
      E.slide.setFirstLine(sv.region.start + 1);
      $("#slide-step").textContent = `The code behind this slide · lines ${sv.region.start + 1}–${sv.region.end}${changed}`;
    } else {
      E.slide.load(this.fullSource());
      E.slide.setFirstLine(1);
      $("#slide-step").textContent = own
        ? `This slide's line was changed, so here is the whole animation${changed}.`
        : "Made before per-slide code: this is the whole animation.";
    }
  },
  slideSpec(extra) {
    const sc = this.sv.scene;
    const source = this.fullSource();
    const name = this.sv.sceneName && new RegExp(`^class ${this.sv.sceneName}\\b`, "m").test(source) ? this.sv.sceneName : null;
    const opts = { pacing: (sc.options || {}).pacing || (sc.kind === "preset" ? "markers" : "click"), ...extra };
    if (this.slide) { opts.slide_w = this.slide.w; opts.slide_h = this.slide.h; }
    return { kind: "code", source, scene: name, values: {}, theme: this.sceneTheme(sc), options: opts,
             deps: this.sv.deps || {}, files: this.sv.files || {} };
  },
  async previewSlide() {
    if (!this.sv.scene) return;
    const allowed = await this.slideTrust();
    if (!allowed) return;
    const err = $("#slide-error");
    err.classList.add("hidden");
    $("#slide-stage").classList.remove("hidden");
    $("#slide-busy").classList.remove("hidden");
    try {
      const job = await API.run({ ...this.slideSpec({ preview: "still", compile: false }), ...allowed, group: `${PANEL}:slide-preview` });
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
    const allowed = await this.slideTrust();
    if (!allowed || this.busy) return;
    this.busy = true;
    btn.disabled = true;
    bar.classList.remove("hidden");
    try {
      const job = await API.run({ ...this.slideSpec({ preview: "none" }), ...allowed },
        (j) => { fill.style.width = `${Math.round((j.progress || 0) * 90)}%`; btn.textContent = stageText(j.stage); });
      btn.textContent = "Placing slides…";
      const done = await this.rebuild(sc, job, this.sv.keep);
      if (!done) return;
      this.syncFooter();
      fill.style.width = "100%";
      this.sv.original = this.fullSource();
      this.rebase(this.sv.original);
      this.sv.depsSaved = JSON.stringify(this.sv.deps || {});
      Object.assign(this.sv, { uid: null, selKey: null, linkCarry: !!this.sv.link });
      this.notice(esc(done), "ok");
    } catch (e) {
      err.textContent = e.message + (e.detail ? "\n\n" + e.detail : "");
      err.classList.remove("hidden");
    } finally {
      this.busy = false;
      btn.textContent = "Update slides";
      this.slideDirty();
      setTimeout(() => { bar.classList.add("hidden"); fill.style.width = "0"; }, 600);
      this.syncSlide();
    }
  },

  // ------------------------------------------------------------------ VS Code link
  /** A line of sv.base (1-based) in the code with the panel's edits put in (what VS Code gets). */
  editedBaseLine(line) {
    let delta = 0;
    this.sv.edits.forEach((text, key) => {
      const r = key === "values" ? paramsRegion(this.sv.base.split("\n")) : parseKey(key);
      if (r && r.end <= line - 1) delta += text.split("\n").length - (r.end - r.start);
    });
    return line + delta;
  },
  async linkVSCode() {
    const sc = this.sv.scene;
    if (!sc) return;
    try {
      const line = this.sv.region ? this.editedBaseLine(this.sv.region.start + 1) : 1;
      const r = await API.liveOpen({ ...(await this.deckRef()), name: sc.values.title || sc.name, uid: sc.uid, source: this.fullSource(), line, deps: this.sv.deps });
      this.sv.link = { file: r.file, path: r.path, mtime: r.mtime, line };
      this.sv.deps = { ...this.sv.deps, ...(r.deps || {}) }; // a helper already in the folder may hold your edits
      $("#slide-error").classList.add("hidden");
      if (r.source !== this.fullSource()) this.rebase(r.source); // a file already there with your edits from before
      this.sv.link.sawRunning = r.vscode === true;
      this.sv.link.sawOpen = r.editor === true;
      $("#slide-link-file").textContent = r.path;
      $("#slide-link-note").innerHTML = (r.opened ? "" :
        ` VS Code was not found, so open this file in it yourself (or <a href="${esc(r.url)}">try this link</a>).`) +
        ((r.kept || []).length ? ` Using your edited ${r.kept.map((n) => esc(n) + ".py").join(", ")} from that folder.` : "");
      $("#slide-link").classList.remove("hidden");
      $("#slide-vscode").classList.add("hidden");
      this.renderSlideCode();
      this.slideDirty();
      clearInterval(this.sv.linkPoll);
      this.sv.linkPoll = setInterval(() => this.pollVSCode(), 1000);
    } catch (e) { this.notice("Could not open VS Code: " + esc(e.message), "bad"); }
  },
  unlinkVSCode(reason) {
    clearInterval(this.sv.linkPoll);
    this.sv.link = null;
    if (reason) this.notice(esc(reason) + (this.isDirty() ? " Its changes are not on the slides yet: Update slides applies them, Revert drops them." : ""));
    $("#slide-link").classList.add("hidden");
    $("#slide-vscode").classList.remove("hidden");
    this.renderSlideCode();
    this.slideDirty();
  },
  /** Has the person stopped editing in VS Code? The VS Code extension says which live files are open in a
   *  tab: once this one was, closing its tab, its window or VS Code means done. Without the extension (not
   *  installed yet, or a window that hasn't loaded it), the best sign is VS Code no longer running.
   *  Two readings in a row, so a tab that VS Code closes and reopens doesn't count. */
  stoppedEditing(link, r) {
    if (r.editor === true) link.sawOpen = true;
    if (r.vscode === true) link.sawRunning = true;
    const stopped = link.sawOpen ? r.editor === false : (r.vscode === false && link.sawRunning);
    link.stopReads = stopped ? (link.stopReads || 0) + 1 : 0;
    return link.stopReads >= 2;
  },
  stopMessage(link) {
    return link.sawOpen ? "You closed the file in VS Code, so the code is back here." : "VS Code was closed, so the code is back here.";
  },
  /** A save in VS Code: take the file's code and, with Update on save, update the slides. */
  async pollVSCode() {
    const link = this.sv.link;
    if (!link || this.busy || this.sv.polling) return;
    this.sv.polling = true;
    try {
      let r;
      try {
        r = await API.liveFile(link.file, Object.keys(this.sv.deps || {}));
      } catch (e) {
        if (e.status === 404) { this.notice("The VS Code file is gone: " + esc(e.message), "bad"); this.unlinkVSCode(); }
        return; // the helper was busy or restarting: ask again in a second
      }
      if (link !== this.sv.link) return;
      const stopped = this.stoppedEditing(link, r);
      if (r.mtime !== link.mtime) {
        link.mtime = r.mtime;
        const deps = { ...this.sv.deps, ...(r.deps || {}) };
        const depsChanged = JSON.stringify(deps) !== JSON.stringify(this.sv.deps || {});
        if (r.source !== this.fullSource() || depsChanged) {
          this.sv.deps = deps;
          if (r.source !== this.fullSource()) this.rebase(r.source);
          this.renderSlideCode();
          this.slideDirty();
          if ($("#slide-autoupdate").checked) await this.updateSlide();
        }
      }
      if (stopped && link === this.sv.link) this.unlinkVSCode(this.stopMessage(link));
    } finally { this.sv.polling = false; }
  },
  /** With Follow slides on, VS Code shows the animation and the lines behind the slide in view. */
  async followInVSCode() {
    const sc = this.sv.scene, link = this.sv.link;
    if (!sc || !link) return;
    const line = this.sv.region ? this.editedBaseLine(this.sv.region.start + 1) : 1;
    const key = `${sc.uid}:${line}`;
    if (key === link.shown) return;
    link.shown = key;
    try {
      const r = await API.liveOpen({ ...(await this.deckRef()), name: sc.values.title || sc.name, uid: sc.uid, source: this.fullSource(), line, deps: this.sv.deps,
                                     open: "if-running" }); // follow, but never relaunch a VS Code you closed
      if (link !== this.sv.link) return;
      if (r.vscode === false && link.sawRunning) return this.unlinkVSCode("VS Code was closed, so the code is back here.");
      if (r.file !== link.file) Object.assign(link, { sawOpen: r.editor === true, stopReads: 0 }); // another animation's file
      Object.assign(link, { file: r.file, path: r.path, mtime: r.mtime });
      this.sv.deps = { ...this.sv.deps, ...(r.deps || {}) };
      $("#slide-link-file").textContent = r.path;
    } catch (e) { /* the next selection change retries */ }
  },

  // ------------------------------------------------------------------ deck
  bindDeck() {
    $("#deck-refresh").onclick = () => this.refreshDeck();
    $("#deck-update-all").onclick = () => this.updateAll();
    $("#deck-strip").onclick = async () => {
      if (!(await yes("Remove metadata?", "The animations keep playing, but Edit, Live code and Re-render will no longer find them.", "Remove", "danger"))) return;
      const n = await PPT.removeMetadata();
      this.notice(`Removed ${n} metadata entries.`, "ok");
      this.refreshDeck();
    };
  },
  async refreshDeck() {
    if (!this.inPPT) return;
    const list = $("#deck-list"), turn = this.deckTurn = (this.deckTurn || 0) + 1;
    list.innerHTML = "<p class='hint'>Reading slides…</p>";
    let scenes, failed;
    try { scenes = await PPT.scenes(); } catch (e) { failed = e; }
    if (turn !== this.deckTurn) return; // a later refresh is under way
    if (failed) { list.innerHTML = ""; this.notice("Could not read the slides: " + esc(failed.message), "bad"); return; }
    this.scenes = scenes;
    list.innerHTML = "";
    $("#deck-sub").textContent = this.scenes.length ? `${this.scenes.length} animations, in slide order.` : "No Manim animations in this presentation yet.";
    const stale = (e) => { this.notice(`The slides have changed since this list was made (${esc(e.message)}). It is up to date now.`, "bad"); this.refreshDeck(); };
    const deckKey = JSON.stringify(this.deckTheme || { name: "deck" });
    this.scenes.forEach((sc) => {
      const oldLook = (sc.theme || {}).name === "deck" && this.deckTheme && JSON.stringify(sc.theme) !== deckKey;
      const known = sc.kind !== "preset" || this.byId[sc.preset];
      list.append(el("div", { class: "scene" },
        el("div", { class: "top" }, el("span", { class: "nm", text: sc.values.title || sc.name }),
          el("span", { class: "where", text: sc.first === sc.last ? `slide ${sc.first}` : `slides ${sc.first}–${sc.last}` })),
        el("div", { class: "tags", text: sc.kind === "preset" ? `${(this.byId[sc.preset] || {}).name || sc.preset}` : `Code: ${sc.scene}` }),
        !sc.complete ? el("div", { class: "warn", text: "Some of its slides were deleted or moved; Update rebuilds it whole." }) : null,
        oldLook ? el("div", { class: "warn", text: "Drawn with a different theme than the presentation's current one." }) : null,
        !known ? el("div", { class: "warn", text: `Preset '${sc.preset}' is not installed here.` }) : null,
        el("div", { class: "row" },
          el("button", { class: "btn small", text: "Edit", disabled: !known, onclick: () => this.editScene(sc) }),
          el("button", { class: "btn small", text: "Re-render", disabled: !known, onclick: () => this.rerender([sc]) }),
          el("button", { class: "btn small", text: "Select", onclick: () => PPT.selectSlides(sc.slides.map((s) => s.id)).catch(stale) }),
          el("button", { class: "btn small danger", text: "Delete", onclick: async () => {
            if (await yes("Delete this animation?", `Its ${sc.slides.length} slides are deleted, with anything you added to them.`, "Delete", "danger")) { await PPT.deleteScene(sc).catch(stale); this.refreshDeck(); this.syncFooter(); } } }))));
    });
  },
  async editScene(sc) {
    if (sc.kind === "preset") return this.openPreset(sc.preset, sc.values, sc);
    const st = await stored(sc);
    this.setCodeOrigin({ sc: { uid: sc.uid, name: sc.name, first: sc.first, last: sc.last, values: { title: (sc.values || {}).title } },
                         st: { source: st.source, deps: st.deps } });
    this.ed.code.load(st.source);
    this.codeDeps = st.deps;
    this.codeFiles = st.files;
    $("#code-scene").value = sc.scene;
    this.show("code");
    this.notice("This animation was made from code. Edit it here and Insert; then delete the old slides from the Deck view.");
  },
  async rerender(list) {
    const bar = $("#deck-progress"), fill = bar.firstElementChild;
    bar.classList.remove("hidden");
    let done = 0, failed = [], skipped = 0, said = null;
    for (const sc of list) {
      try {
        const st = sc.kind === "preset" ? null : await stored(sc);
        if (st && !(await this.allowCode(sc, st))) { skipped++; done++; continue; }
        const spec = sc.kind === "preset"
          ? { kind: "preset", preset: sc.preset, values: sc.values, theme: this.sceneTheme(sc),
              options: { pacing: sc.options.pacing || "markers", slide_w: (this.slide || {}).w, slide_h: (this.slide || {}).h, preview: "none" } }
          : { kind: "code", ...st, trust: true, scene: sc.scene, values: {}, theme: this.sceneTheme(sc),
              options: { pacing: sc.options.pacing || "click", slide_w: (this.slide || {}).w, slide_h: (this.slide || {}).h, preview: "none" } };
        const job = await API.run(spec, (j) => { fill.style.width = `${Math.round(((done + (j.progress || 0)) / list.length) * 100)}%`; });
        said = await this.rebuild(sc, job);
        if (!said) skipped++;
      } catch (e) { failed.push(`${sc.name} (slide ${sc.first}): ${e.message}`); }
      done++;
    }
    this.syncFooter();
    fill.style.width = "100%";
    setTimeout(() => { bar.classList.add("hidden"); fill.style.width = "0"; }, 600);
    const ran = done - failed.length - skipped, skip = skipped ? ` Left as they were: ${skipped}.` : "";
    if (list.length === 1 && said) this.notice(esc(said), "ok");
    else this.notice(failed.length ? `Re-rendered ${ran} of ${done}.${skip} Failed: ${esc(failed.join("; "))}` : `Re-rendered ${ran} of ${done}.${skip}`, failed.length ? "bad" : "ok");
    this.refreshDeck();
  },
  async updateAll() {
    const scenes = await PPT.scenes();
    if (!scenes.length) return this.notice("No animations to re-render.");
    if (!(await yes(`Re-render all ${scenes.length} animations?`, "Ones that follow the presentation's theme pick up its current colours, and all fit the current slide size. Each one's slides are replaced.", "Re-render all"))) return;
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
    const foot = this.footerConfig();
    $("#foot-text").value = foot.text;
    $("#foot-numbers").checked = foot.numbers;
    $("#foot-skip").checked = foot.skipFirst;
    const saveFooter = async () => {
      await PPT.docSettings.set("m2p.footer", { text: $("#foot-text").value.trim(), numbers: $("#foot-numbers").checked, skipFirst: $("#foot-skip").checked });
      this.syncFooter(true);
    };
    $("#foot-text").addEventListener("change", saveFooter);
    $("#foot-numbers").addEventListener("change", saveFooter);
    $("#foot-skip").addEventListener("change", saveFooter);
    $("#pal-new").onclick = () => this.editPalette(null);
    $("#pal-cancel").onclick = () => $("#pal-editor").classList.add("hidden");
    $("#pal-save").onclick = () => {
      const p = this.paletteFromEditor();
      const list = this.pal.custom.filter((x) => x.id !== p.id);
      const at = this.pal.custom.findIndex((x) => x.id === p.id);
      list.splice(at < 0 ? 0 : at, 0, p);
      this.savePalettes(list, `Saved "${esc(p.label)}". Choose it under Look.`);
    };
    $("#pal-delete").onclick = async () => {
      const p = this.paletteFromEditor();
      if (!(await yes("Delete this palette?", `"${p.label}" is removed from the Look menu. Animations made with it keep their colours.`, "Delete", "danger"))) return;
      this.savePalettes(this.pal.custom.filter((x) => x.id !== p.id), `Deleted "${esc(p.label)}".`);
    };
    $("#set-font").onchange = (e) => {
      store.set("font", e.target.value);
      $("#set-font-other").classList.toggle("hidden", e.target.value !== "__other");
      if (this.view === "form") this.schedulePreview();
    };
    $("#set-font-other").onchange = (e) => store.set("fontOther", e.target.value);
    $("#set-preview").value = store.get("livePreview", "still");
    $("#set-preview").onchange = (e) => store.set("livePreview", e.target.value);
  },
  async matchTheme() {
    if (!this.inPPT) return;
    this.notice("Reading the presentation's theme…");
    try {
      await this.applyTheme(await PPT.theme());
    } catch (e) { this.notice("Could not read the theme: " + esc(e.message), "bad"); }
  },
  async applyTheme(r) {
    this.deckTheme = r.theme;
    this.slide = r.slide;
    if (this.inPPT) { await PPT.docSettings.set("m2p.theme", r.theme); await PPT.docSettings.set("m2p.slide", r.slide); }
    else { store.set("studioTheme", r.theme); store.set("studioSlide", r.slide); }
    $("#opt-theme").value = "deck";
    store.set("look", "deck");
    this.renderPalettes();
    this.updateThemeHelp();
    if (this.preset) { this.renderForm(); this.schedulePreview(0); }
    this.notice(`Theme read: ${esc(r.theme.background)} background, accents ${esc(r.theme.accents.slice(0, 3).join(", "))}…; ` +
      `slides ${(Number(r.slide.w) / 914400).toFixed(2)} × ${(Number(r.slide.h) / 914400).toFixed(2)} in.`, "ok");
  },

  // ------------------------------------------------------------------ ribbon commands (shared runtime)
  registerCommands() {
    if (!this.inPPT) return;
    const does = {};
    let cmds = { presets: [], categories: [] };
    try { cmds = JSON.parse($("#m2p-commands").textContent); } catch (e) { /* served without the list: no menu commands */ }
    const assoc = (name, fn) => { does[name] = fn; };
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
    PPT.onCommands(async (name) => {
      try { if (does[name]) await does[name](); } catch (e) { this.notice(esc(e.message), "bad"); }
    }, Object.keys(does));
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

/** A Python code editor (CodeMirror, from vendor/codemirror.js) over a textarea; a plain textarea if it failed to load. */
function codeEditor(sel, opts) {
  const ta = $(sel);
  if (window.M2PEditor) return window.M2PEditor.attach(ta, opts);
  return { load(t) { ta.value = t; }, get: () => ta.value, setReadOnly(on) { ta.readOnly = on; }, setFirstLine() {}, setHeight() {}, focus: () => ta.focus() };
}

// ---- code regions for the Live code tab (0-based line indexes; `end` is exclusive)
const MARK = /^\s*self\.next_slide\(\s*\)/;
const lead = (l) => l.match(/^\s*/)[0].length;
/** End (exclusive) of the indented block that starts after line `h` (a `def`, `for`, `if`... header). */
function blockEnd(lines, h) {
  let k = h + 1;
  while (k < lines.length && (!lines[k].trim() || lead(lines[k]) > lead(lines[h]))) k++;
  while (k > h + 1 && !lines[k - 1].trim()) k--;
  return k;
}
/** The code behind one slide: the statements around the play at `line`, between its click points.
 *  Starts after the click point above (or at the play's paragraph), ends at the next click point, at the
 *  end of its block, or before a block (a loop, an if) holding later steps. `others`: the other slides' lines. */
function stepRegion(lines, line, others = []) {
  const i = line - 1;
  if (!line || i >= lines.length || !lines[i].trim()) return null;
  const ind = lead(lines[i]);
  let d = i - 1; // the method around the play (skipping helper functions defined inside it)
  while (d >= 0 && !(/^\s*(async\s+)?def\s/.test(lines[d]) && lead(lines[d]) < ind && blockEnd(lines, d) > i)) d--;
  if (d < 0) return null;
  let top = i; // start of the play's block (a loop body, the method body)
  while (top - 1 > d && (!lines[top - 1].trim() || lead(lines[top - 1]) >= ind)) top--;
  let start = i;
  while (start > top && lines[start - 1].trim() && !MARK.test(lines[start - 1]) && lead(lines[start - 1]) >= ind) start--;
  for (let k = i - 1; k >= top; k--) if (MARK.test(lines[k]) && lead(lines[k]) <= ind) { start = Math.max(start, k + 1); break; }
  let end = i + 1;
  while (end < lines.length) {
    const l = lines[end];
    if (l.trim()) {
      if (lead(l) < ind) break;
      if (lead(l) === ind && MARK.test(l)) break;
      if (lead(l) === ind && /:\s*(#.*)?$/.test(l)) {
        const be = blockEnd(lines, end); // a block holding a click point or another slide's play: later steps
        if (lines.slice(end + 1, be).some((x) => MARK.test(x)) || others.some((o) => o - 1 > end && o - 1 < be)) break;
      }
    }
    end++;
  }
  while (end > start && !lines[end - 1].trim()) end--;
  return start < end ? { start, end } : null;
}
/** The entries of a `PARAMS = {` ... `}` block. */
function paramsRegion(lines) {
  const o = lines.findIndex((l) => /^\s*PARAMS\s*=\s*\{\s*$/.test(l));
  if (o < 0) return null;
  const c = lines.findIndex((l, k) => k > o && /^\s*\}\s*$/.test(l) && lead(l) === lead(lines[o]));
  return c > o ? { start: o + 1, end: c } : null;
}
function parseKey(key) { const [s, e] = key.split(":").map(Number); return Number.isFinite(e) ? { start: s, end: e } : null; }
function indentOf(lines, start, end) {
  const ls = lines.slice(start, end).filter((l) => l.trim());
  return ls.length ? Math.min(...ls.map(lead)) : 0;
}
function dedent(ls) {
  const n = indentOf(ls, 0, ls.length);
  return ls.map((l) => l.slice(Math.min(n, lead(l)))).join("\n");
}
function reindent(text, n) {
  const pad = " ".repeat(n);
  return text.split("\n").map((l) => (l.trim() ? pad + l : "")).join("\n");
}

function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]); }
function isDarkColor(hex) {
  if (!hex) return false;
  const h = hex.replace("#", ""); const r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 110;
}
function download(b64, filename) {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const type = filename.endsWith(".odp") ? "application/vnd.oasis.opendocument.presentation" : "application/vnd.openxmlformats-officedocument.presentationml.presentation";
  const url = URL.createObjectURL(new Blob([bytes], { type }));
  const a = el("a", { href: url, download: filename });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
/** What a code animation's slides carry: its code, the helper modules it imports ({name: source}) and the
 *  data files it reads ({relative path: base64}). Read on demand: with pictures these tags are large. */
async function stored(sc) {
  const h = await PPT.heavy(sc);
  const json = async (b64) => { try { return b64 ? JSON.parse(await gunzipB64(b64)) : {}; } catch (e) { return {}; } };
  return { source: await gunzipB64(h.M2P_SOURCE_GZ_B64), deps: await json(h.M2P_DEPS_GZ_B64), files: await json(h.M2P_FILES_GZ_B64) };
}
async function gunzipB64(b64) {
  if (!b64) return "";
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  return await new Response(stream).text();
}

window.App = App;
document.addEventListener("DOMContentLoaded", () => App.init());

/** For each line of a, its index in b, or -1: the lines both share, in order (a longest common subsequence;
 *  the middle part that differs is compared only up to a size, else its lines count as changed). */
function lineMap(a, b) {
  const m = new Array(a.length).fill(-1);
  let s = 0;
  while (s < a.length && s < b.length && a[s] === b[s]) { m[s] = s; s++; }
  let ea = a.length, eb = b.length;
  while (ea > s && eb > s && a[ea - 1] === b[eb - 1]) { ea--; eb--; m[ea] = eb; }
  const n = ea - s, k = eb - s;
  if (n && k && n * k <= 4e6) {
    const L = Array.from({ length: n + 1 }, () => new Int32Array(k + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = k - 1; j >= 0; j--) {
      L[i][j] = a[s + i] === b[s + j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    }
    let i = 0, j = 0;
    while (i < n && j < k) {
      if (a[s + i] === b[s + j]) { m[s + i] = s + j; i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) i++; else j++;
    }
  }
  return m;
}
/** Where line i of a (0-based) is in b: the same line, or for a changed line the same place in the changed
 *  part (so editing a play() line keeps its slide); -1 if that part got shorter than that. */
function mapLine(m, i, bLen) {
  if (i < 0 || i >= m.length) return -1;
  if (m[i] >= 0) return m[i];
  let p = i - 1; while (p >= 0 && m[p] < 0) p--;
  let q = i + 1; while (q < m.length && m[q] < 0) q++;
  const lo = p >= 0 ? m[p] + 1 : 0, hi = q < m.length ? m[q] : bLen;
  const guess = lo + (i - p - 1);
  return guess < hi ? guess : -1;
}

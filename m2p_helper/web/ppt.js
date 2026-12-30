/* manim2pptx: everything that touches PowerPoint (Office.js).
 *
 * Requirement sets used: PowerPointApi 1.2 (insertSlidesFromBase64, Slide.delete),
 * 1.3 (slide tags), 1.4 (text boxes: the footer), 1.5 (selected slides). Outside PowerPoint (the browser studio) every function
 * degrades gracefully: inPowerPoint() is false and the UI offers downloads instead. */
"use strict";

/** Which slides make up which animation: the same for every app. */
const Animations = (() => {
  // Small tags, read whenever the panel follows the selection. The large ones (code, helper modules, data
  // files: megabytes with pictures) are read only for the animation being edited or re-rendered (heavy()).
  const LIGHT = ["M2P_SCENE_UID", "M2P_INDEX", "M2P_SLIDE_COUNT", "M2P_LINE", "M2P_PLAY", "M2P_KIND", "M2P_PRESET", "M2P_NAME",
                 "M2P_VALUES", "M2P_PARAMS", "M2P_THEME", "M2P_OPTIONS", "M2P_SCENE", "M2P_ENGINE", "M2P_VERSION"];
  const HEAVY = ["M2P_SOURCE_GZ_B64", "M2P_DEPS_GZ_B64", "M2P_FILES_GZ_B64"];

  /** One at a time: a check of the deck must never see (or tag) a replacement that is only half done. */
  let last = Promise.resolve();
  const inTurn = (fn) => (...args) => { const r = last.then(() => fn(...args)); last = r.catch(() => {}); return r; };

  /** Sort slides into animations: tagged = [{uid, index: M2P_INDEX, at: place in the deck}] in deck order. An
   *  animation copied elsewhere in the deck has the same uid, so its first slide coming round again starts a
   *  new one; a lone copy of one slide is yours, and belongs to none. */
  function group(tagged) {
    const groups = [], current = new Map();
    for (const t of tagged) {
      let g = current.get(t.uid);
      if (!g || (t.index === 0 && g.slides.length > 1 && g.seen.has(0))) {
        g = { uid: t.uid, copy: !!g, slides: [], seen: new Set() };
        current.set(t.uid, g);
        groups.push(g);
      }
      if (g.seen.has(t.index)) continue;
      g.seen.add(t.index);
      g.slides.push(t.at);
    }
    return groups;
  }
  /** The uid of a copied animation: always the same for the same copy, so two readers agree. */
  function copyUid(uid, slideId) {
    let h = 0x811c9dc5;
    for (const c of `${uid}/${slideId}`) h = Math.imul(h ^ c.charCodeAt(0), 0x01000193) >>> 0;
    return h.toString(16).padStart(8, "0") + uid.slice(0, 4);
  }

  /** The animations among a presentation's slides ([{id, tags}] in order; tags: null for none of ours), in deck
   *  order. A copied animation gets its own uid, so that rebuilding one leaves the other alone:
   *  `retag(at, uid)` stores it on the slide. */
  function find(slides, retag) {
    const tagged = slides.flatMap(({ tags: t }, at) => (t && t.M2P_SCENE_UID ? [{ uid: t.M2P_SCENE_UID, index: Number(t.M2P_INDEX) || 0, at }] : []));
    return group(tagged).map((g) => {
      const sc = { uid: g.uid, slides: [], meta: null, metaId: null };
      if (g.copy) {
        sc.uid = copyUid(g.uid, slides[g.slides[0]].id);
        g.slides.forEach((at) => retag(at, sc.uid));
      }
      for (const index of g.slides) {
        const { id, tags } = slides[index];
        // line of the code behind it; play: which play() made it (to find the line for slides made before lines)
        sc.slides.push({ id, index, line: Number(tags.M2P_LINE) || 0, play: tags.M2P_PLAY === undefined ? -1 : Number(tags.M2P_PLAY) });
        if (tags.M2P_INDEX === "0" || tags.M2P_SLIDE_COUNT) { sc.meta = tags; sc.metaId = id; }
      }
      return sc;
    }).filter((sc) => sc.meta).map(describe);
  }

  function describe(sc) {
    const m = sc.meta;
    const parse = (s, d) => { // tags may come from anywhere: only a plain object is taken
      try { const v = s ? JSON.parse(s) : d; return v && typeof v === "object" && !Array.isArray(v) ? v : d; } catch (e) { return d; }
    };
    return {
      uid: sc.uid, slides: sc.slides, metaId: sc.metaId, first: sc.slides[0].index + 1, last: sc.slides[sc.slides.length - 1].index + 1,
      kind: m.M2P_KIND || (m.M2P_PRESET ? "preset" : "code"), preset: m.M2P_PRESET || null,
      name: m.M2P_NAME || m.M2P_SCENE || "Animation", values: parse(m.M2P_VALUES || m.M2P_PARAMS, {}),
      theme: parse(m.M2P_THEME, {}), options: parse(m.M2P_OPTIONS, {}),
      scene: m.M2P_SCENE || "", engine: m.M2P_ENGINE || m.M2P_VERSION || "",
      complete: sc.slides.length === Number(m.M2P_SLIDE_COUNT || sc.slides.length),
    };
  }

  return { LIGHT, HEAVY, inTurn, find };
})();

let PPT = (() => {
  const { LIGHT, HEAVY, inTurn } = Animations;
  let host = null;
  let api15 = false;

  async function ready() {
    if (typeof Office === "undefined" || !Office.onReady) return { host: null };
    const info = await Office.onReady();
    host = info && info.host;
    try {
      api15 = Office.context.requirements.isSetSupported("PowerPointApi", "1.5");
    } catch (e) { api15 = false; }
    return { host, api15 };
  }
  const inPowerPoint = () => host === (typeof Office !== "undefined" && Office.HostType ? Office.HostType.PowerPoint : "PowerPoint");
  const supported = () => api15;

  const fileBase64 = async () => bytesToB64(await fileBytes());
  /** The open presentation as it is now, unsaved changes included (.pptx bytes), read in 4 MB slices. */
  function fileBytes() {
    return new Promise((resolve, reject) => {
      Office.context.document.getFileAsync(Office.FileType.Compressed, { sliceSize: 4194304 }, (res) => {
        if (res.status !== Office.AsyncResultStatus.Succeeded) return reject(new Error(res.error.message));
        const file = res.value, n = file.sliceCount, parts = new Array(n);
        let got = 0;
        const done = (err) => { file.closeAsync(); err ? reject(err) : resolve(concat(parts)); };
        for (let i = 0; i < n; i++) {
          file.getSliceAsync(i, (s) => {
            if (s.status !== Office.AsyncResultStatus.Succeeded) return done(new Error(s.error.message));
            parts[i] = new Uint8Array(s.value.data);
            if (++got === n) done();
          });
        }
      });
    });
  }
  function concat(chunks) {
    const len = chunks.reduce((a, c) => a + c.length, 0), out = new Uint8Array(len);
    let o = 0;
    for (const c of chunks) { out.set(c, o); o += c.length; }
    return out;
  }
  function bytesToB64(bytes) {
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }

  /** Per-document storage (travels with the .pptx): the deck's theme and defaults. */
  const docSettings = {
    get(key) { try { return Office.context.document.settings.get(key); } catch (e) { return null; } },
    set(key, value) {
      return new Promise((resolve) => {
        try {
          Office.context.document.settings.set(key, value);
          Office.context.document.settings.saveAsync(() => resolve(true));
        } catch (e) { resolve(false); }
      });
    },
  };

  async function selectedSlideIds() {
    if (!api15) return [];
    return PowerPoint.run(async (ctx) => {
      const sel = ctx.presentation.getSelectedSlides();
      sel.load("items/id");
      await ctx.sync();
      return sel.items.map((s) => s.id);
    });
  }

  /** Every manim2pptx animation in the deck, in deck order. A copied animation gets its own uid here, so that
   *  rebuilding one leaves the other alone. */
  const scenes = inTurn(async () => {
    return PowerPoint.run(async (ctx) => {
      const slides = ctx.presentation.slides;
      slides.load("items/id");
      await ctx.sync();
      slides.items.forEach((s) => s.tags.load("items/key"));
      await ctx.sync();
      const wanted = slides.items.map((s) => {
        const keys = new Set(s.tags.items.map((t) => t.key.toUpperCase()));
        if (!keys.has("M2P_SCENE_UID")) return null;
        const m = {};
        LIGHT.filter((k) => keys.has(k)).forEach((k) => { m[k] = s.tags.getItemOrNullObject(k); m[k].load("value"); });
        return m;
      });
      await ctx.sync();
      const read = wanted.map((w) => w && Object.fromEntries(Object.entries(w).filter(([, t]) => !t.isNullObject).map(([k, t]) => [k, t.value])));
      const found = Animations.find(read.map((tags, at) => ({ id: slides.items[at].id, tags })),
        (at, uid) => slides.items[at].tags.add("M2P_SCENE_UID", uid));
      await ctx.sync();
      return found;
    });
  });

  /** Set tags on slides: entries [{id, key, value}]. */
  async function setTags(entries) {
    return PowerPoint.run(async (ctx) => {
      entries.forEach((e) => ctx.presentation.slides.getItem(e.id).tags.add(e.key, String(e.value)));
      await ctx.sync();
    });
  }

  /** The large tags of one animation (its first slide): code, helper modules, data files. */
  async function heavy(sc) {
    return PowerPoint.run(async (ctx) => {
      const tags = ctx.presentation.slides.getItem(sc.metaId).tags;
      const items = Object.fromEntries(HEAVY.map((k) => { const t = tags.getItemOrNullObject(k); t.load("value"); return [k, t]; }));
      await ctx.sync();
      return Object.fromEntries(Object.entries(items).map(([k, t]) => [k, t.isNullObject ? "" : t.value]));
    });
  }

  /** Scene that contains the (first) selected slide, or null. */
  async function selectedScene() {
    return (await selectedScenes()).scenes[0] || null;
  }

  /** The selected slides and every animation they touch, in deck order. */
  async function selectedScenes() {
    const ids = await selectedSlideIds();
    if (!ids.length) return { ids, scenes: [] };
    const all = await scenes();
    return { ids, scenes: all.filter((s) => s.slides.some((x) => ids.includes(x.id))) };
  }

  /** Call `cb` whenever the selection changes (the slide in view, in Normal view). Returns false if unsupported. */
  function onSelectionChanged(cb) {
    try {
      Office.context.document.addHandlerAsync(Office.EventType.DocumentSelectionChanged, () => cb());
      return true;
    } catch (e) { return false; }
  }

  /** Insert compiled slides after the selection (or at the end); returns the new slides' ids. `only`: ids of
   *  the slides to take from the file, when not all of them. */
  async function insert(pptxB64, afterId, only = null) {
    return PowerPoint.run(async (ctx) => {
      const before = ctx.presentation.slides;
      before.load("items/id");
      await ctx.sync();
      const known = new Set(before.items.map((s) => s.id));
      let target = afterId;
      if (!target && api15) {
        const sel = ctx.presentation.getSelectedSlides();
        sel.load("items/id");
        await ctx.sync();
        if (sel.items.length) target = sel.items[sel.items.length - 1].id;
        // never split an animation: if the selection is inside one, insert after its last slide
        if (target) {
          // only the small uid tag: reading every tag's value would pull each animation's stored code too
          const uids = before.items.map((s) => s.tags.getItemOrNullObject("M2P_SCENE_UID"));
          uids.forEach((t) => t.load("value"));
          await ctx.sync();
          const uidOf = (s) => { const t = uids[before.items.indexOf(s)]; return t.isNullObject ? null : t.value; };
          const i = before.items.findIndex((s) => s.id === target);
          const uid = i >= 0 ? uidOf(before.items[i]) : null;
          if (uid) {
            let j = i;
            while (j + 1 < before.items.length && uidOf(before.items[j + 1]) === uid) j++;
            target = before.items[j].id;
          }
        }
      }
      const opts = { formatting: "KeepSourceFormatting" };
      if (target) opts.targetSlideId = target;
      if (only) opts.sourceSlideIds = only;
      ctx.presentation.insertSlidesFromBase64(pptxB64, opts);
      await ctx.sync();
      const after = ctx.presentation.slides;
      after.load("items/id");
      await ctx.sync();
      const fresh = after.items.map((s) => s.id).filter((id) => !known.has(id));
      if (fresh.length && api15 && ctx.presentation.setSelectedSlides) {
        try { ctx.presentation.setSelectedSlides([fresh[0]]); await ctx.sync(); } catch (e) { /* older hosts */ }
      }
      return fresh;
    });
  }

  /** Swap a scene's slides for new ones: insert them after the old ones, then delete those.
   *  `keep` = position within the animation to leave selected (the slide you were on), default the first.
   *  `groups` = [{after: place of an old slide in the animation, slides: ids in the file}] when slides of yours
   *  sit between the animation's (see keep.py): each group goes to its place, so yours stay where they are. */
  const replace = inTurn(async (scene, pptxB64, keep = 0, groups = []) => {
    const fresh = [];
    try {
      if (!groups.length) fresh.push(...await insert(pptxB64, scene.slides[scene.slides.length - 1].id));
      for (const g of groups) {
        const got = await insert(pptxB64, scene.slides[g.after].id, g.slides);
        fresh.push(...got);
        if (got.length !== g.slides.length) throw new Error("not all slides arrived");
      }
    } catch (e) {
      if (fresh.length) await deleteSlides(fresh).catch(() => {});
      throw new Error(`PowerPoint could not add the new slides (${e.message || e}). The old slides are unchanged; ` +
        "try again, and if it keeps failing save the deck and restart PowerPoint.");
    }
    await deleteScene(scene);
    if (keep > 0 && fresh.length) await selectSlides([fresh[Math.min(keep, fresh.length - 1)]]).catch(() => {});
    return fresh;
  });

  async function deleteSlides(ids) {
    await PowerPoint.run(async (ctx) => {
      ids.forEach((id) => ctx.presentation.slides.getItem(id).delete());
      await ctx.sync();
    });
  }
  const deleteScene = (scene) => deleteSlides(scene.slides.map((s) => s.id));

  async function selectSlides(ids) {
    if (!api15) return;
    await PowerPoint.run(async (ctx) => { ctx.presentation.setSelectedSlides(ids); await ctx.sync(); });
  }

  async function slideIds() {
    return PowerPoint.run(async (ctx) => {
      const slides = ctx.presentation.slides;
      slides.load("items/id");
      await ctx.sync();
      return slides.items.map((s) => s.id);
    });
  }

  const FOOTER = "M2P Footer", NUMBER = "M2P Slide Number";

  /** Keep the footer and slide numbers on every slide in step with the deck (PowerPointApi 1.4 shapes).
   *  cfg: {text, numbers, skipFirst, font, slide: {w, h} in EMU, colour(uid) -> "#RRGGBB"}. A slide's number
   *  goes up on each slide that isn't part of the previous one's animation, so an animation's slides share
   *  one. Boxes are found by name and changed only where they differ. Returns the number of changes. */
  const syncFooter = inTurn(async (cfg) => {
    return PowerPoint.run(async (ctx) => {
      const slides = ctx.presentation.slides;
      slides.load("items/id");
      await ctx.sync();
      const uids = slides.items.map((s) => { const t = s.tags.getItemOrNullObject("M2P_SCENE_UID"); t.load("value"); return t; });
      slides.items.forEach((s) => s.shapes.load("items/name"));
      await ctx.sync();
      const ours = slides.items.map((s) => ({ [FOOTER]: s.shapes.items.filter((x) => x.name === FOOTER),
                                              [NUMBER]: s.shapes.items.filter((x) => x.name === NUMBER) }));
      ours.forEach((o) => [...o[FOOTER], ...o[NUMBER]].forEach((sh) => { sh.textFrame.textRange.load("text"); sh.textFrame.textRange.font.load("color,name,size"); }));
      await ctx.sync();

      const W = cfg.slide.w / 12700, H = cfg.slide.h / 12700; // points
      const size = Math.max(9, Math.min(14, Math.round(H * 0.022)));
      const margin = W * 0.025, boxH = size * 2, top = H - margin * 0.6 - boxH;
      const place = { [FOOTER]: { left: margin, top, width: W * 0.7, height: boxH, align: "Left" },
                      [NUMBER]: { left: W - margin - W * 0.1, top, width: W * 0.1, height: boxH, align: "Right" } };
      let n = 0, prev = null, changed = 0;
      slides.items.forEach((s, i) => {
        const uid = uids[i].isNullObject ? null : uids[i].value;
        if (!uid || uid !== prev) n++;
        prev = uid;
        const show = !(cfg.skipFirst && i === 0);
        const colour = cfg.colour(uid);
        const want = { [FOOTER]: show && cfg.text ? cfg.text : "", [NUMBER]: show && cfg.numbers ? String(n) : "" };
        for (const [name, text] of Object.entries(want)) {
          const have = ours[i][name];
          have.slice(text ? 1 : 0).forEach((sh) => { sh.delete(); changed++; }); // extras, or all when it's off
          if (!text) continue;
          let sh = have[0];
          if (!sh) {
            const at = place[name];
            sh = s.shapes.addTextBox(text, { left: at.left, top: at.top, width: at.width, height: at.height });
            sh.name = name;
            sh.textFrame.verticalAlignment = "Middle";
            sh.textFrame.wordWrap = false;
            sh.textFrame.textRange.paragraphFormat.horizontalAlignment = at.align;
            changed++;
          } else if (sh.textFrame.textRange.text !== text) { sh.textFrame.textRange.text = text; changed++; }
          const f = sh.textFrame.textRange.font;
          if (!have[0] || (f.color || "").toUpperCase() !== colour.toUpperCase()) { f.color = colour; changed += have[0] ? 1 : 0; }
          if (!have[0] || f.size !== size) f.size = size;
          // a box made in this run has nothing loaded: PowerPoint refuses to read its font, so only set it
          if (cfg.font && (!have[0] || f.name !== cfg.font)) { f.name = cfg.font; changed += have[0] ? 1 : 0; }
        }
      });
      await ctx.sync();
      return changed;
    });
  });

  /** Strip manim2pptx tags (before sending a deck outside the team); animations keep working. */
  async function removeMetadata() {
    return PowerPoint.run(async (ctx) => {
      const slides = ctx.presentation.slides;
      slides.load("items/id");
      await ctx.sync();
      slides.items.forEach((s) => s.tags.load("items/key"));
      await ctx.sync();
      let n = 0;
      slides.items.forEach((s) => s.tags.items.forEach((t) => {
        if (t.key.toUpperCase().startsWith("M2P_")) { s.tags.delete(t.key); n++; }
      }));
      await ctx.sync();
      return n;
    });
  }

  /** The presentation's name; "" while it isn't saved. */
  function title() {
    try { return decodeURIComponent((Office.context.document.url || "").split(/[\\/]/).pop().replace(/\.pptx?$/i, "")); } catch (e) { return ""; }
  }
  /** Its theme and slide size: {theme, slide}. */
  const theme = async () => API.theme(await fileBase64());
  const slideSize = async () => (await theme()).slide;

  /** Office's own light or dark theme; null if it doesn't say. */
  function isDark() {
    try {
      const t = Office.context.officeTheme;
      if (typeof t.isDarkTheme === "boolean") return t.isDarkTheme;
      return t.bodyBackgroundColor ? isDarkColor(t.bodyBackgroundColor) : null;
    } catch (e) { return null; }
  }
  function onThemeChanged(cb) {
    try { Office.context.document.addHandlerAsync(Office.EventType.OfficeThemeChanged, cb, () => {}); } catch (e) { /* not in this PowerPoint */ }
  }

  /** The Manim tab's buttons: names = every command, run(name) does it. */
  function onCommands(run, names) {
    if (typeof Office === "undefined" || !Office.actions || !Office.actions.associate) return;
    names.forEach((name) => {
      try {
        Office.actions.associate(name, async (event) => {
          try { if (Office.addin && Office.addin.showAsTaskpane) await Office.addin.showAsTaskpane(); await run(name); }
          finally { if (event && event.completed) event.completed(); }
        });
      } catch (e) { /* duplicate */ }
    });
  }

  /** A finished job's slides, as insert() and replace() take them. */
  const fetchSlides = async (job) => { const { pptx_b64, report } = await API.pptx(job.id); return { slides: pptx_b64, report }; };
  /** The same with what you added to the animation's present slides, and what of it can't be kept (keep.py). */
  async function additions(job, sc) {
    const got = await API.keep(job.id, sc.uid, sc.slides.map((s) => s.index), await fileBytes());
    return { ...got, slides: got.pptx_b64 };
  }

  return { app: "PowerPoint", onSwitched: () => {}, ready, inPowerPoint, supported, title, theme, slideSize, isDark, onThemeChanged, onCommands, docSettings,
           selectedSlideIds, scenes, heavy, selectedScene, setTags, selectedScenes, onSelectionChanged, fetchSlides, additions,
           insert, replace, deleteScene, selectSlides, removeMetadata, bytesToB64, slideIds, syncFooter };
})();

/* manim2pptx: everything that touches PowerPoint (Office.js).
 *
 * Requirement sets used: PowerPointApi 1.2 (insertSlidesFromBase64, Slide.delete),
 * 1.3 (slide tags), 1.5 (selected slides). Outside PowerPoint (the browser studio) every function
 * degrades gracefully: inPowerPoint() is false and the UI offers downloads instead. */
"use strict";

const PPT = (() => {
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

  /** The open presentation as base64 (.pptx), read in 4 MB slices. */
  function fileBase64() {
    return new Promise((resolve, reject) => {
      Office.context.document.getFileAsync(Office.FileType.Compressed, { sliceSize: 4194304 }, (res) => {
        if (res.status !== Office.AsyncResultStatus.Succeeded) return reject(new Error(res.error.message));
        const file = res.value, n = file.sliceCount, parts = new Array(n);
        let got = 0;
        const done = (err) => { file.closeAsync(); err ? reject(err) : resolve(bytesToB64(concat(parts))); };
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

  // Small tags, read whenever the panel follows the selection. The large ones (code, helper modules, data
  // files: megabytes with pictures) are read only for the animation being edited or re-rendered (heavy()).
  const LIGHT = ["M2P_SCENE_UID", "M2P_INDEX", "M2P_SLIDE_COUNT", "M2P_LINE", "M2P_PLAY", "M2P_KIND", "M2P_PRESET", "M2P_NAME",
                 "M2P_VALUES", "M2P_PARAMS", "M2P_THEME", "M2P_OPTIONS", "M2P_SCENE", "M2P_ENGINE", "M2P_VERSION"];
  const HEAVY = ["M2P_SOURCE_GZ_B64", "M2P_DEPS_GZ_B64", "M2P_FILES_GZ_B64"];

  /** Every manim2pptx animation in the deck: slides grouped by M2P_SCENE_UID, in deck order. */
  async function scenes() {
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
      const byUid = new Map();
      slides.items.forEach((s, index) => {
        const w = wanted[index];
        if (!w) return;
        const tags = {};
        Object.entries(w).forEach(([k, item]) => { if (!item.isNullObject) tags[k] = item.value; });
        const uid = tags.M2P_SCENE_UID;
        if (!byUid.has(uid)) byUid.set(uid, { uid, slides: [], meta: null, metaId: null });
        const sc = byUid.get(uid);
        // line of the code behind it; play: which play() made it (to find the line for slides made before lines)
        sc.slides.push({ id: s.id, index, line: Number(tags.M2P_LINE) || 0, play: tags.M2P_PLAY === undefined ? -1 : Number(tags.M2P_PLAY) });
        if (tags.M2P_INDEX === "0" || tags.M2P_SLIDE_COUNT) { sc.meta = tags; sc.metaId = s.id; }
      });
      return [...byUid.values()].filter((s) => s.meta).map(describe);
    });
  }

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

  /** Insert compiled slides after the selection (or at the end); returns the new slides' ids. */
  async function insert(pptxB64, afterId) {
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

  /** Swap a scene's slides for new ones: insert after its last slide, then delete the old block.
   *  `keep` = position within the animation to leave selected (the slide you were on), default the first. */
  async function replace(scene, pptxB64, keep = 0) {
    const lastId = scene.slides[scene.slides.length - 1].id;
    let fresh;
    try {
      fresh = await insert(pptxB64, lastId);
    } catch (e) {
      throw new Error(`PowerPoint could not add the new slides (${e.message || e}). The old slides are unchanged; ` +
        "try again, and if it keeps failing save the deck and restart PowerPoint.");
    }
    await PowerPoint.run(async (ctx) => {
      scene.slides.forEach((s) => ctx.presentation.slides.getItem(s.id).delete());
      await ctx.sync();
    });
    if (keep > 0 && fresh.length) await selectSlides([fresh[Math.min(keep, fresh.length - 1)]]).catch(() => {});
    return fresh;
  }

  async function deleteScene(scene) {
    await PowerPoint.run(async (ctx) => {
      scene.slides.forEach((s) => ctx.presentation.slides.getItem(s.id).delete());
      await ctx.sync();
    });
  }

  async function selectSlides(ids) {
    if (!api15) return;
    await PowerPoint.run(async (ctx) => { ctx.presentation.setSelectedSlides(ids); await ctx.sync(); });
  }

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

  return { ready, inPowerPoint, supported, fileBase64, docSettings, selectedSlideIds, scenes, heavy, selectedScene,
           setTags, selectedScenes, onSelectionChanged, insert, replace, deleteScene, selectSlides, removeMetadata, bytesToB64 };
})();

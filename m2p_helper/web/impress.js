/* manim2pptx: the same functions as ppt.js, for LibreOffice Impress. The panel is a browser window there
 * (?impress=1); what it asks for goes through the helper to the extension inside LibreOffice (impress/manim.py). */
"use strict";

if (new URLSearchParams(location.search).has("impress")) PPT = (() => {
  const { inTurn, find } = Animations;
  const call = async (op, args = {}) => (await API.call("POST", "/api/impress/call", { op, args }, { timeout: 200000 })).result;
  let info = { title: "", slide: null, settings: {} };
  let deck = null; // as last read
  let switched = () => {}; // called when another presentation comes to the front

  async function ready() {
    info = await call("info").catch(() => info);
    return { host: "Impress" };
  }

  /** The slides with their small tags and which are selected. While a slide show runs, as it was before: reading
   *  them would make the show stutter. */
  async function read() {
    if (deck && deck.presenting) {
      if (Date.now() - deck.at < 5000) return deck;
    }
    const now = await call("deck");
    if (now.presenting && deck) Object.assign(deck, { presenting: true, at: Date.now() });
    else {
      const other = deck && deck.doc !== now.doc;
      deck = { ...now, at: Date.now() };
      if (other) { info = await call("info"); switched(); }
    }
    return deck;
  }
  async function animations(slides) {
    const copies = [];
    const found = find(slides, (at, uid) => copies.push({ id: slides[at].id, key: "M2P_SCENE_UID", value: uid }));
    if (copies.length) await call("set_tags", { entries: copies });
    return found;
  }
  const scenes = inTurn(async () => animations((await read()).slides));
  const selectedScenes = inTurn(async () => {
    const { slides, selected } = await read();
    return { ids: selected, scenes: (await animations(slides)).filter((s) => s.slides.some((x) => selected.includes(x.id))) };
  });

  const replace = inTurn((scene, job, keep = 0) => call("replace", { job, ids: scene.slides.map((s) => s.id), keep }));

  /** What you added to an animation's slides, before they are replaced. */
  const additions = async (job, sc) => ({ ...(await call("additions", { ids: sc.slides.map((s) => s.id) })), slides: job.id, report: job.result.report });

  /** The choices from Impress's Manim menu, one by one, for as long as the panel is open. */
  async function onCommands(run) {
    for (;;) {
      try {
        const { command } = await API.call("GET", "/api/impress/events", undefined, { timeout: 40000 });
        if (command) { window.focus(); run(command); }
      } catch (e) { await new Promise((r) => setTimeout(r, 2000)); }
    }
  }

  return {
    ...PPT, app: "Impress", ready, inPowerPoint: () => true, supported: () => true,
    title: () => info.title,
    onSwitched: (cb) => { switched = cb; },
    theme: () => API.call("POST", "/api/impress/theme", {}, { timeout: 60000 }),
    slideSize: async () => (await call("info")).slide,
    isDark: () => null, onThemeChanged: () => {},
    docSettings: {
      get: (key) => (key in info.settings ? info.settings[key] : null),
      async set(key, value) { info.settings[key] = value; await call("set_setting", { key, value }); return true; },
    },
    selectedSlideIds: async () => (await read()).selected, scenes, selectedScenes,
    selectedScene: async () => (await selectedScenes()).scenes[0] || null,
    slideIds: async () => (await read()).slides.map((s) => s.id),
    heavy: (sc) => call("heavy", { id: sc.metaId }),
    setTags: (entries) => call("set_tags", { entries }),
    removeMetadata: () => call("remove_tags"),
    onSelectionChanged: () => false, onCommands,
    fetchSlides: async (job) => ({ slides: job.id, report: job.result.report }),
    insert: (job, after) => call("insert", { job, after: after || null }),
    additions, replace,
    deleteScene: (sc) => call("delete", { ids: sc.slides.map((s) => s.id) }),
    selectSlides: (ids) => call("select", { ids }),
    syncFooter: inTurn(async ({ text, numbers, skipFirst, font, colour }) => {
      const uids = new Set((await read()).slides.map((s) => s.tags.M2P_SCENE_UID).filter(Boolean));
      return call("footer", { text, numbers, skip_first: skipFirst, font, plain: colour(null), colours: Object.fromEntries([...uids].map((u) => [u, colour(u)])) });
    }),
  };
})();

/* A small, faithful-enough mock of Office.js for PowerPoint, used by the UI tests.
 * insertSlidesFromBase64 really parses the .pptx (JSZip) and keeps each slide's tags, so the
 * add-in's metadata round trip (insert -> read tags -> edit -> replace) is tested on real files. */
(() => {
  const NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main";
  const state = window.__ppt = { slides: [], selected: [], nextId: 256, settings: {}, log: [], deckB64: null, handlers: {}, bytesRead: 0, heavyRead: 0 };
  const HEAVY = new Set(["M2P_SOURCE_GZ_B64", "M2P_DEPS_GZ_B64", "M2P_FILES_GZ_B64"]);
  // what PowerPoint does when the person clicks another slide: select it and fire the event
  state.select = (ids) => {
    state.selected = [...ids];
    (state.handlers.documentSelectionChanged || []).forEach((fn) => fn({ type: "documentSelectionChanged" }));
  };
  window.__actions = {};

  async function parsePptx(b64) {
    const zip = await JSZip.loadAsync(b64, { base64: true });
    const xml = async (p) => new DOMParser().parseFromString(await zip.file(p).async("string"), "application/xml");
    const rels = async (p) => {
      const d = p.split("/"); const f = d.pop(); const rp = [...d, "_rels", f + ".rels"].join("/");
      if (!zip.file(rp)) return [];
      const doc = await xml(rp);
      return [...doc.getElementsByTagName("Relationship")].map((r) => ({ id: r.getAttribute("Id"), type: r.getAttribute("Type"),
        target: new URL(r.getAttribute("Target"), "http://x/" + d.join("/") + "/").pathname.slice(1) }));
    };
    const pres = await xml("ppt/presentation.xml");
    const prels = await rels("ppt/presentation.xml");
    const out = [];
    for (const sid of pres.getElementsByTagNameNS(NS_P, "sldId")) {
      const rid = sid.getAttributeNS("http://schemas.openxmlformats.org/officeDocument/2006/relationships", "id");
      const part = prels.find((r) => r.id === rid).target;
      const tags = {};
      for (const r of await rels(part)) {
        if (r.type.endsWith("/tags")) {
          const t = await xml(r.target);
          for (const tg of t.getElementsByTagNameNS(NS_P, "tag")) tags[tg.getAttribute("name")] = tg.getAttribute("val");
        }
      }
      const doc = await xml(part);
      out.push({ tags, shapes: doc.getElementsByTagNameNS(NS_P, "sp").length + doc.getElementsByTagNameNS(NS_P, "pic").length,
                 hasTiming: doc.getElementsByTagNameNS(NS_P, "timing").length > 0 });
    }
    return out;
  }

  function slideProxy(s, queue) {
    // one proxy per slide per PowerPoint.run, as Office returns the same objects after a load
    queue.proxies = queue.proxies || new Map();
    if (queue.proxies.has(s)) return queue.proxies.get(s);
    const proxy = {
      get id() { return s.id; },
      tags: {
        _keysOnly: false,
        // like Office: load("items/key") gives keys without values; the bytes of values read are counted
        load(what) { this._keysOnly = typeof what === "string" && !what.includes("value"); },
        get items() {
          return Object.entries(s.tags).map(([key, value]) => {
            if (!this._keysOnly) { state.bytesRead += value.length; if (HEAVY.has(key)) state.heavyRead += value.length; }
            return this._keysOnly ? { key } : { key, value };
          });
        },
        getItemOrNullObject(key) {
          const v = s.tags[key.toUpperCase()];
          return { load() {}, get isNullObject() { return v === undefined; },
                   get value() { if (v !== undefined) { state.bytesRead += v.length; if (HEAVY.has(key.toUpperCase())) state.heavyRead += v.length; } return v; } };
        },
        delete(key) { queue.push(() => { delete s.tags[key]; }); },
        add(key, value) { queue.push(() => { s.tags[key.toUpperCase()] = value; }); },
      },
      delete() { queue.push(() => { state.slides = state.slides.filter((x) => x !== s); state.log.push(["delete", s.id]); }); },
      // text boxes added by the add-in (the footer); the slide's own shapes are only counted (s.shapes)
      shapes: {
        load() {},
        get items() { return (s.boxes || []).map((b) => boxProxy(s, b, queue)); },
        addTextBox(text, at) {
          const b = { id: `box${state.nextId++}`, name: "", text, ...at, font: {}, align: "Left", valign: "Top" };
          queue.push(() => { (s.boxes = s.boxes || []).push(b); });
          return boxProxy(s, b, queue);
        },
      },
    };
    queue.proxies.set(s, proxy);
    return proxy;
  }

  function boxProxy(s, b, queue) {
    // like PowerPoint: a property can be read only after load() (a box made in this run has none loaded)
    let loaded = false;
    const read = (k) => { if (!loaded) throw new Error(`The property '${k}' is not available. Before reading the property's value, call the load method`); return b.font[k]; };
    const font = { load() { loaded = true; }, get color() { return read("color"); }, set color(v) { b.font.color = v; },
                   get size() { return read("size"); }, set size(v) { b.font.size = v; }, get name() { return read("name"); }, set name(v) { b.font.name = v; } };
    const range = { load() {}, get text() { return b.text; }, set text(v) { b.text = v; }, font,
                    paragraphFormat: { set horizontalAlignment(v) { b.align = v; }, get horizontalAlignment() { return b.align; } } };
    return { get id() { return b.id; }, get name() { return b.name; }, set name(v) { b.name = v; },
             get left() { return b.left; }, get top() { return b.top; }, load() {},
             textFrame: { textRange: range, set verticalAlignment(v) { b.valign = v; }, set wordWrap(v) { b.wrap = v; }, set autoSizeSetting(v) { b.autosize = v; } },
             delete() { queue.push(() => { s.boxes = s.boxes.filter((x) => x !== b); }); } };
  }

  function collection(getItems) {
    return { load() {}, get items() { return getItems(); } };
  }

  window.PowerPoint = {
    InsertSlideFormatting: { keepSourceFormatting: "KeepSourceFormatting", useDestinationTheme: "UseDestinationTheme" },
    run: async (cb) => {
      const queue = [];
      const ctx = {
        presentation: {
          slides: Object.assign(collection(() => state.slides.map((s) => slideProxy(s, queue))), {
            getItem: (id) => { const s = state.slides.find((x) => x.id === id); if (!s) throw new Error("ItemNotFound " + id); return slideProxy(s, queue); },
          }),
          getSelectedSlides: () => collection(() => state.selected.map((id) => state.slides.find((s) => s.id === id)).filter(Boolean)
            .map((s) => slideProxy(s, queue))),
          setSelectedSlides: (ids) => queue.push(() => { state.selected = [...ids]; }),
          insertSlidesFromBase64: (b64, opts) => queue.push(async () => {
            const parsed = await parsePptx(b64);
            const fresh = parsed.map((p) => ({ id: `${state.nextId++}#`, tags: p.tags, shapes: p.shapes, hasTiming: p.hasTiming }));
            let at = state.slides.length;
            if (opts && opts.targetSlideId) {
              const i = state.slides.findIndex((s) => s.id === opts.targetSlideId);
              if (i < 0) throw new Error("target slide not found");
              at = i + 1;
            }
            state.slides.splice(at, 0, ...fresh);
            state.log.push(["insert", fresh.length, opts && opts.formatting, opts && opts.targetSlideId]);
          }),
        },
        sync: async () => { while (queue.length) await queue.shift()(); },
      };
      const r = await cb(ctx);
      await ctx.sync();
      return r;
    },
  };

  window.Office = {
    HostType: { PowerPoint: "PowerPoint" },
    FileType: { Compressed: "compressed" },
    AsyncResultStatus: { Succeeded: "succeeded", Failed: "failed" },
    EventType: { DocumentSelectionChanged: "documentSelectionChanged", OfficeThemeChanged: "officeThemeChanged" },
    onReady: () => Promise.resolve({ host: "PowerPoint", platform: "PC" }),
    actions: { associate: (name, fn) => { window.__actions[name] = fn; } },
    addin: { showAsTaskpane: () => Promise.resolve() },
    context: {
      requirements: { isSetSupported: (set, v) => set === "PowerPointApi" && Number(v) <= 1.5 },
      officeTheme: { bodyBackgroundColor: "#ffffff" },
      document: {
        addHandlerAsync: (type, fn) => { (state.handlers[type] = state.handlers[type] || []).push(fn); },
        settings: {
          get: (k) => (k in state.settings ? state.settings[k] : null),
          set: (k, v) => { state.settings[k] = v; },
          saveAsync: (cb) => cb && cb({ status: "succeeded" }),
        },
        getFileAsync: (type, opts, cb) => {
          const bytes = Uint8Array.from(atob(state.deckB64), (c) => c.charCodeAt(0));
          const size = opts.sliceSize, n = Math.ceil(bytes.length / size);
          cb({ status: "succeeded", value: {
            sliceCount: n, size: bytes.length, closeAsync: () => {},
            getSliceAsync: (i, done) => setTimeout(() => done({ status: "succeeded", value: { data: Array.from(bytes.subarray(i * size, (i + 1) * size)) } }), 1),
          } });
        },
      },
    },
  };
})();

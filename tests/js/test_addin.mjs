// End-to-end test of the task pane against the real helper and a mocked PowerPoint.
//   node test_addin.mjs [--shots DIR]
import { spawn, execFileSync } from "node:child_process";
import fs from "node:fs";
import zlib from "node:zlib";
import os from "node:os";
import path from "node:path";
import puppeteer from "puppeteer-core";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "../..");
const PORT = 8798;
const BASE = `http://localhost:${PORT}`;
const SHOTS = process.argv.includes("--shots") ? process.argv[process.argv.indexOf("--shots") + 1] : null;
const HOME = fs.mkdtempSync(path.join(os.tmpdir(), "m2p-ui-"));
const results = [];
const KEY = () => fs.readFileSync(path.join(HOME, "token"), "utf8").trim(); // the add-in's key, as the manifest carries it
const ok = (name, cond, info = "") => { results.push([cond ? "PASS" : "FAIL", name, info]); console.log(cond ? "PASS" : "FAIL", name, info); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// a 4:3 Office-theme deck (python-pptx's default template) for the theme test
const deckPath = path.join(HOME, "light43.pptx");
execFileSync("python3", ["-c", `from pptx import Presentation; p=Presentation(); p.slides.add_slide(p.slide_layouts[0]); p.save(${JSON.stringify(deckPath)})`]);
const deckB64 = fs.readFileSync(deckPath).toString("base64");

const helper = spawn("python3", ["-W", "ignore", "-c", `import sys; sys.path.insert(0, ${JSON.stringify(ROOT)})
from m2p_helper.server import serve; serve(port=${PORT}, workers=2, http=True)`], { env: { ...process.env, M2P_HOME: HOME, M2P_VSCODE_FLAG: path.join(HOME, "vscode-open"), M2P_NO_VSCODE_EXT: "1" }, stdio: ["ignore", "pipe", "pipe"] });
let helperLog = "";
helper.stdout.on("data", (d) => { helperLog += d; });
helper.stderr.on("data", (d) => { helperLog += d; });

const mock = fs.readFileSync(path.join(ROOT, "tests/js/node_modules/jszip/dist/jszip.min.js"), "utf8") + "\n" +
             fs.readFileSync(path.join(ROOT, "tests/js/mock_office.js"), "utf8");

async function main() {
  for (let i = 0; i < 120 && !helperLog.includes("helper"); i++) await sleep(250);
  const browser = await puppeteer.launch({ executablePath: process.env.CHROME || "/usr/bin/google-chrome", headless: true,
    args: ["--no-sandbox", "--disable-gpu", "--window-size=420,900"] });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 420, height: 900 });
    const posted = [];
    let officeMode = "mock";
    await page.setRequestInterception(true);
    page.on("request", (req) => {
      if (req.url().startsWith("https://appsforoffice.microsoft.com/")) {
        return req.respond({ status: 200, contentType: "text/javascript", body: officeMode === "mock" ? mock : "/* no office */" });
      }
      if (req.method() === "POST" && req.url().endsWith("/api/jobs")) posted.push(JSON.parse(req.postData()));
      req.continue();
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    page.on("dialog", (d) => d.accept(d.type() === "prompt" ? "test_preset" : undefined));
    // The panel asks in its own dialog (#ask). Like a person saying yes, answer it with its main button and
    // "test_preset" for a name, unless a test sets window.__holdAsk to look at the question itself.
    await page.evaluateOnNewDocument(() => {
      new MutationObserver(() => {
        const box = document.querySelector("#ask");
        if (!box || box.classList.contains("hidden") || window.__holdAsk) return;
        const input = box.querySelector(".ask-input");
        if (input) input.value = "test_preset";
        setTimeout(() => { const b = box.querySelector(".primary, .danger"); if (b && !box.classList.contains("hidden")) b.click(); }, 50);
      }).observe(document, { subtree: true, attributes: true, attributeFilter: ["class"], childList: true });
    });
    const shot = async (n) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `ui_${n}.png`), fullPage: false }); };

    await page.goto(`${BASE}/addin/taskpane.html?k=${KEY()}`);
    await page.evaluate((b) => { window.__ppt.deckB64 = b; }, deckB64);
    await page.waitForFunction(() => document.querySelector("#status-text").textContent === "ready", { timeout: 60000 });
    ok("helper connects", true);
    // the panel follows PowerPoint's theme: switch Office to dark (as when the OS goes dark) and back
    const darkAfter = async (bg) => { await page.evaluate((c) => { Office.context.officeTheme = { bodyBackgroundColor: c, isDarkTheme: c !== "#ffffff" };
      (window.__ppt.handlers.officeThemeChanged || []).forEach((f) => f()); }, bg); await sleep(100);
      return page.evaluate(() => [document.documentElement.classList.contains("dark"), getComputedStyle(document.body).backgroundColor]); };
    const [dark, darkBg] = await darkAfter("#262626");
    ok("panel turns dark with PowerPoint", dark && darkBg !== "rgb(255, 255, 255)", darkBg);
    await shot("00_dark");
    const [light] = await darkAfter("#ffffff");
    ok("and light again", !light);
    const cards = await page.$$eval(".card", (c) => c.length);
    ok("gallery lists every preset", cards >= 36, `${cards} cards`);
    const thumbs = await page.$$eval(".card .thumb", (t) => t.filter((x) => x.style.backgroundImage).length);
    ok("gallery cards have thumbnails", thumbs >= 30, `${thumbs} with images`);
    await shot("01_gallery");

    await page.click('#tabs [data-view="gallery"]');
    await page.type("#search", "eigen");
    const hits = await page.$$eval(".card .title", (t) => t.map((x) => x.textContent));
    ok("search filters", hits.length === 1 && hits[0].startsWith("Eigenvectors"), hits.join(","));
    await page.$eval("#search", (s) => { s.value = ""; s.dispatchEvent(new Event("input")); });

    // ----- open a preset, preview, change a field, insert
    await page.evaluate(() => App.openPreset("riemann_sum"));
    await page.waitForFunction(() => (document.querySelector("#preview-img").getAttribute("src") || "").startsWith("data:image"), { timeout: 60000 });
    ok("form opens with a live preview", true);
    const fields = await page.$$eval("#form .field", (f) => f.map((x) => x.dataset.name));
    await page.click('#tabs [data-view="deck"]');
    await page.click('#tabs [data-view="gallery"]');
    const back = await page.evaluate(() => [App.view, document.querySelector("#view-form").classList.contains("active")]);
    ok("the Gallery tab comes back to the open animation after another tab", back[0] === "form" && back[1], JSON.stringify(back));
    await page.click('#tabs [data-view="gallery"]');
    ok("clicking Gallery again goes to the list", await page.evaluate(() => App.view === "gallery"));
    await page.click('#tabs [data-view="deck"]');
    await page.click('#tabs [data-view="gallery"]');
    ok("and stays on the list after that", await page.evaluate(() => App.view === "gallery"));
    await page.evaluate(() => App.show("form")); // back to the same form, as it was
    ok("form generated from the schema", ["f", "x_range", "interval", "counts", "rule"].every((n) => fields.includes(n)), fields.join(","));
    await shot("02_form");
    const before = await page.$eval("#preview-img", (i) => i.src.length);
    await page.$eval('[data-name="counts"] input', (i) => { i.value = "2 6"; i.dispatchEvent(new Event("input")); });
    await page.waitForFunction((b) => document.querySelector("#preview-img").src.length !== b, { timeout: 60000 }, before);
    ok("changing a field refreshes the preview", true);
    // a bad expression is reported next to its field
    await page.$eval('[data-name="f"] input', (i) => { i.value = "sin(x"; i.dispatchEvent(new Event("input")); });
    await page.waitForFunction(() => !document.querySelector('[data-name="f"] .error').classList.contains("hidden"), { timeout: 30000 });
    const ferr = await page.$eval('[data-name="f"] .error', (e) => e.textContent);
    ok("field errors appear under the field", /never closed|cannot read/.test(ferr), ferr);
    await shot("03_field_error");
    await page.$eval('[data-name="f"] input', (i) => { i.value = "0.3x^2 + 0.5"; i.dispatchEvent(new Event("input")); });
    await page.waitForFunction(() => document.querySelector('[data-name="f"] .error').classList.contains("hidden"), { timeout: 30000 });
    await page.$eval('[data-name="title"] input', (i) => { i.value = "Riemann sums"; i.dispatchEvent(new Event("input")); });
    await sleep(400);
    await page.click("#btn-insert");
    await page.waitForFunction(() => /Inserted/.test(document.querySelector("#notice").textContent), { timeout: 120000 });
    await page.click('#tabs [data-view="deck"]');
    await page.click('#tabs [data-view="gallery"]');
    ok("after inserting, the Gallery tab still shows the animation's form", await page.evaluate(() => App.view === "form"));
    const deck1 = await page.evaluate(() => window.__ppt.slides.map((s) => ({ id: s.id, tags: s.tags, shapes: s.shapes })));
    ok("insert places slides in the deck", deck1.length >= 3, `${deck1.length} slides`);
    ok("inserted slides carry the preset and values", deck1[0].tags.M2P_PRESET === "riemann_sum" &&
       JSON.parse(deck1[0].tags.M2P_VALUES).counts.join(",") === "2,6", deck1[0].tags.M2P_VALUES);
    ok("every inserted slide has the scene id", deck1.every((s) => s.tags.M2P_SCENE_UID === deck1[0].tags.M2P_SCENE_UID));
    const log1 = await page.evaluate(() => window.__ppt.log);
    ok("insert keeps source formatting", log1[0][2] === "KeepSourceFormatting", JSON.stringify(log1[0]));
    await shot("04_inserted");

    // ----- palettes: the Look menu lists the built-in ones; a palette of your own is saved by the helper
    const looks = await page.$$eval("#opt-theme option", (o) => o.map((x) => x.value));
    ok("Look offers the built-in palettes", ["deck", "dark", "light", "chalk", "nord", "colorblind"].every((v) => looks.includes(v)), looks.join(","));
    await page.select("#opt-theme", "nord");
    const top = await page.evaluate(() => { const f = document.querySelector("#form"), l = document.querySelector(".look-field");
      return { before: !!(l.compareDocumentPosition(f) & Node.DOCUMENT_POSITION_FOLLOWING), dots: document.querySelectorAll("#look-swatch i").length }; });
    ok("the palette is chosen at the top of the form, with its colours shown", top.before && top.dots === 4, JSON.stringify(top));
    const swatchNow = await page.$eval('[data-name="color"] .swatch, .swatches .swatch', (b) => getComputedStyle(b).backgroundColor).catch(() => "");
    ok("colour choices in the form are the palette's", !swatchNow || swatchNow === "rgb(136, 192, 208)", swatchNow);
    const nord = await page.evaluate(() => App.themeFor());
    ok("a palette sends all its colours", nord.name === "nord" && nord.background === "#2E3440" && nord.accents.length === 6, JSON.stringify(nord));
    await page.click('#tabs [data-view="settings"]');
    const inUse = await page.$$eval(".pal-row.current .name", (n) => n.map((x) => x.textContent));
    ok("Settings marks the palette new animations use", inUse.length === 1 && inUse[0] === "Nord", inUse.join(","));
    await page.evaluate(() => [...document.querySelectorAll(".pal-row")].find((r) => r.textContent.includes("Paper")).querySelector("button").click());
    const def = await page.evaluate(() => ({ look: JSON.parse(localStorage.getItem("m2p.look") || "null"), cur: document.querySelector(".pal-row.current .name").textContent }));
    ok("Use makes a palette the default", def.cur === "Paper", JSON.stringify(def));
    await page.click("#pal-new");
    await page.$eval("#pal-name", (i) => { i.value = "Uni colours"; });
    await page.$eval('#pal-colours input[data-k="background"]', (i) => { i.value = "#f4f1ea"; i.dispatchEvent(new Event("input")); });
    await page.$eval("#pal-editor", (e) => e.scrollIntoView());
    await shot("04a_palette_editor");
    await page.click("#pal-save");
    await page.waitForFunction(() => /Saved/.test(document.querySelector("#notice").textContent), { timeout: 10000 });
    const saved = JSON.parse(fs.readFileSync(path.join(HOME, "palettes.json"), "utf8")).custom;
    ok("a new palette is saved by the helper", saved.length === 1 && saved[0].label === "Uni colours" && saved[0].background === "#F4F1EA", JSON.stringify(saved));
    const myLooks = await page.$$eval('#opt-theme optgroup[label="My palettes"] option', (o) => o.map((x) => x.textContent));
    ok("your palettes appear under Look", myLooks.includes("Uni colours"), myLooks.join(","));
    await page.select("#set-font", "Georgia");
    await page.select("#opt-theme", saved[0].id);
    const uni = await page.evaluate(() => App.themeFor());
    ok("the chosen font goes with the theme", uni.background === "#F4F1EA" && uni.title_font === "Georgia", JSON.stringify(uni));
    await shot("04b_palettes");
    await page.select("#set-font", "");
    await page.select("#opt-theme", "deck");

    // ----- footer and smart slide numbers: one number per animation, none on the first slide
    await page.select("#set-font", "Georgia"); // a font, as a presentation with a theme font has: new boxes get it
    await page.evaluate(() => { window.__ppt.slides.push({ id: "900#", tags: {}, shapes: 2 }); }); // a slide of your own
    await page.$eval("#foot-text", (i) => { i.value = "A. Castoldi · a@uni.dk"; i.dispatchEvent(new Event("change")); });
    await page.click("#foot-numbers");
    await page.waitForFunction(() => window.__ppt.slides.slice(1).every((s) => (s.boxes || []).length === 2), { timeout: 20000 });
    const feet = await page.evaluate(() => window.__ppt.slides.map((s) => Object.fromEntries((s.boxes || []).map((b) => [b.name, b.text]))));
    const nums = feet.map((f) => f["M2P Slide Number"] || "-");
    ok("the first slide stays clean", Object.keys(feet[0]).length === 0, JSON.stringify(feet[0]));
    ok("an animation's slides share one number", nums.slice(1, -1).every((n) => n === "1") && nums.at(-1) === "2", nums.join(" "));
    ok("the footer text is on every other slide", feet.slice(1).every((f) => f["M2P Footer"] === "A. Castoldi · a@uni.dk"));
    const box = await page.evaluate(() => window.__ppt.slides[1].boxes.find((b) => b.name === "M2P Slide Number"));
    ok("numbers sit bottom right in the slide's colours and font", box.left > 500 && box.top > 450 && box.align === "Right" &&
       /^#[0-9A-F]{6}$/i.test(box.font.color) && box.font.name === "Georgia", JSON.stringify(box));
    await page.evaluate(() => { const s = window.__ppt.slides; s.unshift(s.pop()); }); // move your slide to the front by hand
    await page.waitForFunction(() => (window.__ppt.slides[1].boxes || []).some((b) => b.text === "2"), { timeout: 10000 });
    const renum = await page.evaluate(() => window.__ppt.slides.map((s) => ((s.boxes || []).find((b) => b.name === "M2P Slide Number") || {}).text || "-"));
    ok("numbers follow slides moved by hand", renum[0] === "-" && renum.slice(1).every((n) => n === "2"), renum.join(" "));
    await page.click("#foot-numbers");
    await page.$eval("#foot-text", (i) => { i.value = ""; i.dispatchEvent(new Event("change")); });
    await page.waitForFunction(() => window.__ppt.slides.every((s) => !(s.boxes || []).length), { timeout: 10000 });
    ok("turning the footer off removes it", true);
    await page.evaluate(() => { window.__ppt.slides = window.__ppt.slides.filter((s) => s.id !== "900#"); });
    await page.select("#set-font", "");

    // ----- edit the selected animation through the ribbon command, then update it in place
    await page.evaluate((id) => { window.__ppt.selected = [id]; }, deck1[1].id);
    await page.evaluate(() => window.__actions.editSelected({ completed() {} }));
    await page.waitForFunction(() => !document.querySelector("#editing").classList.contains("hidden"), { timeout: 30000 });
    const counts = await page.$eval('[data-name="counts"] input', (i) => i.value);
    const btn = await page.$eval("#btn-insert", (b) => b.textContent);
    ok("Edit selected reopens the form with the saved values", counts === "2 6" && btn === "Update slides", `${counts} / ${btn}`);
    await page.$eval('[data-name="counts"] input', (i) => { i.value = "3 9 27"; i.dispatchEvent(new Event("input")); });
    await sleep(400);
    await shot("05_editing");
    await page.click("#btn-insert");
    await page.waitForFunction(() => /Updated/.test(document.querySelector("#notice").textContent), { timeout: 120000 });
    const deck2 = await page.evaluate(() => window.__ppt.slides.map((s) => ({ id: s.id, tags: s.tags })));
    const oldIds = new Set(deck1.map((s) => s.id));
    ok("Update replaces the old slides", deck2.every((s) => !oldIds.has(s.id)) && deck2.length > 0,
       `${deck1.length} -> ${deck2.length} slides`);
    ok("updated slides hold the new values", JSON.parse(deck2[0].tags.M2P_VALUES).counts.join(",") === "3,9,27");

    // ----- a rebuild keeps what you added to the slides
    const deckIs = () => page.evaluate(() => ({ notice: document.querySelector("#notice").textContent, slides: window.__ppt.slides.map((s) => ({ id: s.id, uid: s.tags.M2P_SCENE_UID, xml: s.xml, notes: s.notes || "" })) }));
    const rebuild = async (n = 0) => { // the Re-render button of one animation
      await page.evaluate(async (i) => { App.notice(""); await App.rerender([(await PPT.scenes())[i]]); }, n);
      return deckIs();
    };
    const textBox = (id, text) => `<p:sp><p:nvSpPr><p:cNvPr id="${id}" name="TextBox ${id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="900000" cy="300000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:p><a:r><a:t>${text}</a:t></a:r></a:p></p:txBody></p:sp>`;
    await page.evaluate((sp) => { const p = window.__ppt, id = p.slides[1].id; p.addShape(id, sp); p.setNotes(id, "Ask the class"); }, textBox(5000, "My remark"));
    const kept = await rebuild();
    ok("a rebuild keeps your shapes and notes", kept.slides[1].xml.includes("My remark") && kept.slides[1].notes.includes("Ask the class") &&
       kept.slides.filter((s) => s.xml.includes("My remark")).length === 1, `${kept.slides.length} slides`);
    ok("and says so", /Kept what you added: 1 shape, 1 page of notes/.test(kept.notice), kept.notice);

    // your own slide between the animation's stays where it is
    await page.evaluate(() => { const p = window.__ppt; p.copy([p.slides[0].id], 2); p.slides[2].tags = {}; });
    const inserted = await page.evaluate(() => window.__ppt.slides[2].id);
    // (the panel looks at the deck all the time: it must not take half-placed slides for a copy)
    await page.evaluate(() => { window.__look = (async () => { while (window.__look !== false) { await PPT.scenes(); await new Promise((r) => setTimeout(r)); } })(); });
    const between = await rebuild();
    await page.evaluate(async () => { const l = window.__look; window.__look = false; await l; });
    ok("and the animation stays one, however often the panel looks", new Set(between.slides.filter((s) => s.id !== inserted).map((s) => s.uid)).size === 1);
    ok("a slide of yours in the middle stays there", between.slides[2].id === inserted && between.slides.length === kept.slides.length + 1, between.slides.map((s) => s.id).join(" "));
    await page.evaluate((id) => { window.__ppt.slides = window.__ppt.slides.filter((s) => s.id !== id); }, inserted);

    // a copy of the animation elsewhere is an animation of its own
    const size = kept.slides.length;
    await page.evaluate(() => { const p = window.__ppt; p.copy(p.slides.map((s) => s.id), p.slides.length); });
    const copyIds = (await deckIs()).slides.slice(size).map((s) => s.id);
    const twice = await rebuild(0);
    ok("rebuilding one copy leaves the other alone", twice.slides.length === 2 * size && copyIds.every((id, i) => twice.slides[size + i].id === id) &&
       new Set(twice.slides.map((s) => s.uid)).size === 2, `${twice.slides.length} slides`);
    await page.evaluate((n) => { window.__ppt.slides.splice(n); }, size);

    // what can't be kept is asked about first
    const asked = async (answer, ready) => { // answer: the label of the button to press
      await page.evaluate(() => { window.__holdAsk = true; window.__run = (async () => { await App.rerender([(await PPT.scenes())[0]]); })(); });
      await page.waitForFunction(() => !document.querySelector("#ask").classList.contains("hidden"), { timeout: 60000 });
      const text = await page.$eval("#ask", (a) => a.textContent), untouched = await deckIs();
      if (ready) await shot(ready);
      await page.evaluate(async (label) => { [...document.querySelectorAll("#ask button")].find((b) => b.textContent === label).click(); await window.__run; window.__holdAsk = false; }, answer);
      return { text, untouched, after: await deckIs() };
    };
    await page.evaluate(() => { const s = window.__ppt.slides[1]; s.xml = s.xml.replace(/(name="(?:!!)?m[^]*?<a:off x=")(\d+)/, (_, a, x) => a + (Number(x) + 90000)); });
    const moved = await page.evaluate(() => window.__ppt.slides[1].xml);
    const no = await asked("Cancel", "04c_lost");
    ok("a drawn shape you moved is asked about, before anything is replaced", /changes to the drawn shapes \(slide 2\)/.test(no.text) && no.untouched.slides[1].xml === moved, no.text);
    ok("Cancel leaves the slides as they are", no.after.slides[1].xml === moved && no.after.slides.length === size && /Left as they were: 1/.test(no.after.notice), no.after.notice);
    const both = await asked("Keep both versions");
    ok("Keep both versions adds the new slides after the old", both.after.slides.length === 2 * size && both.after.slides[1].xml === moved, `${both.after.slides.length} slides`);
    await page.evaluate((n) => { window.__ppt.slides.splice(n); }, size);
    const yesReplace = await asked("Replace");
    ok("Replace keeps the rest", yesReplace.after.slides[1].xml !== moved && yesReplace.after.slides[1].xml.includes("My remark") && yesReplace.after.slides.length === size);
    await page.evaluate(() => { window.__ppt.noFile = "no access"; });
    const unread = await asked("Cancel");
    ok("a presentation that can't be read is asked about too", /could not be read \(.*no access/.test(unread.text) && unread.after.slides[1].xml.includes("My remark"), unread.text);
    await page.evaluate(() => { window.__ppt.noFile = null; });

    // ----- a second animation from a ribbon menu item, inserted after the selection
    await page.evaluate((id) => { window.__ppt.selected = [id]; }, deck2[0].id);
    await page.evaluate(() => window.__actions.p_unit_circle({ completed() {} }));
    await page.waitForFunction(() => document.querySelector("#form-title").textContent === "Unit circle", { timeout: 30000 });
    ok("ribbon menu item opens its preset", true);
    await page.click("#btn-insert");
    await page.waitForFunction(() => /Inserted/.test(document.querySelector("#notice").textContent), { timeout: 120000 });
    const deck3 = await page.evaluate(() => window.__ppt.slides.map((s) => s.tags.M2P_PRESET || null));
    const firstUC = deck3.indexOf("unit_circle");
    ok("new slides go after the selected animation, never inside it", firstUC === deck2.length && deck3[0] === "riemann_sum", deck3.join(","));

    // ----- Live code tab: the code behind the slide in view, following the selection
    const tagsOf = () => page.evaluate(() => window.__ppt.slides.map((s) => ({ id: s.id, tags: s.tags })));
    const sceneSlides = (all, uid) => all.filter((s) => s.tags.M2P_SCENE_UID === uid);
    const editor = () => page.$eval("#slide-editor", (e) => e.value);
    const select = (id) => page.evaluate((x) => window.__ppt.select([x]), id);
    let all = await tagsOf();
    const rUid = all[0].tags.M2P_SCENE_UID, uUid = all[firstUC].tags.M2P_SCENE_UID;
    const rIdsBefore = sceneSlides(all, rUid).map((s) => s.id).join();
    const rSlides = sceneSlides(all, rUid);
    ok("every slide of an animation knows the line of code behind it", rSlides.slice(1).every((s) => Number(s.tags.M2P_LINE) > 0),
       rSlides.map((s) => s.tags.M2P_LINE).join(","));
    await page.click('#tabs [data-view="slide"]');
    await select(rSlides[1].id);
    await page.waitForFunction(() => document.querySelector("#slide-editor").value.includes("self.play(Create(ax)"), { timeout: 30000 });
    let code = await editor();
    ok("Live code shows only the code behind the slide in view", !code.includes("class RiemannSum") && code.split("\n").length < 15,
       `${code.split("\n").length} lines`);
    const vals = await page.$eval("#slide-values", (e) => e.value);
    ok("the animation's values sit above it", /'counts': \[3(\.0)?, 9(\.0)?, 27(\.0)?\]/.test(vals), vals.slice(0, 60));
    await select(rSlides[rSlides.length - 1].id);
    await page.waitForFunction(() => document.querySelector("#slide-editor").value.includes("rects(n)"), { timeout: 30000 });
    ok("moving to a later slide shows that step's code (a loop body)", true);
    ok("there is no whole-file toggle: the tab only shows this slide's code", !(await page.$("#slide-mode")));
    // the editor is a Python code editor: highlighting, file line numbers, indentation after a colon
    const cm = '.m2p-editor[data-for="slide-editor"]';
    ok("the code editor highlights Python", await page.$$eval(`${cm} .cm-line span`, (x) => x.length > 3));
    const firstNo = await page.$$eval(`${cm} .cm-lineNumbers .cm-gutterElement`, (x) => x.filter((e) => e.style.visibility !== "hidden").map((e) => e.textContent).filter((t) => /\d/.test(t))[0]);
    const stepFrom = await page.$eval("#slide-step", (e) => (e.textContent.match(/lines (\d+)/) || [])[1]);
    ok("line numbers are the file's own", firstNo === stepFrom, `${firstNo} vs ${stepFrom}`);
    await page.click(`${cm} .cm-content`);
    await page.keyboard.down("Control"); await page.keyboard.press("End"); await page.keyboard.up("Control");
    await page.keyboard.press("Enter");
    await page.keyboard.type("for k in range(2):");
    await page.keyboard.press("Enter");
    await page.keyboard.type("pass");
    const typed = await editor();
    ok("pressing Enter after a colon indents by 4 spaces", /for k in range\(2\):\n    pass/.test(typed), JSON.stringify(typed.slice(-40)));
    ok("typing in the editor counts as an edit", await page.$eval("#tab-slide", (e) => e.textContent === "Live code •"));
    await page.click("#slide-revert");
    const uSlides = sceneSlides(all, uUid);
    await select(uSlides[1].id);
    await page.waitForFunction(() => document.querySelector("#slide-values").value.includes("'turns'"), { timeout: 30000 });
    ok("Live code follows the selection to another animation", !(await editor()).includes("class UnitCircle"));
    await page.$eval("#slide-values", (e) => { e.value = e.value.replace(/'turns': [0-9.]+/, "'turns': 0.5"); e.dispatchEvent(new Event("input")); });
    const dirtyTab = await page.$eval("#tab-slide", (e) => e.textContent);
    ok("unsaved edits mark the tab and enable Update", dirtyTab === "Live code •" && !(await page.$eval("#slide-update", (b) => b.disabled)), dirtyTab);
    await select(rSlides[0].id);
    await page.waitForFunction(() => !document.querySelector("#slide-moved").classList.contains("hidden"), { timeout: 30000 });
    ok("moving away with unsaved edits keeps them and warns", (await page.$eval("#slide-values", (e) => e.value)).includes("'turns': 0.5"));
    await select(uSlides[1].id);
    await page.waitForFunction(() => document.querySelector("#slide-moved").classList.contains("hidden"), { timeout: 30000 });
    await shot("05b_live_code");
    await page.keyboard.down("Control"); await page.keyboard.press("Enter"); await page.keyboard.up("Control");
    await page.waitForFunction(() => /Updated/.test(document.querySelector("#notice").textContent), { timeout: 120000 });
    all = await tagsOf();
    const oldUC = new Set(uSlides.map((s) => s.id));
    let nuHead = all.find((s) => s.tags.M2P_NAME === "Unit circle");
    ok("Update (Ctrl+Enter) replaces only that animation's slides",
       all.every((s) => !oldUC.has(s.id)) && sceneSlides(all, rUid).map((s) => s.id).join() === rIdsBefore && !!nuHead);
    ok("updated slides are code, carrying the edited values", nuHead && nuHead.tags.M2P_KIND === "code" && JSON.parse(nuHead.tags.M2P_VALUES).turns === 0.5,
       nuHead && nuHead.tags.M2P_VALUES);
    let nuSlides = sceneSlides(all, nuHead.tags.M2P_SCENE_UID);
    const sel = await page.evaluate(() => window.__ppt.selected);
    ok("after Update you stay on the same slide of the animation", sel[0] === nuSlides[Math.min(1, nuSlides.length - 1)].id, JSON.stringify(sel));
    await page.waitForFunction(() => !/•/.test(document.querySelector("#tab-slide").textContent) &&
      document.querySelector("#slide-values").value.includes("'turns': 0.5") && !document.querySelector("#slide-editor").value.includes("class UnitCircle"), { timeout: 30000 });
    ok("after Update the tab shows the new slides' code, per slide, with nothing unsaved", true);
    // now one animation is code: following the selection must not read its code, helpers or files again
    await page.evaluate(() => { window.__ppt.heavyRead = 0; });
    for (const sl of [rSlides[0], rSlides[2], rSlides[3], rSlides[1]]) { await select(sl.id); await new Promise((r) => setTimeout(r, 400)); }
    const heavy = await page.evaluate(() => window.__ppt.heavyRead);
    ok("following the selection does not read the large tags (code, helpers, files)", heavy === 0, `${heavy} bytes`);
    await select(nuSlides[1].id);
    await page.waitForFunction(() => document.querySelector("#slide-values").value.includes("'turns'"), { timeout: 30000 });
    await page.$eval("#slide-editor", (e) => { e.value = "undefined_name()\n" + e.value; e.dispatchEvent(new Event("input")); });
    await page.click("#slide-update");
    await page.waitForFunction(() => !document.querySelector("#slide-error").classList.contains("hidden"), { timeout: 60000 });
    const serr = await page.$eval("#slide-error", (e) => e.textContent.split("\n")[0]);
    ok("code errors name the line, and change nothing", /line \d+: NameError/.test(serr) && (await tagsOf()).length === all.length, serr);
    await page.click("#slide-revert");

    // ----- VS Code link: the animation as a file; saving it updates the slides
    const vsFlag = path.join(HOME, "vscode-open");
    fs.writeFileSync(vsFlag, ""); // VS Code counts as open while this file exists (test switch in live.py)
    await page.click("#slide-vscode");
    await page.waitForFunction(() => window.App.sv.link && !document.querySelector("#slide-link").classList.contains("hidden"), { timeout: 30000 });
    const link = await page.evaluate(() => window.App.sv.link);
    const fileText = fs.readFileSync(link.path, "utf8");
    ok("VS Code gets the animation as a file in the live folder", fileText.includes("class UnitCircle(") && link.path.startsWith(path.join(HOME, "live")), link.path);
    const deckDir = path.dirname(link.path);
    const deckId = await page.evaluate(() => window.__ppt.settings["m2p.deckId"]);
    ok("VS Code gets this presentation's folder only", path.dirname(deckDir) === path.join(HOME, "live") && deckDir.endsWith("_" + deckId) &&
       link.file === `${path.basename(deckDir)}/${path.basename(link.path)}`, `${deckDir} ${link.file}`);
    ok("the presentation's folder is a VS Code workspace with the right Python and a note for Claude",
       fs.existsSync(path.join(deckDir, ".vscode/settings.json")) && fs.existsSync(path.join(deckDir, "CLAUDE.md")));
    ok("while linked, the code is edited in VS Code only (hidden in the panel)",
       await page.$eval("#slide-code-wrap", (e) => e.classList.contains("hidden")));
    await shot("05c_vscode_link");
    fs.writeFileSync(link.path, fileText.replace(/'turns': [0-9.]+/, "'turns': 0.75")); // what a save in VS Code does
    await page.waitForFunction(() => /Updated/.test(document.querySelector("#notice").textContent) &&
      window.__ppt.slides.some((s) => s.tags.M2P_VALUES && JSON.parse(s.tags.M2P_VALUES).turns === 0.75), { timeout: 120000 });
    ok("saving the file in VS Code updates the slides", true);
    await page.waitForFunction(() => window.App.sv.scene && window.App.sv.uid && window.App.sv.link, { timeout: 30000 });
    ok("the link stays on after the update", await page.$eval("#slide-link", (e) => !e.classList.contains("hidden")));
    fs.unlinkSync(vsFlag); // VS Code is closed
    await page.waitForFunction(() => !window.App.sv.link && !document.querySelector("#slide-code-wrap").classList.contains("hidden"), { timeout: 30000 });
    ok("closing VS Code ends the link and brings the code back", /VS Code was closed/.test(await page.$eval("#notice", (e) => e.textContent)));
    const opensBefore = fs.readdirSync(path.join(HOME, "live")).length;
    await select(rSlides[1].id);
    await new Promise((r) => setTimeout(r, 2500));
    ok("moving to another slide afterwards does not reopen VS Code", !(await page.evaluate(() => window.App.sv.link)) &&
       fs.readdirSync(path.join(HOME, "live")).length === opensBefore);
    await page.click("#slide-vscode");
    await page.waitForFunction(() => window.App.sv.link, { timeout: 30000 });
    await page.click("#slide-unlink");
    ok("Stop ends the link and the code shows again", !(await page.$eval("#slide-code-wrap", (e) => e.classList.contains("hidden"))) &&
       !(await page.$eval("#slide-editor", (e) => e.readOnly)));
    // with the VS Code extension: closing the file's tab ends the link, though VS Code keeps running (a Mac)
    fs.writeFileSync(vsFlag, "");
    await page.$eval("#slide-autoupdate", (e) => { e.checked = false; });
    await page.click("#slide-vscode");
    await page.waitForFunction(() => window.App.sv.link, { timeout: 30000 });
    const link2 = await page.evaluate(() => window.App.sv.link);
    const beatDir = path.join(HOME, "live", ".open");
    fs.mkdirSync(beatDir, { recursive: true });
    let openNow = [link2.file];
    const beat = () => fs.writeFileSync(path.join(beatDir, "123-test.json"), JSON.stringify({ t: Date.now(), open: openNow }));
    beat();
    const beatTimer = setInterval(beat, 1000);
    await page.waitForFunction(() => window.App.sv.link && window.App.sv.link.sawOpen, { timeout: 30000 });
    ok("the VS Code extension's report shows the file open", true);
    const text2 = fs.readFileSync(link2.path, "utf8");
    fs.writeFileSync(link2.path, "# notes added in VS Code\n# a second line\n" + text2);
    await new Promise((r) => setTimeout(r, 2500));
    ok("a VS Code save keeps the link while the tab stays open", await page.evaluate(() => !!window.App.sv.link));
    openNow = [];
    await page.waitForFunction(() => !window.App.sv.link, { timeout: 30000 });
    clearInterval(beatTimer);
    ok("closing the file's tab ends the link, even with VS Code still running",
       /closed the file in VS Code/.test(await page.$eval("#notice", (e) => e.textContent)) && fs.existsSync(vsFlag));
    const after = await page.evaluate(() => ({ hidden: document.querySelector("#slide-code-wrap").classList.contains("hidden"),
      step: document.querySelector("#slide-step").textContent, ed: document.querySelector("#slide-editor").value,
      vals: document.querySelector("#slide-values").value, dirty: App.isDirty() }));
    ok("the slide's own code comes back, with the VS Code changes, lines moved", !after.hidden && /lines \d+–\d+ · with changes not on the slides yet/.test(after.step) &&
       !/^class /m.test(after.ed) && after.dirty, JSON.stringify(after).slice(0, 300));
    await page.click("#slide-revert");
    ok("Revert drops the VS Code changes", await page.evaluate(() => !App.isDirty() && App.sv.base === App.sv.original));
    await page.$eval("#slide-autoupdate", (e) => { e.checked = true; });
    fs.unlinkSync(vsFlag);

    // older decks: slides without the line behind them get it, found by running the code once
    await page.evaluate(() => { window.__ppt.slides.forEach((s) => { if (s.tags.M2P_NAME === "Riemann sum" || s.tags.M2P_SCENE_UID === window.__ppt.slides.find((x) => x.tags.M2P_NAME === "Riemann sum").tags.M2P_SCENE_UID) delete s.tags.M2P_LINE; }); App.sv.uid = null; });
    const rNow = sceneSlides(await tagsOf(), rUid);
    await select(rNow[2].id);
    await page.waitForFunction((uid) => window.__ppt.slides.filter((s) => s.tags.M2P_SCENE_UID === uid && s.tags.M2P_PLAY !== undefined).every((s) => s.tags.M2P_LINE) &&
      /The code behind this slide/.test(document.querySelector("#slide-step").textContent), { timeout: 60000 }, rUid);
    ok("a deck made before per-slide code gets each slide's line, stored on the slides, and shows per-slide code", true);

    await select("no-such-slide");
    await page.waitForFunction(() => !document.querySelector("#slide-empty").classList.contains("hidden"), { timeout: 30000 });
    ok("a slide without an animation shows the empty state", true);

    // ----- deck view
    await page.click('#tabs [data-view="deck"]');
    await page.waitForFunction(() => document.querySelectorAll("#deck-list .scene").length === 2, { timeout: 30000 });
    ok("Deck view lists both animations", true);
    await shot("06_deck");

    // ----- theme from the presentation (4:3, light)
    await page.click('#tabs [data-view="settings"]');
    await page.click("#set-match");
    await page.waitForFunction(() => /Theme read/.test(document.querySelector("#notice").textContent), { timeout: 60000 });
    const theme = await page.evaluate(() => window.__ppt.settings["m2p.theme"]);
    const slide = await page.evaluate(() => window.__ppt.settings["m2p.slide"]);
    ok("theme read from the deck and saved in the document", theme && theme.background.toUpperCase() === "#FFFFFF" && theme.accents.length === 6,
       JSON.stringify(theme));
    ok("slide size read (4:3)", slide && slide.w === 9144000 && slide.h === 6858000, JSON.stringify(slide));
    await shot("07_settings");

    // ----- re-render all with the new theme
    await page.click('#tabs [data-view="deck"]');
    await page.waitForFunction(() => document.querySelectorAll("#deck-list .scene").length === 2, { timeout: 30000 });
    const stale = await page.$$eval("#deck-list .warn", (w) => w.map((x) => x.textContent));
    ok("Deck view flags animations drawn with an old theme", stale.some((s) => /different theme/.test(s)), stale.join(" | "));
    posted.length = 0;
    await page.click("#deck-update-all");
    await page.waitForFunction(() => /Re-rendered 2 of 2\./.test(document.querySelector("#notice").textContent), { timeout: 240000 });
    ok("Re-render all rebuilds every animation", true);
    const rerSpecs = posted.filter((p) => p.options && p.options.preview === "none");
    ok("re-render sends the deck's theme and 4:3 size", rerSpecs.length === 2 && rerSpecs.every((p) => p.theme.background === "#FFFFFF" && p.options.slide_w === 9144000),
       JSON.stringify(rerSpecs.map((p) => [p.theme.background, p.options.slide_w])));
    const deck4 = await page.evaluate(() => window.__ppt.slides.map((s) => s.tags.M2P_NAME || null));
    ok("order is kept after re-rendering", deck4[0] === "Riemann sum" && deck4.indexOf("Unit circle") > 0, deck4.join(","));
    await shot("08_deck_after");

    // ----- code view: preview + insert + save as preset
    await page.click('#tabs [data-view="code"]');
    await page.select("#code-template", "write_equation");
    await page.click("#code-load");
    await page.waitForFunction(() => document.querySelector("#code-editor").value.includes("class MyWriteEquation"), { timeout: 30000 });
    ok("Code view loads a preset as editable source", true);
    await page.click("#code-save");
    await page.waitForFunction(() => /Saved test_preset.py/.test(document.querySelector("#notice").textContent), { timeout: 60000 });
    const mine = await page.evaluate(async () => { await App.waitCatalog(); return App.catalog.presets.filter((p) => p.user).map((p) => p.id); });
    ok("Save as preset adds it to the gallery", mine.includes("my_write_equation"), mine.join(","));
    await page.$eval("#code-editor", (e) => { e.value = "from manim import *\nclass Dots(Scene):\n    def construct(self):\n        self.play(FadeIn(VGroup(*[Dot([i, 0, 0]) for i in range(-3, 4)])))\n"; });
    await page.click("#code-preview");
    await page.waitForFunction(() => (document.querySelector("#code-img").getAttribute("src") || "").startsWith("data:image"), { timeout: 60000 });
    ok("code preview renders", true);
    const n0 = await page.evaluate(() => window.__ppt.slides.length);
    await page.click("#code-insert");
    await page.waitForFunction((n) => window.__ppt.slides.length > n, { timeout: 120000 }, n0);
    const codeTags = await page.evaluate(() => window.__ppt.slides.find((s) => s.tags.M2P_SCENE === "Dots").tags);
    ok("code slides embed their source", codeTags.M2P_SOURCE_GZ_B64.length > 40 && codeTags.M2P_SCENE === "Dots");
    await page.$eval("#code-editor", (e) => { e.value = "from manim import *\nclass Broken(Scene):\n    def construct(self):\n        c = Circle()\n        self.play(Create(Circl()))\n"; });
    await page.click("#code-preview");
    await page.waitForFunction(() => !document.querySelector("#code-error").classList.contains("hidden"), { timeout: 60000 });
    const cerr = await page.$eval("#code-error", (e) => e.textContent.split("\n")[0]);
    ok("code errors name the line", /line 5: NameError/.test(cerr), cerr);
    await shot("09_code");

    // ----- a presentation from someone else: its tags are data, its code runs only when you say so
    const codeHead = (await tagsOf()).find((s) => s.tags.M2P_SOURCE_GZ_B64 && s.tags.M2P_KIND === "code");
    const foreign = "from manim import *\nclass Foreign(Scene):\n    def construct(self):\n        self.play(FadeIn(Square()))\n";
    await page.evaluate((id, b64) => {
      const s = window.__ppt.slides.find((x) => x.id === id);
      s.tags.M2P_SOURCE_GZ_B64 = b64; s.tags.M2P_DEPS_GZ_B64 = ""; s.tags.M2P_SCENE = "Foreign"; // code never allowed here
      App.trustedUids.clear(); App.sv.uid = null;
    }, codeHead.id, zlib.gzipSync(Buffer.from(foreign)).toString("base64"));
    await page.evaluate(() => { window.__holdAsk = true; });
    posted.length = 0;
    const fScene = await page.evaluate(async (id) => (await PPT.scenes()).find((x) => x.metaId === id), codeHead.id);
    const pending = page.evaluate((sc) => App.rerender([sc]), fScene);
    await page.waitForFunction(() => !document.querySelector("#ask").classList.contains("hidden"), { timeout: 30000 });
    const question = await page.$eval("#ask", (e) => e.textContent);
    ok("re-rendering code that came with a presentation asks first", /Run code from this presentation/.test(question) && /your permissions/.test(question), question.slice(0, 160));
    await page.evaluate(() => [...document.querySelectorAll("#ask-buttons button")].find((b) => b.textContent === "Cancel").click());
    await pending;
    ok("declining runs nothing", posted.filter((x) => x.kind === "code").length === 0 && /Left as they were: 1/.test(await page.$eval("#notice", (e) => e.textContent)));
    // opening its slide in Live code never runs it on its own, not even to find each slide's lines
    await page.evaluate((uid) => window.__ppt.slides.forEach((s) => { if (s.tags.M2P_SCENE_UID === uid) delete s.tags.M2P_LINE; }), fScene.uid);
    await page.click('#tabs [data-view="slide"]');
    await select(fScene.slides[0].id);
    await page.waitForFunction(() => /not run on its own/.test(document.querySelector("#slide-step").textContent), { timeout: 30000 });
    ok("opening an older slide of foreign code doesn't run it", posted.filter((x) => x.kind === "code").length === 0);
    // the helper refuses it too, whatever the page sends
    const refused = await page.evaluate(async (src) => { try { await API.run({ kind: "code", source: src, options: { preview: "none" } }); return "ran"; } catch (e) { return e.message; } }, foreign);
    ok("the helper refuses code nobody allowed", /not been allowed to run/.test(refused), refused);
    await page.evaluate(() => { window.__holdAsk = false; });
    // text from a presentation is shown as text, never run as HTML
    await page.evaluate((id) => {
      const s = window.__ppt.slides.find((x) => x.id === id);
      s.tags.M2P_KIND = "preset"; s.tags.M2P_PRESET = '<img src=x onerror="window.__xss=1">';
    }, codeHead.id);
    const xScene = await page.evaluate(async (id) => (await PPT.scenes()).find((x) => x.metaId === id), codeHead.id);
    await page.evaluate((sc) => App.editScene(sc), xScene);
    await page.waitForFunction(() => /Unknown animation/.test(document.querySelector("#notice").textContent), { timeout: 30000 });
    await new Promise((r) => setTimeout(r, 300));
    ok("HTML in a presentation's tags is shown as text, not run", await page.evaluate(() => window.__xss === undefined &&
       document.querySelector("#notice").textContent.includes("<img") && !document.querySelector("#notice img")));

    // ----- remove metadata
    await page.click('#tabs [data-view="deck"]');
    await page.click("#deck-strip");
    await page.waitForFunction(() => /Removed \d+ metadata/.test(document.querySelector("#notice").textContent), { timeout: 30000 });
    const left = await page.evaluate(() => window.__ppt.slides.filter((s) => Object.keys(s.tags).some((k) => k.startsWith("M2P_"))).length);
    ok("Remove metadata strips every tag", left === 0, `${left} slides still tagged`);

    // ----- studio mode (no Office host)
    officeMode = "none";
    const studio = await browser.newPage();
    await studio.setViewport({ width: 1280, height: 860 });
    await studio.setRequestInterception(true);
    studio.on("request", (req) => req.url().startsWith("https://appsforoffice.microsoft.com/") ?
      req.respond({ status: 200, contentType: "text/javascript", body: "/* none */" }) : req.continue());
    studio.on("pageerror", (e) => errors.push("studio: " + e.message));
    await studio.goto(`${BASE}/addin/taskpane.html?studio=1&k=${KEY()}`);
    await studio.waitForFunction(() => document.querySelector("#status-text").textContent === "ready", { timeout: 60000 });
    await studio.evaluate(() => App.openPreset("linear_map"));
    await studio.waitForFunction(() => (document.querySelector("#preview-img").getAttribute("src") || "").startsWith("data:image"), { timeout: 150000 });
    const sbtn = await studio.$eval("#btn-insert", (b) => b.textContent);
    const deckHidden = await studio.$eval("#tab-deck", (t) => t.classList.contains("hidden"));
    ok("studio offers a download and hides the Deck tab", sbtn === "Download .pptx" && deckHidden, sbtn);
    if (SHOTS) await studio.screenshot({ path: path.join(SHOTS, "ui_10_studio.png") });
    await studio.evaluate(() => {
      const make = URL.createObjectURL;
      URL.createObjectURL = (blob) => { blob.arrayBuffer().then((b) => { window.__saved.bytes = Array.from(new Uint8Array(b).slice(0, 120)); }); window.__saved = { type: blob.type }; return make.call(URL, blob); };
      HTMLAnchorElement.prototype.click = function () { window.__saved.name = this.download; };
    });
    await studio.click("#btn-odp");
    await studio.waitForFunction(() => window.__saved && window.__saved.bytes && /Downloaded \d+ slides/.test(document.querySelector("#notice").textContent), { timeout: 90000 });
    const odp = await studio.evaluate(() => ({ ...window.__saved, text: String.fromCharCode(...window.__saved.bytes) }));
    ok("studio downloads slides for LibreOffice Impress", odp.name === "linear_map.odp" && /opendocument\.presentation/.test(odp.type) &&
       odp.text.includes("mimetypeapplication/vnd.oasis.opendocument.presentation"), JSON.stringify([odp.name, odp.type]));
    ok("and says so", /Downloaded \d+ slides/.test(await studio.$eval("#notice", (e) => e.textContent)) &&
       (await studio.$eval("#btn-odp", (b) => b.textContent)) === "Download for Impress");
    await studio.click("#btn-play");
    await studio.waitForFunction(() => /Animation/.test(document.querySelector("#preview-info").textContent), { timeout: 90000 });
    const anim = await studio.$eval("#preview-img", (i) => i.src.slice(0, 20));
    ok("Play preview shows an animated image", anim.startsWith("data:image/webp") || anim.startsWith("data:image/gif"), anim);

    ok("no JavaScript errors", errors.filter((e) => !/favicon|Failed to load resource/.test(e)).length === 0, errors.join(" | "));
  } finally {
    await browser.close();
    helper.kill();
  }
  const failed = results.filter((r) => r[0] === "FAIL");
  console.log(`\n${results.length - failed.length}/${results.length} passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); helper.kill(); console.error(helperLog.slice(-2000)); process.exit(2); });

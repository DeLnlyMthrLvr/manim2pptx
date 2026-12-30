/* The side panel with a real LibreOffice Impress: installs the extension in a profile of its own, chooses from
 * its menu, and inserts, edits, re-renders and deletes animations.   node tests/js/test_impress.mjs   */
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const HERE = path.dirname(fileURLToPath(import.meta.url)), ROOT = path.resolve(HERE, "../..");
const PORT = 8799, OFFICE = 8798, BASE = `http://localhost:${PORT}`;
const PY = process.env.PYTHON || "python3";                // has manim2pptx
const MAC = process.platform === "darwin", APP = "/Applications/LibreOffice.app/Contents";
const SOFFICE = MAC ? `${APP}/MacOS/soffice` : "soffice";
const OFFICE_PY = process.env.OFFICE_PYTHON || (MAC ? `${APP}/Resources/python` : "/usr/bin/python3"); // has LibreOffice's uno module
const CHROME = process.env.CHROME || (MAC ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "/usr/bin/google-chrome");
const SHOTS = process.env.SHOTS;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "m2p-impress-"));
const env = { ...process.env, M2P_HOME: path.join(tmp, "home"), M2P_LO_PROFILE: path.join(tmp, "profile"), M2P_NO_VSCODE_EXT: "1" };
const results = [], started = [];
const ok = (name, cond, detail = "") => { results.push(!!cond); console.log(`${cond ? "ok  " : "FAIL"} ${name}${cond ? "" : "  -> " + detail}`); };
// LibreOffice and its Python get none of this environment's own Python (oxt.clean_env does the same)
const plain = Object.fromEntries(Object.entries(env).filter(([k]) => !/^(LD_LIBRARY_PATH|PYTHON.*|VIRTUAL_ENV)$/.test(k)));
plain.PATH = "/usr/sbin:/usr/bin:/sbin:/bin";
const office = (...args) => JSON.parse(execFileSync(OFFICE_PY, [path.join(HERE, "office.py"), String(OFFICE), ...args.map(String)], { env: plain, timeout: 90000 }).toString() || "null");
const run = (cmd, args, vars = env) => { const p = spawn(cmd, args, { env: vars, cwd: ROOT, stdio: ["ignore", "ignore", "inherit"] }); started.push(p); return p; };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  run(PY, ["-m", "m2p_helper", "serve", "--http", "--port", String(PORT), "--workers", "1"]);
  // what `m2p setup` does, with this helper's address
  const made = execFileSync(PY, ["-c", `
import os, m2p_presets
from pathlib import Path
from m2p_helper import oxt
from m2p_helper.server import token
if os.environ.get("AS_SCRIPT"): oxt.AS_SCRIPT = True  # as on a Mac
out = oxt.build(Path(os.environ["M2P_HOME"], "manim2pptx.oxt"), "${BASE}", token(), "", {"categories": m2p_presets.CATEGORIES, "presets": m2p_presets.catalog()})
tool = oxt.unopkg()
print(oxt.install(out, tool) or oxt.installed(tool), oxt.command_url("COMMAND"))`], { env, cwd: ROOT }).toString().trim();
  const menu = (command) => office("menu", made.split(" ").at(-1).replace("COMMAND", command));
  ok("the extension installs", /^\d+\.\d+\.\d+/.test(made), made);
  const KEY = fs.readFileSync(path.join(env.M2P_HOME, "token"), "utf8").trim();

  // Chrome as the extension finds it: it writes down the address instead of opening a window
  const bin = path.join(tmp, "bin"), opened = path.join(tmp, "opened");
  fs.mkdirSync(bin);
  fs.writeFileSync(path.join(bin, MAC ? "open" : "google-chrome"), `#!/bin/sh\necho "$@" >> ${opened}\n`, { mode: 0o755 });
  run(SOFFICE, [`-env:UserInstallation=file://${env.M2P_LO_PROFILE}`, "--headless", "--norestore", "--nologo", "--nofirststartwizard",
    `--accept=socket,host=127.0.0.1,port=${OFFICE};urp;`], { ...plain, PATH: `${bin}:${plain.PATH}` });
  const deckFile = path.join(tmp, "deck.fodp");
  fs.writeFileSync(deckFile, DECK);
  office("open", `file://${deckFile}`);

  menu("p_vector_addition");
  for (let i = 0; i < 50 && !fs.existsSync(opened); i++) await wait(100);
  const args = fs.readFileSync(opened, "utf8").trim();
  ok("the menu opens the panel in a window of its own", args.includes(`--app=${BASE}/addin/taskpane.html?impress=1&t=`) && args.includes(" --window-size"), args);
  ok("without the key on its command line", !args.includes(KEY));

  const browser = await puppeteer.launch({ executablePath: CHROME, headless: true, args: ["--no-sandbox", "--disable-gpu"] });
  try {
    const page = await browser.newPage(), errors = [];
    await page.setViewport({ width: 460, height: 900 });
    await page.setRequestInterception(true);
    page.on("request", (r) => (r.url().startsWith("https://appsforoffice.microsoft.com/") ? r.respond({ status: 200, contentType: "text/javascript", body: "" }) : r.continue()));
    page.on("pageerror", (e) => errors.push(e.message));
    const shot = async (n) => SHOTS && page.screenshot({ path: path.join(SHOTS, `impress_${n}.png`) });
    const notice = () => page.$eval("#notice", (e) => (e.classList.contains("hidden") ? "" : e.textContent));
    const until = (fn, ...a) => page.waitForFunction(fn, { timeout: 60000 }, ...a).catch(async (e) => { await shot("failed"); throw new Error(`${e.message}; the panel says: ${await notice()}`); });
    const idle = () => until(() => !App.busy);
    await page.goto(args.match(/--app=(\S+)/)[1]);
    await until(() => App.view === "form" && App.preset && App.preset.id === "vector_addition");
    ok("the panel opens on what was chosen in the menu", true);
    ok("it knows it is next to Impress", await page.evaluate(() => PPT.app === "Impress" && !App.studio && document.querySelector("#btn-insert").textContent === "Insert slides"));
    await shot("form");

    office("go", 0);
    await idle();
    await page.click("#btn-insert");
    await until(() => /Inserted/.test(document.querySelector("#notice").textContent) || App.view === "none");
    let st = office("state");
    const n = st.slides.length - 2;
    ok("Insert puts the slides after the one in view", n === 7 && st.slides[0].texts[0] === "First" && st.slides.at(-1).texts[0] === "Second" &&
       st.slides.slice(1, -1).every((s) => s.tags > 5) && st.at === 1, JSON.stringify(st).slice(0, 400));
    ok("with their effects", st.slides.slice(2, -1).every((s) => s.effects > 5), JSON.stringify(st.slides.map((s) => s.effects)));
    ok("and leaves no hidden presentation open", st.documents === 1, st.documents);

    // live code follows the slide in view, and updates it in place
    menu("showSlide");
    await until(() => App.view === "slide");
    office("go", 3);
    await until(() => /slide 3 of 7/.test(document.querySelector("#slide-where").textContent));
    ok("Live code shows the slide in view", /from the Vector addition preset/.test(await page.$eval("#slide-where", (e) => e.textContent)));
    await shot("live");
    const v = await page.evaluate(() => App.ed.values.get());
    await page.evaluate((t) => { const ta = document.querySelector("#slide-values"); ta.value = t; ta.dispatchEvent(new Event("input", { bubbles: true })); }, v.replace(/'u': \[[^\]]*\]/, "'u': [1.0, 2.0]"));
    const uid = await page.evaluate(() => App.sv.uid);
    await until(() => !document.querySelector("#slide-update").disabled);
    await page.click("#slide-update");
    await until((u) => App.sv.uid && App.sv.uid !== u && !App.busy, uid);
    st = office("state");
    ok("an update replaces its slides in place", st.slides.length === n + 2 && st.slides[0].texts[0] === "First" && st.slides.at(-1).texts[0] === "Second", JSON.stringify(st.slides.map((s) => s.shapes)));
    ok("and stays on the slide you were on", st.at === 3, st.at);

    // the footer goes on every slide but the first, and an animation's slides share a number
    menu("showSettings");
    await until(() => App.view === "settings");
    await page.$eval("#foot-text", (i) => { i.value = "A. Castoldi"; i.dispatchEvent(new Event("change")); });
    await page.click("#foot-numbers");
    const footers = () => [0, 1, 5, 8].map((i) => Object.entries(office("look", i).texts).filter(([, v]) => v[0].startsWith("M2P ")).map(([t]) => t).sort().reverse().join("|"));
    for (let i = 0; i < 40 && footers()[3] !== "A. Castoldi|3"; i++) await wait(500);
    ok("footer and slide numbers", JSON.stringify(footers()) === JSON.stringify(["", "A. Castoldi|2", "A. Castoldi|2", "A. Castoldi|3"]), JSON.stringify(footers()));
    await shot("settings");

    // a rebuild keeps what you added
    office("write", 2, "In front", 2000);
    office("write", 2, "Behind", 5000, "behind");
    office("write", 3, "On a click", 9000, "", "click");
    office("note", 4, "Breathe here");
    office("hide", 5);
    const was = [2, 3].map((n) => office("look", n));
    const again = async () => { // Re-render, until it is done
      await idle();
      await page.evaluate(() => { document.querySelector("#notice").textContent = ""; });
      menu("rerenderSelected");
    };
    office("go", 2);
    await again();
    await until(() => /Updated/.test(document.querySelector("#notice").textContent));
    ok("a rebuild says what it kept", /Kept what you added: 3 shapes, 1 page of notes, 1 slide setting/.test(await notice()), await notice());
    const now = [2, 3, 4, 5].map((n) => office("look", n));
    const near = (a, b) => a && b && Math.abs(a[1] - b[1]) < 5 && Math.abs(a[2] - b[2]) < 5 && a[0] === b[0];
    ok("your text boxes are where they were, in the same layer", near(now[0].texts["In front"], was[0].texts["In front"]) && near(now[0].texts.Behind, was[0].texts.Behind) &&
       now[0].texts.Behind[3] === 0 && now[0].texts["In front"][3] > now[0].count - 4, JSON.stringify([was[0].texts, now[0].texts, now[0].count]));
    ok("with their own effects", JSON.stringify(now[1].steps) === "[false,true]" && JSON.stringify(was[1].steps) === "[false,true]", JSON.stringify([was[1].steps, now[1].steps]));
    ok("your notes and hidden slides stay", now[2].notes === "Breathe here" && now[3].visible === false && now[2].visible, JSON.stringify(now.slice(2)));
    ok("nothing is doubled", office("state").slides.length === n + 2 && Object.values(now[0].texts).filter((v) => !v[0].startsWith("M2P ")).length === 2, JSON.stringify(now[0].texts));

    // what can't be kept is asked about
    office("go", 2);
    office("move", 2);
    await again();
    await until(() => !document.querySelector("#ask").classList.contains("hidden"));
    const asked = await page.$eval("#ask-body", (e) => e.textContent);
    ok("a drawn shape you moved is asked about", /changes to the drawn shapes \(slide 3\)/.test(asked), asked);
    await shot("ask");
    await page.evaluate(() => [...document.querySelectorAll("#ask-buttons button")].find((b) => b.textContent === "Cancel").click());
    await idle();
    ok("Cancel changes nothing", office("state").slides.length === n + 2);

    // the deck list, after saving and opening the presentation again
    office("save", `file://${tmp}/saved.odp`, "reopen");
    const listed = async () => { // the list, once nothing refreshes it any more
      const turn = await page.evaluate(() => App.deckTurn || 0);
      menu("showDeck");
      await until((t) => App.deckTurn > t && document.querySelectorAll("#deck-list .scene").length > 0, turn);
      await wait(1500);
      await until(() => document.querySelectorAll("#deck-list .scene").length > 0);
    };
    await listed();
    const row = await page.$eval("#deck-list", (e) => e.textContent);
    ok("a saved presentation keeps its animations editable", /slides 2–8/.test(row) && !/deleted or moved/.test(row), row);
    await shot("deck");
    await page.evaluate(() => [...document.querySelectorAll("#deck-list button")].find((b) => b.textContent === "Delete").click());
    await until(() => !document.querySelector("#ask").classList.contains("hidden"));
    await page.evaluate(() => [...document.querySelectorAll("#ask-buttons button")].find((b) => b.textContent === "Delete").click());
    await until(() => /No Manim animations/.test(document.querySelector("#deck-sub").textContent));
    st = office("state");
    ok("Delete removes its slides only", st.slides.length === 2, st.slides.length);

    // a title: yours stays when you reword it on the slide, until you change it in the form
    office("go", 0);
    menu("p_linear_map");
    await until(() => App.view === "form" && App.preset.id === "linear_map");
    const title = async (t) => { await page.evaluate((x) => { App.values.title = x; }, t); await idle(); await page.click("#btn-insert"); };
    await title("Shear");
    await until(() => /Inserted 5 slides/.test(document.querySelector("#notice").textContent));
    office("retitle", 2, "Shear, slowly");
    const heads = () => office("state").slides.slice(1, 6).map((x) => x.texts.find((t) => !/^(A\. Castoldi|\d+)$/.test(t))).join("|");
    await again();
    await until(() => /Updated/.test(document.querySelector("#notice").textContent));
    ok("a title you reworded stays", heads() === "Shear|Shear, slowly|Shear|Shear|Shear" && /1 edited title/.test(await notice()), heads() + (await notice()));
    office("go", 1);
    menu("editSelected");
    await until(() => App.view === "form" && App.editing);
    await title("Shear map");
    await until(() => /Updated/.test(document.querySelector("#notice").textContent) && !App.busy);
    ok("unless you change it in the form too", heads() === Array(5).fill("Shear map").join("|"), heads());
    const footed = () => office("state").slides.slice(1, 6).every((x) => x.texts.filter((t) => t === "A. Castoldi").length === 1);
    const settle = async () => { for (let i = 0; i < 40 && !footed(); i++) await wait(250); await wait(3000); };
    await settle();
    office("undo");
    await settle();
    ok("Undo takes an update back in one step, with its footer", heads() === "Shear|Shear, slowly|Shear|Shear|Shear" && footed() && office("state").slides.length === 7, heads());
    office("redo");
    await settle();
    ok("and Redo brings it again", heads() === Array(5).fill("Shear map").join("|") && footed(), heads());
    for (let i = 0; i < 5; i++) office("remove", 1);

    // a surface: pictures and groups of hundreds of shapes
    office("go", 0);
    menu("p_surface_plot");
    await until(() => App.view === "form" && App.preset.id === "surface_plot");
    await idle();
    await page.evaluate(() => { App.values.resolution = 12; });
    await page.click("#btn-insert");
    await until(() => /Inserted 4 slides/.test(document.querySelector("#notice").textContent));
    ok("a 3D surface goes in", office("state").slides[2].tags > 5);
    menu("showDeck");
    await until(() => [...document.querySelectorAll("#deck-list .tags")].some((e) => e.textContent === "Surface plot"));
    for (let i = 0; i < 4; i++) office("remove", 1);

    // your own code, then one of its slides duplicated: Impress drops a duplicated slide's tags
    office("go", 0);
    menu("showCode");
    await until(() => App.view === "code");
    await page.evaluate(() => { const t = document.querySelector("#code-editor"); t.value = "from manim import *\nclass One(Scene):\n    def construct(self):\n        self.play(FadeIn(Square()))\n"; t.dispatchEvent(new Event("input", { bubbles: true })); });
    await page.click("#code-insert");
    await until(() => /Inserted 2 slides/.test(document.querySelector("#notice").textContent));
    office("duplicate", 2);
    await listed();
    st = office("state");
    ok("your own scene goes in from code", st.slides.length === 5 && st.slides[2].effects > 3, JSON.stringify(st.slides));
    ok("a duplicated slide knows where it came from", st.slides[3].tags > 5, JSON.stringify(st.slides.map((s) => s.tags)));
    await wait(4000);
    const feet = office("state").slides[3].texts.filter((t) => t === "A. Castoldi").length;
    ok("and has one footer", feet === 1, feet);

    // the same code with one more step: what is yours stays with its line
    office("write", 2, "At the square");
    const grown = await page.evaluate(async () => {
      const sc = (await PPT.scenes()).find((s) => s.scene === "One");
      const source = "from manim import *\nclass One(Scene):\n    def construct(self):\n        self.play(FadeIn(Square()))\n        self.play(FadeIn(Circle()))\n        self.play(FadeIn(Dot()))\n";
      const job = await API.run({ kind: "code", source, scene: "One", trust: true, options: { pacing: "click", preview: "none" } });
      return App.rebuild(sc, job);
    });
    st = office("state");
    ok("an animation that gains steps keeps what you added in its place", /4 slides replace/.test(grown) &&
       st.slides.findIndex((x) => x.texts.includes("At the square")) === 2 && st.slides.filter((x) => x.texts.includes("At the square")).length === 1, grown + JSON.stringify(st.slides.map((x) => x.texts)));

    // the presentation's look
    ok("the look of the presentation is read by itself", await page.evaluate(() => App.deckTheme.background === "#102030"));
    menu("matchTheme");
    await until(() => /Theme read/.test(document.querySelector("#notice").textContent));
    const t = await page.evaluate(() => ({ ...App.deckTheme, slide: App.slide }));
    ok("Match deck theme reads its colours, fonts and size", t.background === "#102030" && t.text === "#FFEEDD" && t.font === "DejaVu Serif" && Math.abs(t.slide.w - 10080000) < 1000,
       JSON.stringify(t));
    ok("no JavaScript errors", !errors.length, errors.join(" | "));
    if (process.env.KEEP) { console.log(await notice()); await wait(1e9); }
  } finally { await browser.close(); }
}

const DECK = `<?xml version="1.0"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0" office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.presentation">
<office:styles><style:style style:name="M-title" style:family="presentation"><style:text-properties fo:color="#ffeedd" fo:font-family="DejaVu Sans"/></style:style>
<style:style style:name="M-outline1" style:family="presentation"><style:text-properties fo:color="#ffeedd" fo:font-family="DejaVu Serif"/></style:style></office:styles>
<office:automatic-styles><style:page-layout style:name="P"><style:page-layout-properties fo:margin="0cm" fo:page-width="28cm" fo:page-height="15.75cm" style:print-orientation="landscape"/></style:page-layout>
<style:style style:name="D" style:family="drawing-page"><style:drawing-page-properties draw:fill="solid" draw:fill-color="#102030"/></style:style></office:automatic-styles>
<office:master-styles><style:master-page style:name="M" style:page-layout-name="P" draw:style-name="D"/></office:master-styles>
<office:body><office:presentation>${["First", "Second"].map((t) => `<draw:page draw:name="${t}" draw:master-page-name="M"><draw:frame svg:x="2cm" svg:y="2cm" svg:width="10cm" svg:height="2cm"><draw:text-box><text:p>${t}</text:p></draw:text-box></draw:frame></draw:page>`).join("")}</office:presentation></office:body></office:document>`;

const stop = () => { started.forEach((p) => p.kill()); try { execFileSync("pkill", ["-9", "-f", env.M2P_LO_PROFILE]); } catch (e) { /* none left */ } fs.rmSync(tmp, { recursive: true, force: true }); };
main().catch((e) => { console.error(e); results.push(false); }).finally(() => {
  stop();
  console.log(`\n${results.filter(Boolean).length}/${results.length} passed`);
  process.exit(results.every(Boolean) ? 0 : 1);
});

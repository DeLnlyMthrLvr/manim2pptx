// Drive the task pane over a real deck in the mocked PowerPoint, against the real helper: per-slide code,
// Update on the given animations (timed), and a walk through many slides. Not part of the quick suite.
//   node deck_check.mjs DECK.pptx [SceneName ...]
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import puppeteer from "puppeteer-core";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "../..");
const PORT = 8797;
const [deckPath, ...scenes] = process.argv.slice(2);
const HOME = fs.mkdtempSync(path.join(os.tmpdir(), "m2p-deck-"));
const results = [];
const ok = (name, cond, info = "") => { results.push(cond); console.log(cond ? "PASS" : "FAIL", name, info); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const helper = spawn("python3", ["-W", "ignore", "-c", `import sys; sys.path.insert(0, ${JSON.stringify(ROOT)})
from m2p_helper.server import serve; serve(port=${PORT}, workers=2, http=True)`],
  { env: { ...process.env, M2P_HOME: HOME, M2P_NO_VSCODE_EXT: "1" }, stdio: ["ignore", "pipe", "pipe"] });
let helperLog = "";
helper.stdout.on("data", (d) => { helperLog += d; });
helper.stderr.on("data", (d) => { helperLog += d; });
const mock = fs.readFileSync(path.join(ROOT, "tests/js/node_modules/jszip/dist/jszip.min.js"), "utf8") + "\n" +
             fs.readFileSync(path.join(ROOT, "tests/js/mock_office.js"), "utf8");

async function main() {
  for (let i = 0; i < 120 && !helperLog.includes("helper"); i++) await sleep(250);
  const browser = await puppeteer.launch({ executablePath: process.env.CHROME || "/usr/bin/google-chrome", headless: true,
    args: ["--no-sandbox", "--disable-gpu", "--window-size=420,900"], protocolTimeout: 600000 });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 420, height: 900 });
    await page.setRequestInterception(true);
    page.on("request", (req) => req.url().startsWith("https://appsforoffice.microsoft.com/")
      ? req.respond({ status: 200, contentType: "text/javascript", body: mock }) : req.continue());
    // answer the panel's questions with their main button, as a person running their own deck would
    await page.evaluateOnNewDocument(() => {
      new MutationObserver(() => {
        const box = document.querySelector("#ask");
        if (!box || box.classList.contains("hidden")) return;
        setTimeout(() => { const b = box.querySelector(".primary"); if (b && !box.classList.contains("hidden")) b.click(); }, 50);
      }).observe(document, { subtree: true, attributes: true, attributeFilter: ["class"], childList: true });
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error" && !/404/.test(m.text())) errors.push(m.text()); });
    await page.goto(`http://localhost:${PORT}/addin/taskpane.html?k=${fs.readFileSync(path.join(HOME, "token"), "utf8").trim()}`);
    await page.waitForFunction(() => document.querySelector("#status-text").textContent === "ready", { timeout: 60000 });
    const b64 = fs.readFileSync(deckPath).toString("base64");
    let t = Date.now();
    await page.evaluate(async (b) => {
      await PowerPoint.run(async (ctx) => { ctx.presentation.insertSlidesFromBase64(b); await ctx.sync(); });
    }, b64);
    const n = await page.evaluate(() => window.__ppt.slides.length);
    ok("deck loaded", n > 0, `${n} slides, ${((Date.now() - t) / 1000).toFixed(1)} s`);
    await page.click('#tabs [data-view="slide"]');
    const slides = () => page.evaluate(() => window.__ppt.slides.map((s) => ({ id: s.id, scene: s.tags.M2P_SCENE, uid: s.tags.M2P_SCENE_UID,
      play: s.tags.M2P_PLAY, line: s.tags.M2P_LINE })));
    const select = (id) => page.evaluate((x) => window.__ppt.select([x]), id);
    const view = () => page.evaluate(() => ({ step: document.querySelector("#slide-step").textContent,
      err: document.querySelector("#slide-error").classList.contains("hidden") ? "" : document.querySelector("#slide-error").textContent,
      ed: document.querySelector("#slide-editor").value, name: document.querySelector("#slide-name").textContent }));

    for (const scene of scenes) {
      let all = await slides();
      const mine = all.filter((s) => s.scene === scene);
      if (!mine.length) { ok(`${scene}: found`, false); continue; }
      const target = mine[Math.min(2, mine.length - 1)];
      t = Date.now();
      await select(target.id);
      await page.waitForFunction((uid) => App.sv.uid === uid && App.sv.original && (/The code behind this slide|whole animation|failed/.test(document.querySelector("#slide-step").textContent) ||
        !document.querySelector("#slide-error").classList.contains("hidden")), { timeout: 300000 }, target.uid);
      let v = await view();
      if (/whole animation/.test(v.step) && !mine.some((s) => s.line)) {
        await page.waitForFunction(() => /The code behind this slide|failed/.test(document.querySelector("#slide-step").textContent), { timeout: 300000 });
        v = await view();
      }
      all = await slides();
      const withLine = all.filter((s) => s.scene === scene && s.play !== undefined && s.line).length;
      ok(`${scene}: per-slide code`, /The code behind this slide/.test(v.step) && !v.err,
         `${((Date.now() - t) / 1000).toFixed(1)} s · ${v.step} · lines stored on ${withLine}/${mine.filter((s) => s.play !== undefined).length} slides ${v.err}`);
      // a harmless edit, then Update: time it
      await page.$eval("#slide-editor", (e) => { e.value = e.value + "\n# checked"; e.dispatchEvent(new Event("input")); });
      t = Date.now();
      await page.click("#slide-update");
      await page.waitForFunction(() => /Updated/.test(document.querySelector("#notice").textContent) ||
        !document.querySelector("#slide-error").classList.contains("hidden"), { timeout: 900000 });
      v = await view();
      const after = (await slides()).filter((s) => s.scene === scene);
      ok(`${scene}: Update`, !v.err && after.length && after.every((s) => !mine.some((m) => m.id === s.id)),
         `${((Date.now() - t) / 1000).toFixed(1)} s, ${after.length} slides ${v.err.slice(0, 300)}`);
      await page.evaluate(() => { document.querySelector("#notice").textContent = ""; });
    }

    // walk: every 5th slide, the panel follows without errors
    const all = await slides();
    let worst = 0, bad = [];
    for (let i = 0; i < all.length; i += 5) {
      t = Date.now();
      await select(all[i].id);
      await sleep(150);
      await page.waitForFunction(() => !/Loading/.test(document.querySelector("#slide-editor").value), { timeout: 60000 }).catch(() => {});
      worst = Math.max(worst, Date.now() - t);
      const v = await view();
      if (all[i].uid && (v.err || !(/The code behind this slide|whole animation|Finding/.test(v.step)))) bad.push(`${i}: ${v.step} ${v.err}`.slice(0, 160));
    }
    ok("walking the deck: every animation slide shows its code", bad.length === 0, `slowest ${worst} ms ${bad.slice(0, 5).join(" | ")}`);
    ok("no JavaScript errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  } finally {
    await browser.close();
    helper.kill();
  }
  console.log(`${results.filter(Boolean).length}/${results.length} passed`);
  process.exit(results.every(Boolean) ? 0 : 1);
}
main().catch((e) => { console.error(e); helper.kill(); process.exit(2); });

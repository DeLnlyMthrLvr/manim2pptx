// The VS Code extension against a stand-in `vscode` module: which live files it reports open, per window.
//   node test_vscode_ext.cjs
const fs = require("fs");
const os = require("os");
const path = require("path");
const Module = require("module");

const HOME = fs.mkdtempSync(path.join(os.tmpdir(), "m2p-ext-"));
process.env.M2P_HOME = HOME;
const LIVE = path.join(HOME, "live");
fs.mkdirSync(LIVE, { recursive: true });
const listeners = [];
const tabs = [];
const fake = {
  window: { tabGroups: { all: [{ tabs }], onDidChangeTabs: (fn) => { listeners.push(fn); return { dispose() {} }; } } },
  workspace: { onDidOpenTextDocument: () => ({ dispose() {} }), onDidCloseTextDocument: () => ({ dispose() {} }) },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === "vscode" ? fake : load.call(this, req, ...rest); };
const ext = require(path.join(__dirname, "../../m2p_helper/vscode/extension.js"));
const file = (p) => ({ input: { uri: { scheme: "file", fsPath: p } } });

let fails = 0;
const ok = (name, cond, info = "") => { console.log(cond ? "PASS" : "FAIL", name, info); if (!cond) fails++; };
const beats = () => fs.readdirSync(path.join(LIVE, ".open")).filter((f) => f.endsWith(".json"))
  .map((f) => JSON.parse(fs.readFileSync(path.join(LIVE, ".open", f), "utf8")));

(async () => {
  const DECK = path.join(LIVE, "talk_x9");
  tabs.push(file(path.join(DECK, "weak_phase_ab12.py")), file(path.join(HOME, "elsewhere.py")), file(path.join(DECK, "notes.txt")));
  tabs.push(file(path.join(LIVE, "old_root_file.py")), file(path.join(LIVE, ".open", "x.py")), file(path.join(DECK, "sub", "deep.py")));
  tabs.push({ input: { modified: { scheme: "file", fsPath: path.join(DECK, "ctf_cd34.py") } } }); // a diff tab
  tabs.push({ input: {} }); // a settings or welcome tab
  const subs = [];
  ext.activate({ subscriptions: subs });
  let b = beats();
  ok("reports the live .py files open in tabs, nothing else", b.length === 1 && JSON.stringify(b[0].open) === '["talk_x9/ctf_cd34.py","talk_x9/weak_phase_ab12.py"]', JSON.stringify(b));
  tabs.splice(0, 1);
  listeners.forEach((fn) => fn());
  await new Promise((r) => setTimeout(r, 200));
  b = beats();
  ok("closing a tab is reported at once", JSON.stringify(b[0].open) === '["talk_x9/ctf_cd34.py"]', JSON.stringify(b));
  const t0 = b[0].t;
  await new Promise((r) => setTimeout(r, 2300));
  ok("a heartbeat every two seconds", beats()[0].t > t0);
  subs.forEach((s) => s.dispose());
  ok("closing the window removes its report", beats().length === 0);
  fs.rmSync(HOME, { recursive: true, force: true });
  process.exit(fails ? 1 : 0);
})();

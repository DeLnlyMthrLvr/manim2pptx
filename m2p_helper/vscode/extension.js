// manim2pptx Live code: tells the PowerPoint add-in which slide files are open in this VS Code window.
//
// The add-in hides an animation's code in its Live code tab while you edit it here, and shows it again when
// you stop: when you close the file's tab or this window, or quit VS Code. Checking whether VS Code is
// running can't tell that (on a Mac, VS Code keeps running with no window open), so this extension writes,
// every two seconds, the names of the live files open in this window's tabs to a small file in the live
// folder, which the helper reads. Nothing leaves your computer.
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");

const HOME = process.env.M2P_HOME || path.join(os.homedir(), ".manim2pptx");
const LIVE = path.join(HOME, "live");
const DIR = path.join(LIVE, ".open"); // one file per VS Code window; its existence means "the extension is here"
const BEAT_MS = 2000;

function same(a, b) {
  return process.platform === "win32" || process.platform === "darwin" ? a.toLowerCase() === b.toLowerCase() : a === b;
}

/** Paths in the live folder (e.g. "thesis_talk_ab12/weak_phase_cd34.py") of the live files open in a tab of this window. */
function openLiveFiles() {
  const names = new Set();
  const groups = vscode.window.tabGroups ? vscode.window.tabGroups.all : [];
  for (const group of groups) {
    for (const tab of group.tabs) {
      const input = tab.input || {};
      const uri = input.uri || input.modified; // a text tab, or a diff tab
      if (!uri || uri.scheme !== "file") continue;
      const p = uri.fsPath;
      const deck = path.dirname(p); // a presentation's folder in the live folder, then the file
      if (same(path.dirname(deck), LIVE) && !path.basename(deck).startsWith(".") && p.endsWith(".py")) {
        names.add(`${path.basename(deck)}/${path.basename(p)}`);
      }
    }
  }
  return [...names].sort();
}

function activate(context) {
  const me = path.join(DIR, `${process.pid}-${Math.random().toString(36).slice(2, 8)}.json`);
  const write = () => {
    try {
      fs.mkdirSync(DIR, { recursive: true });
      fs.writeFileSync(me + ".tmp", JSON.stringify({ t: Date.now(), open: openLiveFiles() }));
      fs.renameSync(me + ".tmp", me); // never a half-written file
    } catch (e) { /* the live folder may not exist yet: nothing to report */ }
  };
  write();
  const timer = setInterval(write, BEAT_MS);
  const now = () => setTimeout(write, 50); // after VS Code has updated its tabs
  const subs = [vscode.workspace.onDidOpenTextDocument(now), vscode.workspace.onDidCloseTextDocument(now)];
  if (vscode.window.tabGroups) subs.push(vscode.window.tabGroups.onDidChangeTabs(now));
  context.subscriptions.push(...subs, { dispose: () => { clearInterval(timer); try { fs.unlinkSync(me); } catch (e) { /* gone */ } } });
}

function deactivate() {}

module.exports = { activate, deactivate, openLiveFiles };

# Changelog

Versions follow semantic versioning: 0.x while the add-in is being tested in real PowerPoint.
The version lives only in `m2p_helper/__init__.py`. Bump it in every pull request that changes what
users see, and move its notes from Unreleased to the new version, so `m2p --version` always tells which
code runs.

## 0.4.1 (2026-12-22)

- Every preset has its own icon in the ribbon's menus (change of basis, determinant, eigenvectors… no longer
  share their subject's icon). Your own presets keep their subject's icon.
- The Manim tab refreshes itself: after an update that changed the ribbon, the helper waits until PowerPoint
  is closed and then clears its add-in cache, so quitting and reopening PowerPoint is enough. The side panel
  says when that is needed, and explains if macOS refused access (then `m2p ribbon` in a terminal).
- Clearing the cache no longer stops on a file it may not delete; it says which and why.

## 0.4.0 (2026-12-22)

- **Live code on the ribbon**: a *Live code* button, first on the Manim tab, opens the tab directly. When the
  ribbon changes, `m2p update` clears PowerPoint's add-in cache (Mac and Windows, as Microsoft documents it;
  other sideloaded add-ins are kept) so the new buttons show; `m2p ribbon` does it by hand.
- **Fix: updates timing out.** The helper did its TLS handshake on the one thread that accepts connections,
  so a single connection that opened without speaking (browsers open spare ones) froze every request until it
  closed. Handshakes now run per connection, with a time limit.
- Jobs report progress per recorded and compiled step (shown on the button), and stop only after 5 minutes
  without progress or an hour in all, instead of after a fixed 10 minutes. The panel retries a dropped poll,
  allows time to upload large animations, retries the slide download, and explains PowerPoint insert errors.
- Compiled LaTeX is kept between jobs (`~/.manim2pptx/cache/tex`, up to 200 MB): updating a scene that redraws
  formulas every frame went from 103 s to 39 s on the second run.
- **Per-slide code for older decks**: slides made before 0.3.0 get their line by running the code once, stored
  in the deck; `m2p repair` adds it too, for code and preset animations.
- **VS Code link ends when you close the file**: a small bundled VS Code extension reports which live files
  are open in a tab, so closing the tab or window brings the code back even while VS Code keeps running (as it
  does on a Mac). Without it, quitting VS Code still ends the link.
- After VS Code changes, each slide shows its own lines, followed to where they moved, instead of a "changes
  not on the slides yet" note that hid the code.
- Inserting an animation read every tag of every slide; it now reads the one it needs.

## 0.3.2 (2026-12-21)

- Data files travel too: pictures and data a code animation reads from its own folders are recorded and
  stored with its slides (`M2P_FILES_GZ_B64`, up to 12 MB per animation), and written back next to the
  code when it re-renders. Decks are now self-contained.
- `m2p repair deck.pptx --from <folder>`: stores helper modules and data files in a deck made before this,
  without changing its slides (`--no-files` for helpers only). The error for a missing module points to it.
- The side panel reads an animation's code, helpers and files only when it opens or re-renders that
  animation; following the selection reads small tags only (it used to read every animation's code).

## 0.3.1 (2026-12-21)

- Helper modules travel with the slides: local `.py` files a scene imports (`from talk import *`) are found
  and stored in the deck (`M2P_DEPS_GZ_B64`), and re-rendering writes them back next to the code. Older
  decks can use the library folder `~/.manim2pptx/lib`, which every code animation imports from.
- Clear errors for a missing module (what to put where) and a missing picture or data file.
- Fix: helper workers kept modules from earlier jobs loaded, so a later job could run a stale helper.
- VS Code link: the code is edited in VS Code only while linked; closing VS Code ends the link and brings the
  code back (a last save is still applied), and Follow slides never relaunches a closed VS Code. Changes not
  yet on the slides when the link ends can be applied (Update) or dropped (Revert).

## 0.3.0 (2026-12-21)

- `m2p update`: pulls the latest code, switches a frozen install to an editable one, refreshes the
  ribbon and restarts the helper. `m2p` warns on every command, `m2p status` and the side panel warn too,
  when the running copy is a frozen snapshot of a clone that `git pull` can't reach. `m2p --version` and
  `m2p status` show the git commit; status also flags a helper still running older code.
- The version lives only in `m2p_helper/__init__.py`; `pyproject.toml` and the engine read it.
- Live code tab: follows the slide in view and shows the code behind it, the lines between its click
  points, with the animation's values (`PARAMS`) above. Presets appear as their own code with your values.
  Update slides (Ctrl+Enter) re-renders only that animation, in place, keeping you on the same slide.
  Edits on several slides of one animation are kept together; unsaved edits survive moving away.
  Only the slide's code shows there; the whole file is for VS Code. Ribbon button: Slide code.
- Python code editor (CodeMirror 6, bundled in `m2p_helper/web/vendor`, built from `tools/codemirror`) in
  Live code, Values and the Code tab: syntax colours, file line numbers, auto-indent after `:`, Tab and
  Shift+Tab, bracket matching, undo, search, and completion of Manim names and preset helpers
  (`GET /api/completions`).
- VS Code link: the animation opens as a file in a ready workspace (`~/.manim2pptx/live`, with the
  helper's Python and a CLAUDE.md); saving updates the slides, and VS Code follows the slide you select.
- Compiler: every slide records the line of code that made it (`M2P_LINE`); presets render through their
  generated code, so those lines match what Live code shows.
- Helper: `POST /api/scene-source`, `POST /api/live/open`, `GET /api/live/file`; code scenes made from
  presets keep their values, title and name. `m2p restart` restarts the background helper (macOS, Linux).
- Fix: previews in one panel could cancel previews in another open panel, and a Preview click could
  cancel a waiting Update or Insert in the Code view.
- Fix: a preset opened right after the panel loaded (e.g. from the ribbon) could fail with
  "Unknown animation", because "ready" showed before the preset list had arrived.
- Tests: the Office schemas are in `tests/schemas/`, so schema checks run from a fresh clone. 37 Python
  tests; 54 side-panel checks, 21 of them for Live code and the VS Code link.

## 0.2.0 (2026-12-21)

First full add-in and helper.

- Preset library: 36 presets in 8 subjects (functions, calculus, linear algebra, probability,
  signals, 3D, machine learning, equations and diagrams), each with a typed schema that becomes a form.
- Safe maths expressions: `0.3x^2 + 2x`, implicit multiplication, scientific notation, field-level errors.
- Helper (`m2p`): warm worker pool, jobs with progress and cancel, cache, still and animated previews,
  deck theme reader, token, Host and Origin checks, localhost-only.
- Add-in: Manim ribbon tab (category menus, Edit selected, Re-render, Animations in deck,
  Match deck theme, Re-render all), task pane with gallery, forms, code view, deck view, settings;
  browser studio mode.
- Setup: local certificate authority limited to localhost, trust on Windows, macOS and Linux,
  add-in registration, start at login, `m2p status` and `m2p uninstall`.
- Compiler: slide width option (4:3 decks), extra tags, optional source embedding.
- Tests: 33 Python tests, 33 task-pane checks against a mocked PowerPoint (`tests/js`).

## 0.1.0 (2026-12-20)

Prototype compiler: Manim scenes to native slides with Morph keyframes, flipbooks and native
effects; metadata tags; schema validation; test, stress and thesis decks.

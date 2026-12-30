# Changelog

Versions follow semantic versioning. From 1.0.0, a breaking change (to presets, the slides' metadata or the
commands) needs a new major version.
The version lives only in `m2p_helper/__init__.py`. Bump it in every pull request that changes what
users see, and move its notes from Unreleased to the new version, so `m2p --version` always tells which
code runs.

## 1.4.0 (2026-12-30)

- **A rebuild in Impress keeps what you added**, as in PowerPoint: your text boxes, pictures and other shapes
  move to the new slides, at the same step, in front of or behind the drawing as before, with their own effects.
  So do notes you wrote, titles you reworded, hidden slides, backgrounds and transitions. The panel lists what it
  can't keep and asks first: drawn shapes you moved, changed effects, comments, and the place of a slide of your
  own between an animation's steps.
- **Undo** in Impress takes a whole update back in one step, with its footer and slide numbers.
- **Footer and slide numbers in Impress**, from the panel's Settings, with one number per animation.
- **Impress on a Mac:** installing the Manim menu could fail with "couldn't connect to pipe", because
  macOS stops a program that LibreOffice uses for it. On a Mac the menu is now a script, which needs no such program.
- **LibreOffice 26.8:** slides could not be inserted, because it no longer has a function the menu used.

## 1.3.0 (2026-12-30)

- **Manim inside LibreOffice Impress.** `m2p setup` adds a **Manim** menu to Impress when LibreOffice is
  installed; if you already use manim2pptx, `m2p restart` offers it once. The menu opens the same panel as in
  PowerPoint, in a window next to Impress: the gallery and forms with live previews, your own code, Live code
  for the slide in view, VS Code, the list of animations, and the presentation's colours and fonts.
  Animations go in, are updated and are deleted in place.
- A rebuild in Impress asks before it deletes something you added to the slides. (Carrying it over, as in
  PowerPoint, and the footer are not there yet.)
- **Updates:** `m2p restart` also updates the Impress menu, and asks you to close LibreOffice if it has to.
- The panel's address in a browser (`m2p open`, Impress) no longer holds the helper's key, only a ticket that
  works once.
- **Fix:** when the helper wasn't running, the panel suggested `m2p start`, which doesn't exist. It is
  `m2p restart`.
- **Fix:** the list of animations could show an outdated state when it was refreshed twice in a row.

## 1.2.0 (2026-12-30)

- **Animations for LibreOffice Impress.** `m2p open` has a second button, **Download for Impress**, and
  `python -m manim2pptx scene.py MyScene -o out.odp` works too. Impress has no Morph, so its slides use
  Impress's own effects: each object is one shape that follows Manim's path, size, rotation, skew, colour and
  opacity frame by frame. Every preset and your own scenes work. Objects that change form are drawn frame
  by frame; where that would be too much for Impress (a 3D surface being drawn or turned), the frames in between are
  pictures and the animation still starts and ends as shapes. Tested on LibreOffice 24.2.
- PowerPoint slides are the same as before.

## 1.1.1 (2026-12-28)

- **Fix: animations skipped in recent PowerPoint** ([#19](https://github.com/DeLnlyMthrLvr/manim2pptx/issues/19)).
  A slide that moves on by itself used to rely on PowerPoint waiting for its animation. Since November
  2026 (version 2611 on Windows) PowerPoint no longer waits, so the animation was cut and you saw only its end. Such slides now
  stay for as long as their animation takes. Animations already in your presentations: **Re-render all**.
- With `--pacing auto`, a pause after an animation now lasts its full time.

## 1.1.0 (2026-12-26)

- **A rebuild keeps what you added to an animation's slides.** Updating an animation used to delete its slides
  with everything on them. Now your text boxes, pictures, tables, charts, links and shapes move to the new
  slides, at the same step and in the same layer, with their animations. So do notes you wrote, titles you
  changed on the slide, transitions, backgrounds, hidden slides, and slides of your own between the animation's.
- **The panel asks before anything is lost.** If you moved or recoloured a drawn shape or changed its effects, or a slide has
  comments, it lists what can't be kept, slide by slide: replace, keep both versions, or cancel. It asks too
  when the presentation can't be read.
- **Real titles.** A slide's title is now a PowerPoint title placeholder, so outline view, the slide list,
  *Insert > Link* and screen readers know each slide by name. The preview shows it too.
- **Fix: rebuilding a copied animation deleted the original too.** A copy pasted elsewhere in the deck kept the
  original's id. Copies are now animations of their own.
- Slides made before 1.1 keep what you added as well, but changes to their drawn shapes can't be noticed.
  Re-render them once to get real titles.

## 1.0.2 (2026-12-22)

- **Fix: Morph after another animation still turned into a blurry zoom** (1.0.1 fixed only part of it).
  Checked this time in PowerPoint's own video export: PowerPoint morphs a freeform point by point only when
  its box stays the same; when the box changes, it stretches a picture of the old shape into the new box.
  A grid line has a flat box (zero height) until a shear turns it, so the stretch smeared it into a wide,
  blurry band. Each object now keeps one box for the whole scene, the union of everywhere it goes, and only
  its points move. A zoom (FadeIn with a scale) keeps its own box, since it scales about its centre. Decks
  are about 8% larger. Re-render existing animations (**Re-render all**) to pick up the fix.
- **Fix: the footer failed in presentations with a theme font** ("The property 'name' is not available"):
  it read the font of a text box it had only just made. The test stand-in for PowerPoint now refuses such
  reads too, as PowerPoint does.
- **Fix: a stale "The Manim tab could not be refreshed" error.** When the helper couldn't refresh the tab
  (macOS blocks it) and `m2p restart` then did it from the terminal, the panel kept showing the old error.

## 1.0.1 (2026-12-22)

- **Fix: Morph after another animation turned into a blurry zoom.** Each slide kept an object's path on a
  grid chosen for that animation alone, so the shapes a Morph pairs across two animations could sit on
  different grids. PowerPoint then stretches a picture of the old shape into the new one instead of moving
  its points: in *Determinant as area* everything zoomed out and blurred before the parallelogram appeared.
  Each object now keeps one grid for the whole scene. Re-render existing animations (**Re-render all**) to
  pick up the fix.
- **Fix: the Gallery tab forgot the animation you had open.** After opening an animation from the gallery
  (and inserting it), switching to another tab and back showed the gallery's list. It now comes back to that
  animation's form; clicking Gallery again, or ←, goes to the list.

## 1.0.0 (2026-12-22)

The first stable release, after testing in real PowerPoint on the Mac. Highlights since 0.5.0 (details in
the 0.9.x entries below): palettes of your own and a font for titles, footer and slide numbers, the side
panel following light and dark mode, VS Code opening only the active presentation's code, menu-sized ribbon
menus on the Mac, and one command to update.

- **One command to update: `m2p restart`** (`m2p update` is the same command). It gets the latest code if
  there is any, reinstalls only when the dependencies changed, finishes on the new code, updates the VS Code
  extension when it's old and restarts the helper. If the Manim tab changed while PowerPoint is open, it
  waits for you to quit PowerPoint, refreshes the tab from the terminal (macOS lets the terminal clear
  PowerPoint's cache, not always the background helper) and opens PowerPoint again. No more `m2p ribbon`
  after updates. If it can't pull (no network, local changes, your own branch), it says so and uses the code
  on disk.

## 0.9.2 (2026-12-22)

After updating, quit PowerPoint once and reopen it: the ribbon's menus changed.

- **Smaller ribbon menus on the Mac.** PowerPoint for Mac draws each menu item with the item's 80 px
  picture at one point per pixel, so every item was about 80 points tall. Menu items now have a 32 px,
  144 dpi picture in that slot: 16 points, like the Mac's own menus. Windows menus are unchanged.
- **Sections removed.** PowerPoint drops them when the add-in inserts slides, so compiled decks no longer
  carry them either. A way to group an animation's slides will come later.

## 0.9.1 (2026-12-22)

- **Palette at the top of the form**, with its colours shown beside the menu (it was under the fields, as
  "Look"). In Settings, the palette new animations use is marked **In use**, and **Use** picks another.
- **The panel says when the helper is behind your code** (after a `git pull` without `m2p update`), so new
  features aren't silently missing.
- **Sections:** PowerPoint drops them when the add-in inserts slides (Office.js offers no way to make
  sections), so only downloaded decks and the command-line compiler have them. Docs no longer promise more.
- Ribbon menus are back to the icon sizes Office requires; the extra sizes didn't change how menus look.

## 0.9.0 (2026-12-22)

Polish before 1.0. After updating, quit PowerPoint once and reopen it (the ribbon's icons changed).

- **Palettes.** Look offers eight built-in palettes (Dark 3Blue1Brown, Light, Chalkboard, Paper, Nord,
  Solarized light, a colour-blind-safe one, high contrast) and your own, made in Settings from a copy of any
  of them and saved by the helper (`palettes.json`). An animation stores all its colours in its slides, so it
  re-renders the same where that palette doesn't exist. Colours read from slides are checked to be colours.
- **Font** for slide titles and the footer, in Settings. Maths and labels keep LaTeX's font, so they look
  the same on Windows, Mac and Linux.
- **Footer and slide numbers**, set per presentation in Settings: footer text (author, email) and numbers on
  every slide but the first, one number per animation. They follow slides added, moved or deleted by hand.
- **A section per animation.** Inserted animations are grouped in the slide sorter under their name.
- **VS Code gets only this presentation's code.** Each presentation has its own folder in the live folder,
  and VS Code opens that one. Files from before stay where they were, outside these folders.
- **The panel follows PowerPoint's light and dark theme**, also when it changes while the panel is open.
- **No more Animation tab.** A preset's form opens from the gallery or the ribbon, as a page of the gallery.
- **Ribbon menus offer every icon size** Office lists, so PowerPoint needn't scale the pictures in menus.

## 0.5.0 (2026-12-22)

Security review before the repository goes public. After updating, quit PowerPoint once and reopen it: the
add-in now gets its key from the manifest, which the helper refreshes while PowerPoint is closed.

- **Code from a presentation runs only when you allow it.** Re-render, Re-render all, Update and preview in
  Live code, and the Code view after Edit used to run the Python stored in a deck without asking, and
  opening an older slide in Live code ran it just to find each slide's line. The helper now refuses code it
  hasn't been allowed to run (`trusted.json`, by fingerprint of the code and its helper modules); the panel
  asks first, once per animation or for the whole presentation, and never runs it on its own. Code you write
  and presets don't ask. `m2p repair` asks too, and remembers what it repaired.
- **Fix: HTML injection in the side panel.** A preset id or theme colours read from a presentation were
  inserted into the page as HTML. They are escaped now, and the page forbids inline script and inline event
  handlers (Content-Security-Policy), so text from a presentation can't run there.
- **The helper's key is no longer served to anyone who asks.** Any user or program on the computer could
  fetch the add-in's page and read the key from it. The key now travels in the page address from the
  manifest; the helper's folder, key, manifest, certificates and trust list are private to your account, and
  private keys are created private (not locked afterwards). The unused "Helper address / Token" settings are
  gone, and so is the `/manifest.xml` route.
- **Preset LaTeX can't read files.** TeX runs in its paranoid mode for presets (and a preset's code edited in
  Live code): no files outside its working folder, no shell commands. The old pattern filter could be got
  round, and didn't cover every text field that is typeset.
- **Fix: temporary files never deleted.** Every job left its code, helper modules and data files in the temp
  folder (1.3 GB on one test machine). Jobs and repairs now clean up after themselves.
- Expressions like `9^9^9` failed only after minutes of exact integer arithmetic; they now fail at once.
- Presentation XML is read with entities, DTDs and network access off, whatever lxml version is installed.
- Request checks: body size and type, render options within bounds (frame rate, preview sizes, mode).
- In-panel questions replace `confirm()` and `prompt()`, which Office on the web blocks.
- Fix: stopping the helper could leave worker processes running (the dispatch loop replaced the workers
  shutdown had just stopped); workers also exit quietly when the helper goes away.
- The macOS login item and the Linux service are written correctly for any path; the macOS log is trimmed.
- Repository: README opens with an animation of real slides and what sets this approach apart; SECURITY.md,
  THIRD_PARTY_NOTICES.md, CI on every push and pull request, package metadata; internal notes removed.
- Tests run in their own helper folder; new security tests (key, trust, LaTeX, XML, temp files, requests)
  and side-panel tests (foreign code never runs unasked, HTML in tags stays text).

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

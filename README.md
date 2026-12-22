# manim2pptx

3Blue1Brown-style [Manim](https://www.manim.community) animations as **native, editable PowerPoint
slides**. Every frame is vector shapes, animated with PowerPoint's own Morph transitions and timed
effects. There are no embedded videos, so nothing fails to play mid-talk, and the decks stay small.

Each animation remembers the settings it was made with, inside the .pptx itself. Select one of its
slides, change a value, and the slides are rebuilt in place.

![The add-in in a browser (studio mode): a preset's form on the left, a live preview on the right](docs/images/studio.jpg)

## Contents

- [What's in the box](#whats-in-the-box)
- [Install](#install)
- [Using the add-in](#using-the-add-in)
- [Preset library](#preset-library)
- [Writing your own presets](#writing-your-own-presets)
- [Command-line compiler](#command-line-compiler)
- [How it works](#how-it-works)
- [The helper](#the-helper)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)
- [Licence](#licence)

## What's in the box

| Part | Folder | What it does |
| --- | --- | --- |
| Compiler | `manim2pptx/` | Runs a Manim scene and writes native slides: shapes, Morph transitions, timed effects, metadata. Usable on its own. |
| Preset library | `m2p_presets/` | 36 ready-made animations in 8 subjects. Each declares its settings, which become a form. |
| Helper | `m2p_helper/` | A small local server (`m2p`) that renders presets and code for the add-in, and serves the add-in itself. |
| Add-in | `m2p_helper/web/` | The **Manim** tab in PowerPoint and its side panel: gallery, forms with live preview, code editor, deck overview. |

## Install

### 1. Prerequisites

- **Python 3.10 to 3.13.** Newer versions may not yet have prebuilt packages for some of Manim's
  dependencies, which then fail to build.
- **LaTeX** with `dvisvgm`, for equations and axis numbers.
- **Cairo and pkg-config**, because Manim's `pycairo` is compiled against Cairo on macOS and Linux.

| System | Commands |
| --- | --- |
| macOS | `brew install cairo pkg-config` and `brew install --cask mactex-no-gui` (or the smaller `basictex`) |
| Ubuntu | `sudo apt install libcairo2-dev pkg-config libpango1.0-dev texlive-latex-extra texlive-fonts-extra dvisvgm` |
| Arch | `sudo pacman -S cairo pango pkgconf texlive-latexextra texlive-fontsextra` |
| Windows | Install [MiKTeX](https://miktex.org); pip finds prebuilt packages for everything else. |

PowerPoint must be **Microsoft 365** (the add-in needs PowerPointApi 1.5 and the shared runtime), on
Windows, macOS or the web. On Linux, use PowerPoint on the web.

### 2. Install and set up

```bash
git clone https://github.com/DeLnlyMthrLvr/manim2pptx.git
cd manim2pptx
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e .                                       # -e: m2p runs this folder's code, so updates are a pull away
m2p setup
```

`m2p setup` asks before each of its three steps:

1. **Certificate.** Office only loads add-ins over https, so the helper needs a certificate your
   computer trusts. Setup creates a private certificate authority that can only sign for `localhost`
   and adds it to the trusted store: the current user's store on Windows, the System keychain on macOS
   (asks for your password), the system store plus Chrome's store on Linux.
2. **Add-in.** Writes the manifest to `~/.manim2pptx/manifest.xml` and registers it for PowerPoint:
   the Office developer registry key on Windows, PowerPoint's `wef` folder on macOS.
3. **Start at login.** A Startup-folder entry on Windows, a LaunchAgent on macOS, a systemd user
   service on Linux.

### 3. Open the Manim tab

- **Windows:** restart PowerPoint; the **Manim** tab appears.
- **macOS:** restart PowerPoint, open any presentation, choose **Home > Add-ins > Manim** once. The
  tab appears after that.
- **PowerPoint on the web:** **Home > Add-ins > More Settings > Upload My Add-in**, then pick
  `~/.manim2pptx/manifest.xml`.

### Updating

```bash
m2p update      # pulls the latest code, makes sure it is what runs, refreshes the ribbon, restarts the helper
```

Then quit PowerPoint completely (Cmd+Q on a Mac) and reopen it. PowerPoint keeps its own copy of the ribbon,
so when the Manim tab changed, its add-in cache must be cleared (as Microsoft documents it) to show the new
buttons. `m2p update` does it if PowerPoint is closed; otherwise the helper does it as soon as you quit
PowerPoint, and the side panel tells you to. `m2p ribbon` does it by hand. `m2p --version` shows the
version and the git commit that runs. Install with `pip install -e .` as above: a plain `pip install .` copies the code into the
environment, so later pulls never reach it. `m2p` notices such a copy, warns on every command and in the side
panel, and `m2p update` switches it to an editable install.

### Everyday commands

```bash
m2p status      # running? certificate days left? trusted? registered?
m2p open        # studio: the same interface in a browser, downloads .pptx files
m2p serve       # run the helper in the foreground (what the login item runs)
m2p update      # pull, reinstall if needed, refresh the ribbon, restart the helper
m2p restart     # restart the background helper
m2p ribbon      # make PowerPoint show the current Manim tab (quit PowerPoint first)
m2p repair d.pptx --from folder   # bring an older deck up to date (helper files, per-slide code lines)
m2p manifest    # regenerate the manifest, e.g. after --port 9000 or new presets
m2p uninstall   # undo everything setup did
```

## Using the add-in

![The side panel: a preset's form with live preview, and the list of animations in the deck](docs/images/taskpane.jpg)

**The ribbon.** The Manim tab has one menu per subject, each preset with its own small picture; picking one
opens its form directly.
**Gallery** shows every preset with thumbnails and search. **From code** opens the code editor.
**Live code**, the first button, opens the Live code tab.

**Live code** follows the slide in view and shows the code behind it: the lines that run between the
click before that slide and the click after it. Above them, **Values** holds the animation's settings
(`PARAMS`). Edit either, then press **Update slides** (Ctrl+Enter): only that animation's slides are
replaced, and you stay on the same slide. Edits on different slides of one animation are kept together
until you update; moving to another animation with unsaved edits keeps them and warns you. When the file
changes as a whole (saved in VS Code, or edits reaching into another slide's lines), each slide still shows
its own lines, followed to where they moved. The whole file is for VS Code (below). Slides made before 0.3.0
don't record their line: the first time you open one, the panel runs its code once to find each slide's
line and stores it in the deck (`m2p repair` does it for a whole deck). A preset becomes code the first time you update it this way; **Form** is
offered while it is still a preset.

The editor knows Python: syntax colours, the file's own line numbers, Enter after a `:` indents by four
spaces, Tab and Shift+Tab indent and outdent, brackets close and match, Ctrl/Cmd+Z undoes, Ctrl/Cmd+F
searches, and names from Manim and the preset helpers complete as you type.

**Everything an animation needs travels with its slides.** Code often imports shared code from a file next
to it (`from talk import *`) and reads pictures or data from its folder. Those helper files and data files
are stored with the slides, so the animation re-renders on any computer, from Live code, and for colleagues;
in VS Code the helpers sit next to the animation's file, and saving one updates the slides too. Files are
stored up to 12 MB per animation (pictures add their size to the deck). Paths should be relative to the
code's own file (`os.path.dirname(__file__)`), not absolute.

Decks made before 0.3.1 lack these files (and before 0.3.0, each slide's line). Close the deck in PowerPoint
and run once:

```bash
m2p repair deck.pptx --from folder/with/the/helpers     # --no-files: helpers only, pictures stay outside
```

The library folder `~/.manim2pptx/lib` is also on every code animation's import path, for helpers you share
across decks.

**VS Code.** The **VS Code** button opens the animation as a file in VS Code, at the lines behind the slide
in view, with autocomplete for Manim and the presets, and Claude if you use it there. Each save updates the
slides (**Update on save**), and with **Follow slides** on, VS Code jumps to the code of whichever slide you
select in PowerPoint. While linked, the code is edited in VS Code only; it comes back to the panel when you
close the file's tab or window in VS Code, quit VS Code, or press **Stop** (VS Code is never relaunched).
A small VS Code extension, *manim2pptx Live code*, tells the helper which of these files are open in a tab;
setup and update install it, and so does the first **VS Code** click. It writes a list of open file names to
`~/.manim2pptx/live/.open/` every two seconds and does nothing else. Without it (no `code` command, or
VSCodium), the panel only notices when VS Code quits. The files live in `~/.manim2pptx/live/`, a ready workspace: the helper's Python is
its interpreter, and a `CLAUDE.md` explains to Claude what the files are. VS Code's `code` command is found
on PATH or in the usual install folders; if it isn't found, the panel shows the file's path to open by hand.

**Look.** *Match presentation* uses your deck's theme colours, fonts and slide size (read them once
with **Match deck theme**; 4:3 decks work). *Dark (3Blue1Brown)*, *Light* and *Chalkboard* are fixed looks.

**Clicks.** One click per step (default), play automatically, or one click per animation.

**Editing what you inserted.**

| Button | What it does |
| --- | --- |
| Live code | Opens the Live code tab: the code behind the slide in view, editable, with Update in place. |
| Edit selected | Select any slide of an animation; its form opens with the saved values. *Update slides* replaces it in place. |
| Re-render | Rebuilds the selected animation, for example after changing the deck's theme. |
| Animations in deck | Lists every animation: edit, re-render, select its slides, delete it. Flags ones drawn with an old theme. |
| Re-render all | Rebuilds every animation. Ones set to *Match presentation* pick up the current theme. |
| Remove metadata | Strips the stored settings, e.g. before sending the deck outside your team. The slides stay. |

New animations are inserted after the selected slide, and never inside another animation.

**Code.** Any Manim scene works: write or paste it, preview, insert. *Load* puts a preset's own source
in the editor as a starting point; *Save as preset* adds your version to the gallery with its own form.
Errors name the line (`line 5: NameError: ...`) or the LaTeX problem (`unknown command \fracc`).

## Preset library

| Subject | Presets |
| --- | --- |
| Functions | Function plot, Compare functions, Parameter sweep, Function transformations |
| Calculus | Tangent line, Secant to tangent, Riemann sum, Area accumulation, Taylor series, Epsilon-delta limit |
| Linear algebra | Vector addition, Linear map on a grid, Eigenvectors, Determinant as area, Change of basis |
| Probability and statistics | Normal probability, Central limit theorem, Linear regression, Bayes update, Confidence intervals |
| Signals | Sum of sinusoids, Fourier square wave, Sampling and aliasing, Convolution |
| 3D | Surface plot, Parametric surface, 3D curve, Contour lines |
| Machine learning | Gradient descent, k-means, Decision boundary |
| Equations and diagrams | Write equation, Step-by-step derivation, Unit circle, Number line, Process flow |

Every preset also has the shared settings *Slide title* (a native, editable title), *Speed*, *Look*
and *Clicks*.

## Writing your own presets

A preset is a Python class: a schema, which becomes the form, and a `build()` method with ordinary
Manim code. Put the file in `~/.manim2pptx/presets/` and it appears in the gallery. A complete
example is in [`examples/pendulum_preset.py`](examples/pendulum_preset.py):

```python
class Pendulum(Preset):
    ID, NAME, CATEGORY = "pendulum", "Pendulum", "Functions"
    DESCRIPTION = "A pendulum swinging with the given amplitude and period."
    SCHEMA = [
        P("amplitude", "number", 30.0, label="Amplitude (degrees)", min=5, max=80),
        P("swings", "int", 2, label="Swings", min=1, max=6),
        P("color", "color", "accent1", group="Style"),
    ]

    def build(self):
        a = np.radians(self.p["amplitude"])  # values arrive checked and converted
        ...
        self.play(..., run_time=self.rt(2.0))  # rt() applies the Speed setting
        self.next_slide()  # a click point, when Clicks is "one per step"
```

**Fields.** `P(name, kind, default, label=, help=, group=, optional=, ...)`. `group` is one of
Basic, Advanced, Style or Timing; `optional=True` lets `numbers` and `expr` fields stay empty.

| Kind | Extra arguments | Value in `self.p[name]` |
| --- | --- | --- |
| `expr` | `vars=("x", "a")` | the text, checked; `self.fn(name)` gives a safe callable |
| `number`, `int` | `min`, `max`, `step` | float or int |
| `range` |  | `[lo, hi]`, smallest first |
| `numbers` | `length` | list of floats |
| `choice` | `options=["a", "b"]` or `[["value", "Label"], ...]` | the chosen value |
| `bool` |  | `True` or `False` |
| `color` |  | `#RRGGBB` or `accent1` to `accent6`; `self.c(name)` resolves it |
| `text`, `latex` |  | string; `latex` refuses file and shell commands such as `\input` |

**Helpers on `self`:** `theme` (background, text, muted, grid, accents, font), `fg` (the text colour),
`c(name)` for colours, `rt(seconds)` for Speed, `content_box()` for the area below the title,
`axes(...)` for themed axes, `tex(...)` and `text(...)` for labels, `readout(label, tracker)` for a
live number, `fn(name)` for an `expr` field.

## Command-line compiler

The compiler works without the add-in, on any Manim scene:

```bash
python -m manim2pptx scene.py MyScene -o out.pptx
python -m manim2pptx scene.py MyScene -o out.pptx --pacing auto --param amplitude=40
```

| Option | Values | Meaning |
| --- | --- | --- |
| `--mode` | `auto` (default), `morph`, `flipbook` | How animations become slides (see below). |
| `--pacing` | `click` (default), `auto`, `markers` | One click per animation, play through, or click only at `self.next_slide()`. |
| `--fps`, `--flip-fps` | default 30 | Recording and flipbook frame rates. |
| `--param` | `key=json` | Sets `self.PARAMS[key]` in the scene. |
| `--report` | path | Writes a JSON report: slides, shapes, strategy per animation, warnings. |

## How it works

1. **Record.** The scene runs in Manim as usual, but `play()` is replaced: Manim's own animation loop
   advances each animation, and instead of rasterising a video frame the recorder snapshots every
   shape as the camera sees it (Bézier paths, fills, strokes, gradients, 3D projection and shading).
2. **Choose a strategy per animation.**
   - *Native effect* when PowerPoint has an exact equivalent: fades, zooms, straight-line motion, and
     Write (outline pieces drawn in, then filled).
   - *Morph* for smooth shape changes: a few keyframe slides joined by Morph transitions.
   - *Flipbook* when Morph would be visibly wrong: frames as shapes on one slide, shown and hidden
     on PowerPoint's own timeline.
3. **Write.** Every shape becomes a DrawingML freeform (`custGeom`), simplified to about a third of a
   pixel. Slides carry tags, so the add-in can find and rebuild each animation:

   | Tag | Holds |
   | --- | --- |
   | `M2P_SCENE_UID` | Groups the slides of one animation |
   | `M2P_LINE` | The line of code whose `play()` made this slide (for Live code) |
   | `M2P_KIND`, `M2P_PRESET`, `M2P_VALUES` | Preset and the values it was made with |
   | `M2P_SOURCE_GZ_B64`, `M2P_SCENE`, `M2P_PARAMS` | Code scenes: compressed source and parameters |
   | `M2P_DEPS_GZ_B64` | Helper modules the code imports (`{name: source}`, compressed) |
   | `M2P_FILES_GZ_B64` | Data files it read from its folders (`{relative path: base64}`, compressed) |
   | `M2P_THEME`, `M2P_OPTIONS`, `M2P_ENGINE` | Look, compile options, helper version |

The output passes the ECMA-376 schema check (`tools/validate.py`).

## The helper

`m2p serve` starts a server on `https://localhost:8765` that serves the add-in's pages and an API.
Rendering runs in a pool of warm worker processes, so Manim's start-up cost is paid once; jobs
report progress, can be cancelled, and identical requests come from a cache.

**Security.** It listens on 127.0.0.1 only. Every API call needs a per-installation token, which the
add-in's pages receive when the helper serves them. Requests with a foreign `Origin` or `Host` header
are refused (against DNS rebinding), and the pages may only be framed by Office hosts. Preset maths
is parsed by a whitelist evaluator, never `eval`. The Code view runs your Python on your own machine,
like any script.

**API** (all under `/api`, token in `X-M2P-Token`):

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Version, Manim version, workers |
| `GET /presets` | Catalog with schemas |
| `POST /jobs` | Start a render: preset or code, values, theme, options |
| `GET /jobs/{id}`, `DELETE /jobs/{id}` | Progress and result, or cancel |
| `GET /jobs/{id}/pptx` | The finished .pptx |
| `POST /validate` | Check values without rendering |
| `POST /theme` | Read theme and slide size from a .pptx |
| `GET /source/{id}` | A preset as an editable template |
| `POST /scene-source` | One animation as code: a preset with its values baked in |
| `POST /live/open`, `GET /live/file` | Write an animation to the live folder and open it in VS Code; read it back after a save |
| `GET`, `POST /user-presets` | List or save your presets |
| `POST /cancel-group` | Cancel superseded previews |

**Files** in `~/.manim2pptx` (or `$M2P_HOME`): `token`, `certs/`, `manifest.xml`, `presets/`, `live/`, `lib/`,
`setup.json`, `helper.log` (macOS).

## Development

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .              # lint and formatting
python -m pytest                                     # compiler, presets, helper (needs LaTeX)
cd tests/js && npm install && node test_addin.mjs    # side panel against a mocked PowerPoint (needs Chrome)
node tests/js/test_vscode_ext.cjs                    # the VS Code extension, against a stand-in VS Code API
node tests/js/deck_check.mjs deck.pptx Scene1 Scene2 # a real deck: per-slide code, timed updates, a walk
```

`tests/js/test_addin.mjs` runs the real helper and the real side panel in headless Chrome, with
`mock_office.js` standing in for PowerPoint: it inserts, edits, re-renders and deletes animations
and checks the slides that result. Set `CHROME=/path/to/chrome` if Chrome is not at
`/usr/bin/google-chrome`.

| Task | Command |
| --- | --- |
| Gallery thumbnails | `python -m m2p_helper.thumbs` |
| Ribbon icons | `python -m m2p_helper.icons` |
| Schema check of a deck | `python tools/validate.py out.pptx` (schemas in `tests/schemas/`) |
| Test and stress decks | `python tools/build_test_deck.py`, `python tools/build_stress_deck.py` |

**Layout.** `manim2pptx/`: recorder, DrawingML writer, compiler. `m2p_presets/core.py`: the preset
framework (schema, safe expressions, theme, helpers), with one module per subject beside it.
`m2p_helper/`: server, engine, job pool, previews, theme reader, manifest, certificates, CLI, and
`web/`, the add-in (`app.js` interface, `ppt.js` PowerPoint calls, `api.js` helper calls).

**Versions.** Semantic versioning; the number lives only in `m2p_helper/__init__.py`. Bump it in every pull
request that changes what users see, and list the changes in [CHANGELOG.md](CHANGELOG.md).

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `pip install` fails building `pycairo` | Install Cairo and pkg-config (see Prerequisites). |
| No Manim tab on macOS | Open a presentation, then **Home > Add-ins > Manim**. |
| No Manim tab on Windows | Run `m2p status`; if not registered, run `m2p setup` again, then restart PowerPoint. |
| Panel blank or "cannot reach the helper" | `m2p status`. If the helper isn't running, `m2p serve` shows why. |
| Certificate warning | Open `https://localhost:8765/studio` in Safari (macOS) or Edge (Windows). A warning there means the certificate isn't trusted; run `m2p setup` again. |
| "LaTeX could not typeset a label" | Check the LaTeX field; `m2p status` warns if LaTeX or `dvisvgm` is missing. |
| Certificate expiring | `m2p status` shows the days left; `m2p setup` renews it. |
| "The code imports 'talk', which is not installed" | A deck made before 0.3.1: `m2p repair deck.pptx --from <folder with talk.py>` (or put `talk.py` in `~/.manim2pptx/lib`). |
| "The code reads a file that is not on this computer" | A picture or data file the code loads is missing; put it where the message says. |
| New features don't show up after a `git pull` | `m2p update`, then quit and reopen PowerPoint. `m2p status` says if the running helper isn't the code in your clone. |
| New ribbon buttons don't show up | Quit PowerPoint completely and reopen it (the helper refreshes the tab while it is closed). Still old: quit, run `m2p ribbon`, reopen; on a Mac, then **Home > Add-ins > Manim** once if the tab is missing. |
| Live code shows the whole animation for an older deck | Wait a few seconds on that slide: the panel finds each slide's line and stores it. Or `m2p repair deck.pptx`. |
| An update takes long | The button says which step it is recording or building. Scenes that redraw a formula every frame are slow the first time; compiled LaTeX is kept, so later updates are faster. A job stops only after 5 minutes without progress. |

## Limitations

- Tested automatically against a simulated PowerPoint and in a real browser, and by hand in
  PowerPoint for Mac. Windows and PowerPoint on the web have not been tried by hand yet.
- PowerPoint's Morph eases differently from Manim's `smooth`, so long Morphs can look slightly
  different. Flipbooks match Manim exactly but use more shapes.
- The ribbon's preset menus are fixed when the manifest is written. Your own presets appear in the
  gallery at once, and in the menus after `m2p manifest` and a PowerPoint restart.
- Requires Microsoft 365. Perpetual versions (PowerPoint 2019, 2021) lack the APIs the add-in uses.

## Licence

GNU General Public License v3.0; see [LICENSE](LICENSE). Manim is © the Manim Community developers,
MIT licence. This project is not affiliated with 3Blue1Brown.

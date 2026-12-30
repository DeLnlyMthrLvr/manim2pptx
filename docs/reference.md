# Reference

Details behind the [README](../README.md): presets in code, the command-line compiler, how slides are
made, and the local helper. For working on manim2pptx itself, see [development.md](development.md).

- [Writing your own presets](#writing-your-own-presets)
- [Command-line compiler](#command-line-compiler)
- [How it works](#how-it-works)
- [What a rebuild keeps](#what-a-rebuild-keeps)
- [Code that travels with its slides](#code-that-travels-with-its-slides)
- [VS Code link](#vs-code-link)
- [The helper](#the-helper)
- [Inside LibreOffice](#inside-libreoffice)
- [What setup does](#what-setup-does)
- [Updating, in detail](#updating-in-detail)
- [Limitations](#limitations)

## Writing your own presets

A preset is a Python class: a schema, which becomes the form, and a `build()` method with ordinary
Manim code. Put the file in `~/.manim2pptx/presets/` and it appears in the gallery. A complete
example is in [`examples/pendulum_preset.py`](../examples/pendulum_preset.py):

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

Every preset also gets the shared settings *Slide title* (a real PowerPoint title), *Speed*, *Look*
and *Clicks*. Your presets appear in the gallery at once, and in the ribbon's menus after `m2p manifest`
and a PowerPoint restart; they use their subject's icon there.

## Command-line compiler

The compiler works without the add-in, on any Manim scene:

```bash
python -m manim2pptx scene.py MyScene -o out.pptx
python -m manim2pptx scene.py MyScene -o out.pptx --pacing auto --param amplitude=40
python -m manim2pptx scene.py MyScene -o out.odp      # for LibreOffice Impress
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
   | `M2P_PLAY`, `M2P_LINE` | Which `play()` made this slide, and its line of code (for Live code) |
   | `M2P_KIND`, `M2P_PRESET`, `M2P_VALUES` | Preset and the values it was made with |
   | `M2P_SOURCE_GZ_B64`, `M2P_SCENE`, `M2P_PARAMS` | Code scenes: compressed source and parameters |
   | `M2P_DEPS_GZ_B64` | Helper modules the code imports (`{name: source}`, compressed) |
   | `M2P_FILES_GZ_B64` | Data files it read from its folders (`{relative path: base64}`, compressed) |
   | `M2P_THEME`, `M2P_OPTIONS`, `M2P_ENGINE` | Look, compile options, helper version |
   | `M2P_IDS`, `M2P_DRAWN`, `M2P_EFFECTS` | The ids of the drawn shapes, and marks of how they looked and moved |
   | `M2P_NOTES`, `M2P_TRANSITION`, `M2P_BG` | Marks of the notes, transition and background written, to tell yours from them |

The output passes the ECMA-376 schema check (`tools/validate.py`).

### For LibreOffice Impress

Impress can't play Morph, but its effects can follow any list of values, so slides for it are written
separately (`impress.py`, `motion.py`, `odp.py`), one per `play()`:

- *Moving shapes.* A motion that keeps parallel lines parallel (a shift, a zoom, a turn, a shear, a line
  being drawn) is one shape whose position, size, rotation, skew, colours and opacity follow Manim's frames
  to within a pixel, whatever the path and easing.
- *Copies.* An object that changes form (a curve becoming another) is shown as copies of the frames.
- *Pictures.* With more than 120 shapes moving at once, or more than 900 copies even at 10 frames a second, the
  frames in between are pictures. The step still starts and ends as shapes.

`--mode` has no effect there. The slides carry the same tags, as attributes of the page.

## What a rebuild keeps

An update draws the animation's slides again and puts them in place of the old ones. Before that, the panel
sends the open presentation to the helper on your computer, which copies what you added to the new slides
(`m2p_helper/keep.py`). If the presentation can't be read, or something can't be kept, the panel says so and
asks before it deletes anything: replace, keep both versions, or cancel.

| Kept | Asked about first |
| --- | --- |
| Shapes, text, pictures, tables, charts, groups, media and links you added, with their animations and layer | Drawn shapes you moved, resized, recoloured or deleted, or whose effects you changed |
| Titles you reworded, reformatted or moved (a title changed in the form wins) | Comments |
| Notes you wrote, or cleared | Links to slides outside the animation |
| A background or transition you set, hidden slides, other add-ins' data | |
| Slides of your own between the animation's | |

Changes to drawn shapes can't be noticed on slides made before 1.1, or once the slide size has changed.

Each thing goes to the slide of the same step: the same line of code, then the same point within its animation.
If the animation now has fewer slides, it goes to the nearest one; if it has more, something you put on every
slide (a logo, say) is on the new ones too. A copy of an animation is an animation of its own: rebuilding one
leaves the other alone.

In Impress the extension does this itself, on the open presentation (`Yours` in `impress/manim.py`), and an update
is one step to undo. A shape of yours goes in front of or behind the whole drawing there, not in between, and
slides of your own between an animation's steps end up before it (the panel asks first).

## Code that travels with its slides

Code often imports shared code from a file next to it (`from talk import *`) and reads pictures or data
from its folder. Those helper modules and data files are stored with the slides (up to 12 MB per
animation), so the animation re-renders on any computer and for colleagues. Paths should be relative to
the code's own file (`os.path.dirname(__file__)`), not absolute. The folder `~/.manim2pptx/lib` is also on
every code animation's import path, for helpers you share across decks.

Older decks can be brought up to date with the deck closed in PowerPoint:

```bash
m2p repair deck.pptx --from folder/with/the/helpers     # --no-files: helpers only, pictures stay outside
```

It stores helpers and data files (decks before 0.3.1) and each slide's line of code (before 0.3.0). It runs
the deck's code, so it asks first, and remembers the code as allowed. The side panel also finds a slide's
missing line the first time you open it, for code it is allowed to run.

## VS Code link

The **VS Code** button writes the animation to this presentation's own folder in `~/.manim2pptx/live/`
(named after the presentation, and found again by an id kept in it, so renaming the file keeps its folder).
VS Code opens that folder only, so the code of other presentations is out of reach. Each folder is a ready
workspace (the helper's Python is its interpreter, and a `CLAUDE.md` explains the files to Claude), opened
at the lines behind the slide in view. Each save updates the slides (**Update on save**); with **Follow slides** on,
VS Code jumps to the code of whichever slide you select in PowerPoint.

While linked, the code is edited in VS Code only. It comes back to the panel when you close the file's
tab or window, quit VS Code, or press **Stop**. A small extension, *manim2pptx Live code*, tells the
helper which of these files are open in a tab: it writes a list of the open files (folder and name) to
`~/.manim2pptx/live/.open/` every two seconds and does nothing else. Setup and update install it, and so
does the first **VS Code** click. Without it (no `code` command, or VSCodium), the panel only notices when
VS Code quits. If the `code` command isn't found, the panel shows the file's path to open by hand.

## The helper

`m2p serve` starts a server on `https://localhost:8765` that serves the add-in's pages and an API.
Rendering runs in a pool of warm worker processes, so Manim's start-up cost is paid once; jobs report
progress per step, can be cancelled, and identical requests come from a cache. Compiled LaTeX is kept
between jobs (`~/.manim2pptx/cache/tex`, up to 200 MB). A job stops after 5 minutes without progress
or an hour in all.

**Security** (summary; [SECURITY.md](../SECURITY.md) has the whole model). It listens on 127.0.0.1 only and
refuses a foreign `Origin` or `Host` header (against DNS rebinding). Every API call needs a per-installation
key, which reaches the add-in in its page address from the manifest, a private file; the pages the helper
serves never contain it, since anyone on the computer can connect. The pages may only be framed by Office
hosts and may not run inline script. Code from a presentation runs only once you allow it (the helper
refuses it otherwise and remembers what you allowed, in `trusted.json`); presets' LaTeX can't read files
outside its working folder; preset maths is parsed by a whitelist evaluator, never `eval`; presentation XML
is read with entities off. The Code view runs your own Python on your machine, like any script.

**API** (all under `/api`, token in `X-M2P-Token`):

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Version, Manim version, workers, ribbon state |
| `GET /presets` | Catalog with schemas |
| `POST /jobs` | Start a render: preset or code, values, theme, options |
| `GET /jobs/{id}`, `DELETE /jobs/{id}` | Progress and result, or cancel |
| `GET /jobs/{id}/pptx`, `/odp` | The finished slides, for PowerPoint or for Impress |
| `POST /jobs/{id}/keep?slides=&uid=` | The same with what you added to the old slides; the body is the presentation (.pptx) |
| `POST /validate` | Check values without rendering |
| `POST /trust` | Has this code been allowed to run here? (`POST /jobs` with `"trust": true` allows it) |
| `POST /theme` | Read theme and slide size from a .pptx |
| `GET /source/{id}` | A preset as an editable template |
| `POST /scene-source` | One animation as code: a preset with its values baked in |
| `POST /live/open`, `GET /live/file` | Write an animation to the live folder and open it in VS Code; read it back after a save |
| `GET`, `POST /user-presets` | List or save your presets |
| `GET`, `POST /palettes` | The built-in palettes and fonts; list or save your own palettes |
| `POST /cancel-group` | Cancel superseded previews |
| `POST /ticket`, `POST /key` | A one-time ticket for opening the panel in a browser, and the key in exchange for it |
| `POST /impress/call`, `GET /impress/events` | For the panel: ask Impress for something; wait for a choice from its menu |
| `POST /impress/next`, `/impress/done`, `/impress/command` | For the extension: wait for a request, answer it, pass on a choice from the menu |

**Files** in `~/.manim2pptx` (or `$M2P_HOME`, private to you): `token`, `certs/`, `manifest.xml`,
`trusted.json`, `palettes.json`, `presets/`, `live/`, `lib/`, `cache/`, `setup.json`, `helper.log` (macOS).

**Kept in each presentation** (Office document settings): its theme and slide size (`m2p.theme`,
`m2p.slide`), footer (`m2p.footer`) and the id of its live folder (`m2p.deckId`). An animation's slides
also carry the full palette it was made with, so it re-renders the same on a computer without that palette.

## Inside LibreOffice

LibreOffice has no Office.js, so its extension (`m2p_helper/impress/manim.py`, Python running inside LibreOffice)
takes that place. The panel is the same page, in a browser window: without browser controls if Chrome, Edge,
Chromium or Brave is installed, else in a tab. What it asks for ("insert these slides", "which slide is in view?")
goes to the helper, which passes it to the extension, which is waiting for requests.

- Slides go in through the clipboard, the only way that brings their effects along. What you had copied is put back.
- Slides are made at the open presentation's size, and the panel follows when you switch to another presentation.
- Slides carry their tags as attributes of the page. Impress drops those from a duplicated slide, so there is a
  copy on the slide's first shape.
- During a slide show the panel leaves Impress alone.

## What setup does

`m2p setup` asks before each step:

1. **Certificate.** Office only loads add-ins over https, so the helper needs a certificate your
   computer trusts. Setup creates a private certificate authority that can only sign for `localhost`
   and adds it to the trusted store: the current user's store on Windows, the System keychain on macOS
   (asks for your password), the system store plus Chrome's store on Linux.
2. **Add-in.** Writes the manifest to `~/.manim2pptx/manifest.xml` and registers it for PowerPoint:
   the Office developer registry key on Windows, PowerPoint's `wef` folder on macOS.
3. **Start at login.** A Startup-folder entry on Windows, a LaunchAgent on macOS, a systemd user
   service on Linux.
4. **Impress menu**, if LibreOffice is installed: builds `manim2pptx.oxt` for this computer and installs it with
   LibreOffice's own tool, `unopkg`. LibreOffice must be closed for that.
5. **VS Code extension** (optional), see [VS Code link](#vs-code-link).

`m2p uninstall` undoes all of it.

## Updating, in detail

`m2p restart` (also called `m2p update`) is the one command after an update. It fast-forwards the clone if
there is new code (and carries on with the code on disk if it can't: no network, local changes, a branch of
your own), reinstalls only when the dependencies in `pyproject.toml` changed, then finishes in a fresh
process on the new code: it writes the manifest, updates the VS Code extension if its version is old,
restarts the helper and refreshes the ribbon if it changed. `--no-pull` skips fetching. Install with
`pip install -e .`: a plain `pip install .` copies the code into the environment, so later pulls never
reach it; `m2p` notices such a copy, warns, and `m2p restart` switches it to an editable install.
`m2p --version` shows the version and git commit.

PowerPoint keeps its own copy of the ribbon. When the Manim tab changed, its add-in cache must be cleared,
as [Microsoft documents](https://learn.microsoft.com/office/dev/add-ins/testing/clear-cache), and only
while PowerPoint is closed. If PowerPoint is open, `m2p restart` waits for you to quit it, clears the cache
from the terminal (which has the access macOS asks for) and opens PowerPoint again. Without a terminal
the helper does it as soon as you quit PowerPoint, and the side panel tells you to. Other add-ins you
sideloaded are kept. `m2p ribbon` does it by hand, even when nothing changed.

## Limitations

- Tested automatically against a simulated PowerPoint and in a real browser, and by hand in
  PowerPoint for Mac. Windows and PowerPoint on the web have not been tried by hand yet.
- PowerPoint's Morph eases differently from Manim's `smooth`, so long Morphs can look slightly
  different. Flipbooks match Manim exactly but use more shapes.
- LibreOffice Impress: tested on version 24.2 (Linux); not yet on Windows, on a Mac, or as a Flatpak or Snap. The
  panel can't bring itself to the front when you choose from the menu while it is open. Impress needs a moment
  to load the slide after a heavy step (up to a few seconds for the 3D surfaces), and complicated steps run at 10
  to 20 frames a second. A slide's shapes all show at once while you edit it.
- In PowerPoint, Microsoft 365 is required. Perpetual versions (PowerPoint 2019, 2021) lack the APIs the add-in uses.

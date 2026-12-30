# manim2pptx

![Four presets as their PowerPoint slides play: a linear map shearing a grid, a Riemann sum refining under a curve, a Fourier series closing in on a square wave, and gradient descent walking down a loss surface](docs/images/slides.gif)

3Blue1Brown-style [Manim](https://www.manim.community) animations, built inside PowerPoint as **native
slides**. Pick a preset or write a scene, and the add-in turns every frame into real PowerPoint shapes,
animated with PowerPoint's own Morph transitions and timed effects.

**Not a video.** Animations usually reach a talk as rendered clips, which stutter, fail to play on the
lecture-hall computer, can't be touched afterwards and make decks heavy. Here the slides hold vector shapes
and transitions: they play like any other slides, stay sharp on any projector, keep decks small, and every
shape is still a shape you can select, annotate or restyle.

**Not a separate presentation.** The animations live in the same .pptx as the rest of your slides, with your
theme's colours and fonts, so you present, share and edit one ordinary PowerPoint file. Colleagues need
nothing installed to open or present it.

**Still editable later.** Each animation carries its settings and its code inside the .pptx. Select one of
its slides months later, change a value in a form, or edit the few lines of code behind that slide (in the
side panel or in VS Code), and only those slides are rebuilt, in place. The text boxes, pictures and notes you
added to them stay.

**Usable without writing code.** 36 ready-made animations with forms and a live preview cover functions,
calculus, linear algebra, statistics, signals, 3D and machine learning. Your own Manim scenes work too.

## Install

You need **Microsoft 365** PowerPoint (Windows, macOS, or the web on Linux) or **LibreOffice** 7.4 or later,
**Python 3.10 to 3.13**, and LaTeX and Cairo:

| System | Prerequisites |
| --- | --- |
| macOS | `brew install cairo pkg-config` and `brew install --cask mactex-no-gui` |
| Ubuntu | `sudo apt install libcairo2-dev pkg-config libpango1.0-dev texlive-latex-extra texlive-fonts-extra dvisvgm` |
| Arch | `sudo pacman -S cairo pango pkgconf texlive-latexextra texlive-fontsextra` |
| Windows | [MiKTeX](https://miktex.org) |

```bash
git clone https://github.com/DeLnlyMthrLvr/manim2pptx.git
cd manim2pptx
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e .
m2p setup
```

Setup trusts a local certificate, registers the add-in, starts a small helper at login, and installs a
VS Code extension. Then restart PowerPoint:

- **Windows:** the **Manim** tab appears.
- **macOS:** open a presentation and choose **Home > Add-ins > Manim** once.
- **LibreOffice:** Impress has a **Manim** menu. Close LibreOffice during setup.
- **Web:** **Home > Add-ins > More Settings > Upload My Add-in**, and pick `~/.manim2pptx/manifest.xml`.

**To update:** `m2p restart`. It gets the latest code and restarts what needs it. If the Manim tab changed
while PowerPoint is open, it asks you to quit PowerPoint and opens it again once the tab is refreshed.

## Using it

![PowerPoint's Manim tab with the Linear algebra menu open: Change of basis, Determinant as area, Eigenvectors, Linear map on a grid, Vector addition](docs/images/ribbon.jpg)

**Insert an animation.** The Manim tab has a menu per subject; pick a preset, adjust its form while the
preview updates, and insert. **Gallery** shows them all. **From code** takes any Manim scene.

![The side panel after inserting Determinant as area: its form with a live preview of the parallelogram and the Insert slides button, next to the new slides in the slide list](docs/images/form.jpg)

**Live code** (first button on the tab) shows the code behind the slide in view. Edit it, press
**Update slides** (Ctrl+Enter), and only that animation's slides are rebuilt. **VS Code** opens the
animation there instead, with autocomplete and Claude; each save updates the slides, and the code comes
back to the panel when you close the file. VS Code gets only this presentation's code.

![Live code for a slide of the Determinant animation: the preset's values and the lines of code behind that slide, with Update slides, Preview and VS Code buttons](docs/images/live-code.jpg)

**Code from other people's presentations.** A code animation keeps its Python in the slides, so before
running code that came with a presentation (to update or re-render it), the panel asks you. Presets never
need asking. More in [SECURITY.md](SECURITY.md).

**Add your own.** The slides are ordinary slides: put text boxes, pictures, charts or notes on them, animate
them, reword a title. When the animation is rebuilt, all of that is carried over to the new slides. The drawn
shapes themselves are drawn again, so if you moved or recoloured one, the panel asks before replacing it.

**Change what you inserted.** **Edit selected** reopens a preset's form; **Re-render** rebuilds an
animation (after a theme change, say); **Animations in deck** lists them all; **Remove metadata** strips
the stored settings before sharing a deck outside your team.

**Palette and clicks.** At the top of each form, *Match this presentation* takes your deck's colours,
fonts and slide size; or pick a palette (Dark 3Blue1Brown, Light, Chalkboard, Nord, a colour-blind-safe one
and more). **Settings** lists them all: **Use** sets the one new animations start with, and you can make your
own there, along with the font for titles. Animations advance one click per step by default.

**Footer and slide numbers.** In **Settings**, set a footer (your name and email, say) and slide numbers
for the presentation. They go on every slide but the first and stay up to date as slides come and go; all
the slides of one animation share one number.

![Settings: the presentation's theme, a footer with slide numbers (visible at the bottom of the slide), and the palettes, with the one in use marked](docs/images/settings.jpg)

**Without PowerPoint open.** `m2p open` shows the same interface in a browser and downloads .pptx files.

**In LibreOffice Impress.** `m2p setup` adds a **Manim** menu to Impress too. It opens the same panel in a window
of its own, and the slides it makes use Impress's own effects: shapes again, no video. A presentation belongs to one app:
animations made for Impress don't move in PowerPoint, and the other way round. Not there yet in Impress: the
footer, and carrying your own text boxes over when an animation is rebuilt (the panel asks first).

![The add-in in a browser (studio mode): a preset's form on the left, a live preview on the right](docs/images/studio.jpg)

## Presets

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

You can add your own: a short Python class in `~/.manim2pptx/presets/` (see
[`examples/pendulum_preset.py`](examples/pendulum_preset.py)).

## Commands

```bash
m2p status      # is everything running and trusted?
m2p restart     # get the latest code if there is any, restart the helper, refresh the ribbon (= m2p update)
m2p repair deck.pptx --from folder   # bring a deck made with an older version up to date
m2p open        # the same interface in a browser; downloads .pptx and .odp files
m2p uninstall   # undo everything setup did
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `pip install` fails building `pycairo` | Install Cairo and pkg-config (see Install). |
| No Manim tab | macOS: **Home > Add-ins > Manim**. Windows: `m2p status`, and `m2p setup` again if not registered. |
| New buttons don't show after an update | Run `m2p restart` and quit PowerPoint when it asks. Still old: quit PowerPoint, `m2p ribbon`, reopen. |
| No Manim menu in Impress | Close LibreOffice and run `m2p restart`; `m2p status` says whether it is installed. On Ubuntu and Debian it needs `python3-uno`. |
| "Cannot reach the helper" | `m2p status`; if it isn't running, `m2p serve` shows why. |
| An animation is skipped and only its end shows | Slides made before 1.1.1, in a PowerPoint updated since November 2026: **Deck > Re-render all**. |
| Certificate warning | Run `m2p setup` again. |
| "The code imports 'talk', which is not installed" | An older deck: `m2p repair deck.pptx --from <folder with talk.py>`. |
| Changes don't seem to apply after `git pull` | Run `m2p restart`; `m2p status` says which code runs. |

## More

- [Reference](docs/reference.md): writing presets, the command-line compiler, how it works, the helper
  and its security, what setup and update do, limitations.
- [Development](docs/development.md): tests, tools, code layout, versioning.
- [Security](SECURITY.md): how the helper and the add-in keep your computer safe, and how to report a problem.
- [Changelog](CHANGELOG.md).

GNU General Public License v3.0; see [LICENSE](LICENSE). Manim is © the Manim Community developers, MIT
licence. This project is not affiliated with 3Blue1Brown.

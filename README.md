# manim2pptx

3Blue1Brown-style [Manim](https://www.manim.community) animations as **native, editable PowerPoint
slides**: vector shapes animated with PowerPoint's own Morph transitions and effects. No embedded videos,
so nothing fails to play mid-talk, and decks stay small. Each animation keeps its settings and code inside
the .pptx, so you can change it later and rebuild its slides in place.

![The add-in in a browser (studio mode): a preset's form on the left, a live preview on the right](docs/images/studio.jpg)

## Install

You need **Microsoft 365** PowerPoint (Windows, macOS, or the web on Linux), **Python 3.10 to 3.13**, and
LaTeX and Cairo:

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
- **Web:** **Home > Add-ins > More Settings > Upload My Add-in**, and pick `~/.manim2pptx/manifest.xml`.

**To update:** `m2p update`, then quit PowerPoint completely (Cmd+Q on a Mac) and reopen it.

## Using it

![The side panel: a preset's form with live preview, and the list of animations in the deck](docs/images/taskpane.jpg)

**Insert an animation.** The Manim tab has a menu per subject; pick a preset, adjust its form while the
preview updates, and insert. **Gallery** shows them all. **From code** takes any Manim scene.

**Live code** (first button on the tab) shows the code behind the slide in view. Edit it, press
**Update slides** (Ctrl+Enter), and only that animation's slides are rebuilt. **VS Code** opens the
animation there instead, with autocomplete and Claude; each save updates the slides, and the code comes
back to the panel when you close the file.

**Change what you inserted.** **Edit selected** reopens a preset's form; **Re-render** rebuilds an
animation (after a theme change, say); **Animations in deck** lists them all; **Remove metadata** strips
the stored settings before sharing a deck outside your team.

**Look and clicks.** *Match presentation* takes your deck's colours, fonts and slide size; *Dark
(3Blue1Brown)*, *Light* and *Chalkboard* are fixed looks. Animations advance one click per step by default.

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
m2p update      # update to the latest code and restart the helper
m2p restart     # restart the helper
m2p ribbon      # make PowerPoint show the current Manim tab (with PowerPoint closed)
m2p repair deck.pptx --from folder   # bring a deck made with an older version up to date
m2p open        # the same interface in a browser; downloads .pptx files
m2p uninstall   # undo everything setup did
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `pip install` fails building `pycairo` | Install Cairo and pkg-config (see Install). |
| No Manim tab | macOS: **Home > Add-ins > Manim**. Windows: `m2p status`, and `m2p setup` again if not registered. |
| New buttons don't show after an update | Quit PowerPoint completely and reopen it. Still old: quit, `m2p ribbon`, reopen. |
| "Cannot reach the helper" | `m2p status`; if it isn't running, `m2p serve` shows why. |
| Certificate warning | Run `m2p setup` again. |
| "The code imports 'talk', which is not installed" | An older deck: `m2p repair deck.pptx --from <folder with talk.py>`. |
| Changes don't seem to apply after `git pull` | Use `m2p update`, not just `git pull`; `m2p status` says which code runs. |

## More

- [Reference](docs/reference.md): writing presets, the command-line compiler, how it works, the helper
  and its security, what setup and update do, limitations.
- [Development](docs/development.md): tests, tools, code layout, versioning.
- [Changelog](CHANGELOG.md).

GNU General Public License v3.0; see [LICENSE](LICENSE). Manim is © the Manim Community developers, MIT
licence. This project is not affiliated with 3Blue1Brown.

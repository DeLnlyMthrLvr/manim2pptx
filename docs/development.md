# Development

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .              # lint and formatting
python -m pytest                                     # compiler, presets, helper, security (needs LaTeX)
cd tests/js && npm install && node test_addin.mjs    # side panel against a mocked PowerPoint (needs Chrome)
node tests/js/test_impress.mjs                       # the panel with a real LibreOffice Impress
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
| Ribbon and preset icons | `python -m m2p_helper.icons` |
| Schema check of a deck | `python tools/validate.py out.pptx` (schemas in `tests/schemas/`) |
| Test and stress decks | `python tools/build_test_deck.py`, `python tools/build_stress_deck.py` |
| README animation | `python tools/readme_animation.py` (writes `docs/images/slides.gif`) |

CI (`.github/workflows/ci.yml`) runs the linter, the Python tests and both JavaScript suites on every push
and pull request.

## Layout

| Folder | What it holds |
| --- | --- |
| `manim2pptx/` | The compiler: recorder, PowerPoint writer, Impress writer (`impress.py`, `motion.py`, `odp.py`). Usable on its own. |
| `m2p_presets/` | The preset framework (`core.py`: schema, safe expressions, theme, helpers) and one module per subject. |
| `m2p_helper/` | The helper: server, engine, job pool, previews, theme reader, manifest, ribbon, icons, certificates, CLI. |
| `m2p_helper/web/` | The add-in: `app.js` interface, `ppt.js` PowerPoint calls, `impress.js` the same for Impress, `api.js` helper calls. |
| `m2p_helper/impress/` | The LibreOffice extension (runs inside LibreOffice), packaged by `oxt.py`; `bridge.py` connects it to the panel. |
| `m2p_helper/vscode/` | The VS Code extension, packaged by `vscode_ext.py`. |

## Versions

Semantic versioning; the number lives only in `m2p_helper/__init__.py`. Bump it in every pull request that
changes what users see, and list the changes in [CHANGELOG.md](../CHANGELOG.md).

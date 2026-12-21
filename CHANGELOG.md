# Changelog

Versions follow semantic versioning: 0.x while the add-in is being tested in real PowerPoint.
The version lives in `pyproject.toml` and `m2p_helper/__init__.py`; keep them equal.

## Unreleased

- Slide tab: follows the slide in view and shows its animation as Manim code (presets with their values
  baked in as `PARAMS`); Update slides (Ctrl+Enter) re-renders only that animation, in place, keeping
  you on the same step. Unsaved edits survive moving to another slide. Ribbon button: Slide code.
- Helper: `POST /api/scene-source`; code scenes made from presets keep their values, title and name.
- Fix: previews in one panel could cancel previews in another open panel, and a Preview click could
  cancel a waiting Update or Insert in the Code view.
- Fix: a preset opened right after the panel loaded (e.g. from the ribbon) could fail with
  "Unknown animation", because "ready" showed before the preset list had arrived.
- Tests: the Office schemas are now in `tests/schemas/`, so schema checks run from a fresh clone;
  11 new side-panel checks for the Slide tab (44 in all), and generator tests for all 36 presets.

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

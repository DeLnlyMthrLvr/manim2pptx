# Security

## Reporting a problem

Please report security problems privately, through GitHub's **Report a vulnerability** button on this
repository's Security tab, not in a public issue. You'll get an answer within a week.

## How manim2pptx protects you

manim2pptx runs a small helper on your computer that renders animations, and that means running Python.
The design keeps that in your hands:

- **Only the add-in can use the helper.** It listens on 127.0.0.1 only and checks the Host and Origin of
  every request. Every API call needs a per-installation key, which reaches the add-in in its page address
  from the manifest, a file only you can read; the helper never puts it in a page, since any program or
  user on the computer can connect to it. The helper's folder, key, certificates and manifest are private
  to your account (macOS, Linux). The LibreOffice extension holds the key the same way, inside LibreOffice's
  own private folder. When the panel opens in a browser, its address carries a ticket that works once, not the key.
- **Code from a presentation runs only when you say so.** A code animation stores its Python in the slides,
  so a deck someone sends you carries code. The helper refuses to run code it hasn't been allowed to run;
  the add-in asks you first ("Run code from this presentation?"), and remembers what you allowed by its
  fingerprint. Code you write yourself in the Code view, and presets (this program's own code), don't ask.
  `m2p repair` asks too.
- **A presentation's data is only data.** Preset values are checked (maths expressions by a whitelist
  parser, never `eval`); their LaTeX runs with TeX's file access limited to its own working folder and no
  shell commands; presentation XML is read with external entities and DTDs off; text from slide tags is
  never inserted into the page as HTML, and the page forbids inline script.
- **The certificate is for this computer only.** Setup creates a certificate authority constrained to
  `localhost` and loopback addresses, with its key kept in your helper folder.

## What it can't protect against

- Code you agree to run can do anything you can. Read a presentation's code in Live code before allowing
  it if you don't know where the presentation came from.
- Programs already running under your own account can read your files, including the helper's key.

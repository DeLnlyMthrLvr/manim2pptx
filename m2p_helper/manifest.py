"""The add-in's XML manifest, generated from the preset catalog so the ribbon always matches the helper.

Ribbon: a "Manim" tab with five groups.
  Animations  Gallery + one menu per subject (first five subjects)
  More        the remaining subjects + "From code"
  Edit        Edit selected, Re-render selected, Animations in deck
  Deck        Re-render all, Match deck theme
  Help        Settings

Every button runs a function in the add-in's shared runtime (the task pane page), so one click opens the
pane straight on the right form. Requirements: PowerPointApi 1.5 and SharedRuntime 1.1 (PowerPoint on
Windows / Mac with Microsoft 365, and PowerPoint on the web).
"""

from __future__ import annotations

from xml.sax.saxutils import quoteattr

from . import __version__
from .icons import CATEGORY_ICON
from .preset_icons import ICONS as PRESET_ICONS

ADDIN_ID = "6f1d2a5e-3b7c-4c5e-9a3e-2f8b1c0d4e77"
SIZES = (16, 32, 80)
FIRST_GROUP = 5  # subjects shown in the first group; a group holds at most 6 controls


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _version4(v: str) -> str:
    parts = [p for p in v.split(".") if p.isdigit()][:4]
    return ".".join(parts + ["0"] * (4 - len(parts)))


def build_manifest(base_url: str, catalog: dict, key: str = "") -> str:
    base = base_url.rstrip("/")
    short: dict[str, str] = {}
    long: dict[str, str] = {}
    images: dict[str, str] = {}

    def s(key, text):
        short[key] = _clip(text, 125)
        return key

    def lng(key, text):
        long[key] = _clip(text, 250)
        return key

    def icon(name, sizes=SIZES):
        rid = lambda n: f"I.{name[: 32 - 5 - len(str(n))]}.{n}"  # noqa: E731  (ids are at most 32 characters)
        for n in sizes:
            images[rid(n)] = f"{base}/icons/{name}-{n}.png"
        return "<Icon>" + "".join(f'<bt:Image size="{n}" resid="{rid(n)}"/>' for n in sizes) + "</Icon>"

    def item_icon(name):  # a menu item: the Mac draws the 80 px slot, so it gets a 16 pt picture (icons.render_menu)
        rid = lambda n: f"I.{name[: 32 - 5 - len(str(n))]}.{n}"  # noqa: E731
        ids = {16: rid(16), 32: rid(32), 80: f"M.{name[:28]}"}
        for n, i in ids.items():
            images[i] = f"{base}/icons/{name}-{'menu' if n == 80 else n}.png"
        return "<Icon>" + "".join(f'<bt:Image size="{n}" resid="{i}"/>' for n, i in ids.items()) + "</Icon>"

    def preset_icon(pid, cat):  # its own picture; your own presets show their subject's
        own = f"p_{pid}"
        return item_icon(own) if own in PRESET_ICONS else item_icon(CATEGORY_ICON.get(cat, "gallery"))

    def fn_action(fn):
        return f'<Action xsi:type="ExecuteFunction"><FunctionName>{fn}</FunctionName></Action>'

    def button(cid, label, tip, ico, fn):
        return (
            f'<Control xsi:type="Button" id="M2P.{cid}"><Label resid="{s("L." + cid, label)}"/>'
            f'<Supertip><Title resid="L.{cid}"/><Description resid="{lng("D." + cid, tip)}"/></Supertip>'
            f"{icon(ico)}{fn_action(fn)}</Control>"
        )

    presets = list(catalog.get("presets", []))  # your own presets included, under their subject
    cats = [c for c in catalog.get("categories", []) if any(p["category"] == c for p in presets)]
    all_cats = list(catalog.get("categories", []))

    def menu(cat):
        i = all_cats.index(cat)
        ico = CATEGORY_ICON.get(cat, "gallery")
        items = []
        for p in sorted((p for p in presets if p["category"] == cat), key=lambda p: p["name"]):
            pid = p["id"]
            items.append(
                f'<Item id="M2P.P.{pid}"><Label resid="{s(("P." + pid)[:32], p["name"])}"/>'
                f'<Supertip><Title resid="{("P." + pid)[:32]}"/>'
                f'<Description resid="{lng(("PD." + pid)[:32], p.get("description", p["name"]))}"/></Supertip>'
                f"{preset_icon(pid, cat)}{fn_action('p_' + pid)}</Item>"
            )
        items.append(
            f'<Item id="M2P.C.{i}.all"><Label resid="{s(f"CA.{i}", "Browse all in the gallery…")}"/>'
            f'<Supertip><Title resid="CA.{i}"/><Description resid="{lng(f"CAD.{i}", "Open the gallery filtered to " + cat + ".")}"/></Supertip>'
            f"{item_icon('gallery')}{fn_action(f'cat{i}')}</Item>"
        )
        return (
            f'<Control xsi:type="Menu" id="M2P.C.{i}"><Label resid="{s(f"C.{i}", cat)}"/>'
            f'<Supertip><Title resid="C.{i}"/><Description resid="{lng(f"CD.{i}", "Animated presets for " + cat.lower() + ". Pick one to open its form with a live preview.")}"/></Supertip>'
            f"{icon(ico)}<Items>{''.join(items)}</Items></Control>"
        )

    def group(gid, label, ico, controls):
        return f'<Group id="M2P.G.{gid}"><Label resid="{s("G." + gid, label)}"/>{icon(ico)}{"".join(controls)}</Group>'

    g1 = [
        button(
            "Gallery", "Gallery", "Browse every animation preset with thumbnails and search.", "gallery", "showGallery"
        )
    ]
    g1 += [menu(c) for c in cats[:FIRST_GROUP]]
    g2 = [menu(c) for c in cats[FIRST_GROUP:]]
    g2.append(
        button(
            "Code", "From code", "Write or paste any Manim scene and insert it as native slides.", "code", "showCode"
        )
    )
    groups = [
        group(
            "Live",
            "Live code",
            "live",
            [
                button(
                    "SlideCode",
                    "Live code",
                    "The code behind the slide in view, as you move through the deck: edit it, or open it in VS Code, "
                    "and update its slides in place.",
                    "live",
                    "showSlide",
                )
            ],
        ),
        group("Anim", "Animations", "gallery", g1),
        group("More", "More", "code", g2),
        group(
            "Edit",
            "Edit",
            "edit",
            [
                button(
                    "EditSel",
                    "Edit selected",
                    "Reopen the animation on the selected slide with its saved settings; change them and update the slides in place.",
                    "edit",
                    "editSelected",
                ),
                button(
                    "RerSel",
                    "Re-render",
                    "Rebuild the selected animation with the presentation's current theme and slide size.",
                    "rerender",
                    "rerenderSelected",
                ),
                button(
                    "Deck",
                    "Animations in deck",
                    "List every Manim animation in this presentation: edit, re-render, select or delete each one.",
                    "deck",
                    "showDeck",
                ),
            ],
        ),
        group(
            "Pres",
            "Presentation",
            "theme",
            [
                button(
                    "Match",
                    "Match deck theme",
                    "Read colours, fonts and slide size from this presentation so new animations fit it.",
                    "theme",
                    "matchTheme",
                ),
                button(
                    "RerAll",
                    "Re-render all",
                    "Rebuild every Manim animation in this presentation, for example after changing its theme.",
                    "rerender_all",
                    "rerenderAll",
                ),
            ],
        ),
        group(
            "Help",
            "Helper",
            "settings",
            [
                button(
                    "Settings",
                    "Settings",
                    "Helper connection, default look and live preview options.",
                    "settings",
                    "showSettings",
                ),
            ],
        ),
    ]

    # the add-in's key travels in the page address: the helper never serves it, and this file is private
    pane = f"{base}/addin/taskpane.html" + (f"?k={key}" if key else "")
    gs_title = s("GS.Title", "Manim animations are ready")
    gs_desc = lng(
        "GS.Desc",
        "Open the Manim tab: pick a preset from a subject menu, adjust it with a live preview and insert it as native slides.",
    )
    tab_label = s("Tab", "Manim")
    res_images = "".join(f'<bt:Image id="{k}" DefaultValue={quoteattr(v)}/>' for k, v in images.items())
    res_short = "".join(f'<bt:String id="{k}" DefaultValue={quoteattr(v)}/>' for k, v in short.items())
    res_long = "".join(f'<bt:String id="{k}" DefaultValue={quoteattr(v)}/>' for k, v in long.items())

    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!-- manim2pptx add-in manifest, generated by the helper {__version__} for {base}.
     Regenerate with `m2p manifest` after changing the port or adding presets. -->
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0"
           xmlns:ov="http://schemas.microsoft.com/office/taskpaneappversionoverrides"
           xsi:type="TaskPaneApp">
  <Id>{ADDIN_ID}</Id>
  <Version>{_version4(__version__)}</Version>
  <ProviderName>manim2pptx</ProviderName>
  <DefaultLocale>en-US</DefaultLocale>
  <DisplayName DefaultValue="Manim"/>
  <Description DefaultValue="3Blue1Brown-style Manim animations as native, editable PowerPoint slides. No videos."/>
  <IconUrl DefaultValue="{base}/icons/app-32.png"/>
  <HighResolutionIconUrl DefaultValue="{base}/icons/app-64.png"/>
  <SupportUrl DefaultValue="{base}/studio"/>
  <AppDomains><AppDomain>{base}</AppDomain></AppDomains>
  <Hosts><Host Name="Presentation"/></Hosts>
  <Requirements><Sets DefaultMinVersion="1.1"><Set Name="PowerPointApi" MinVersion="1.5"/></Sets></Requirements>
  <DefaultSettings><SourceLocation DefaultValue="{pane}"/></DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/taskpaneappversionoverrides" xsi:type="VersionOverridesV1_0">
    <Requirements><bt:Sets DefaultMinVersion="1.1"><bt:Set Name="SharedRuntime" MinVersion="1.1"/></bt:Sets></Requirements>
    <Hosts>
      <Host xsi:type="Presentation">
        <Runtimes><Runtime resid="Pane.Url" lifetime="long"/></Runtimes>
        <DesktopFormFactor>
          <GetStarted>
            <Title resid="{gs_title}"/>
            <Description resid="{gs_desc}"/>
            <LearnMoreUrl resid="Studio.Url"/>
          </GetStarted>
          <FunctionFile resid="Pane.Url"/>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <CustomTab id="M2P.Tab">
              {"".join(groups)}
              <Label resid="{tab_label}"/>
            </CustomTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
    </Hosts>
    <Resources>
      <bt:Images>{res_images}</bt:Images>
      <bt:Urls><bt:Url id="Pane.Url" DefaultValue="{pane}"/><bt:Url id="Studio.Url" DefaultValue="{base}/studio"/></bt:Urls>
      <bt:ShortStrings>{res_short}</bt:ShortStrings>
      <bt:LongStrings>{res_long}</bt:LongStrings>
    </Resources>
  </VersionOverrides>
</OfficeApp>
'''

"""The window look the tray and the installer share: the light and dark palette, the system theme, and the ttk styles.

Controls have rounded corners: ttk image elements stretch small anti-aliased pictures (stacklib/shapes.py) to any
size, so buttons, fields, drop-downs, cards, tabs, status badges, check boxes, switches and scrollbars
all come from here. Change colours here once; scripts/tray.py and scripts/installer.py both call apply().

Styles for callers: CardBox.TFrame (a card: rounded, outlined), Pill.TFrame (a rounded chip on the page),
Badge.Good/Warn/Bad/Off.TLabel (a state in a tinted chip), Switch.TCheckbutton (an on/off switch; Page.Switch on the
page), Seg.TRadiobutton (one choice of a segmented control), Page.Vertical.TScrollbar (a scrollbar on the page),
Accent.TButton (the page's one primary action), Danger.TButton (a destructive action).
"""
from __future__ import annotations

from . import IS_WINDOWS
from . import shapes
from .shapes import mix, rgb

FONT = "Segoe UI" if IS_WINDOWS else "TkDefaultFont"
# Semibold reads as a heading without the weight of bold; Windows has had it since Windows 7.
FONT_STRONG = ("Segoe UI Semibold", "normal") if IS_WINDOWS else (FONT, "bold")

# Window palette (light / dark): neutral surfaces, one blue accent for data, status colours only for state.
# Every colour used for text (ink2, muted, accent, good, warn, bad) is at least 4.5:1 on page and card, and accent_ink
# at least 4.5:1 on accent and accent_hover (WCAG AA); check changes with .claude/skills/ux-rules/scripts/contrast.py.
# Buttons get a fill of their own (control, a step off the card) and an outline, so they read as buttons in a
# grayscale screenshot; ink is 13:1 or more on control and control_hover, danger (Remove, Delete) 4.5:1 or more on
# card and hover. The badge colours (<state>_bg behind <state>_ink) are derived below and are 5.3:1 or more.
THEMES = {
    "light": {
        "page": "#f3f3f1", "card": "#fcfcfb", "ink": "#0b0b0b", "ink2": "#52514e", "muted": "#6b6a65",
        "grid": "#e1e0d9", "border": "#dcdbd4", "accent": "#2368c0", "accent_ink": "#ffffff", "hover": "#ebeae5",
        "good": "#087a08", "warn": "#8a5f00", "bad": "#c03535", "select": "#dbe8f8",
        "control": "#f3f3f1", "control_hover": "#e7e6e0", "control_border": "#c9c8c0", "danger": "#c03535",
        "accent_hover": "#1c5aa8", "accent_press": "#174b8c",
    },
    "dark": {
        "page": "#111110", "card": "#1a1a19", "ink": "#f0efec", "ink2": "#c3c2b7", "muted": "#898781",
        "grid": "#2c2c2a", "border": "#33332f", "accent": "#3987e5", "accent_ink": "#0b0b0b", "hover": "#252523",
        "good": "#0ca30c", "warn": "#fab219", "bad": "#e05252", "select": "#1f3a5c",
        "control": "#262624", "control_hover": "#30302d", "control_border": "#4a4945", "danger": "#ec6a6a",
        "accent_hover": "#4f97ec", "accent_press": "#2f78d0",
    },
}
for _name, _t in THEMES.items():
    _tint, _toward = (0.12, 0.25) if _name == "light" else (0.16, 0.30)
    for _state in ("good", "warn", "bad"):
        _t[f"{_state}_bg"] = mix(_t["card"], _t[_state], _tint)
        _t[f"{_state}_ink"] = mix(_t[_state], _t["ink"], _toward)
    _t["off_bg"], _t["off_ink"] = mix(_t["card"], _t["ink2"], 0.10), _t["ink2"]
    _t["thumb"], _t["thumb_hover"] = mix(_t["page"], _t["ink2"], 0.40), mix(_t["page"], _t["ink2"], 0.65)


def system_theme() -> str:
    if IS_WINDOWS:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
        except OSError:
            pass
    return "light"


def dark_title_bar(window) -> None:
    """A dark title bar on Windows when the system uses the dark theme (DWMWA_USE_IMMERSIVE_DARK_MODE)."""
    if not (IS_WINDOWS and system_theme() == "dark"):
        return
    try:
        import ctypes

        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
    except (OSError, AttributeError):
        pass


# ---------- pictures for the image elements ----------

_CACHE: dict[tuple, str] = {}
# The stretchable middle of a 9-slice picture, in pixels. Tk fills a widget by tiling the middle, one blit per tile,
# so a 2-pixel middle meant tens of thousands of blits for one card.
MIDDLE = 64


def _box(b: int, r: float, fill: str | None, border: str | None, width: float, bg: str) -> str:
    """A rounded rectangle with corners of b pixels and a MIDDLE-pixel middle, its edges flattened over `bg` (the
    style's background), as base64 PNG."""
    key = ("box", b, r, fill, border, width, bg)
    if key not in _CACHE:
        n = 2 * b + 2
        c = shapes.Canvas(n, n)
        c.rrect((0, 0, n, n), r, rgb(fill) if fill else None, rgb(border) if border else None, width)
        _CACHE[key] = c.grow(b, b, MIDDLE, MIDDLE).flatten(bg).b64()
    return _CACHE[key]


def _pictures(t: dict, u: float) -> dict[str, tuple[str, dict]]:
    """Every picture the styles use: name -> (base64 PNG, element options). `u` is pixels per 96-dpi pixel."""
    def px(n: float) -> int:
        return max(1, round(n * u))

    one, two = max(1.0, round(u)), max(2.0, round(2 * u))
    out: dict[str, tuple[str, dict]] = {}

    # Buttons, fields and cards: a square picture whose corners stay and whose edges and middle stretch. `bg` is
    # what the widget sits on (its style's background): the card, or the page for cards and chips.
    def nine(name: str, r: int, fill, border=None, width=one, bg=t["card"], **opts) -> None:
        b = r + 2
        # width and height: the size the element asks for, the small picture's, not the grown one's.
        out[name] = (_box(b, r, fill, border, width, bg), {"border": b, "sticky": "nsew", "width": 2 * b + 2,
                                                           "height": 2 * b + 2, **opts})

    r_btn, r_field, r_card = px(6), px(5), px(10)
    pad_btn = (px(6), px(3))   # inside the outline; the style's padding adds the rest

    def button_pic(name: str, fill, border, width=one) -> None:
        nine(name, r_btn, fill, border, width, padding=pad_btn)

    button_pic("btn", t["control"], t["control_border"])
    button_pic("btn.hover", t["control_hover"], t["control_border"])
    button_pic("btn.press", mix(t["control_hover"], t["ink"], 0.08), t["control_border"])
    button_pic("btn.focus", t["control"], t["accent"], two)
    button_pic("btn.focus.hover", t["control_hover"], t["accent"], two)
    button_pic("btn.disabled", t["card"], t["border"])
    button_pic("accent", t["accent"], t["accent"])
    button_pic("accent.hover", t["accent_hover"], t["accent_hover"])
    button_pic("accent.press", t["accent_press"], t["accent_press"])
    button_pic("accent.focus", t["accent"], t["ink"], two)
    button_pic("accent.focus.hover", t["accent_hover"], t["ink"], two)
    button_pic("accent.disabled", t["control"], t["border"])
    button_pic("danger", t["card"], t["danger"])
    button_pic("danger.hover", t["hover"], t["danger"])
    button_pic("danger.focus", t["card"], t["ink"], two)
    button_pic("danger.disabled", t["card"], t["border"])
    pad_field = (px(8), px(4), px(6), px(4))
    nine("field", r_field, t["card"], t["control_border"], padding=pad_field)
    nine("field.hover", r_field, t["card"], t["muted"], padding=pad_field)
    nine("field.focus", r_field, t["card"], t["accent"], two, padding=pad_field)
    nine("field.disabled", r_field, t["page"], t["border"], padding=pad_field)
    # Frames keep their own padding: no element padding (by default the corner size) on top of it.
    nine("card", r_card, t["card"], t["border"], bg=t["page"], padding=0)
    nine("pill", px(8), t["card"], t["border"], bg=t["page"], padding=0)
    for state in ("good", "warn", "bad", "off"):
        nine(f"badge.{state}", px(7), t[f"{state}_bg"], padding=(px(8), px(2), px(8), px(2)))
    nine("seg", r_btn, None, padding=pad_btn)
    nine("seg.hover", r_btn, t["hover"], padding=pad_btn)
    nine("seg.on", r_btn, t["accent"], padding=pad_btn)
    nine("seg.on.hover", r_btn, t["accent_hover"], padding=pad_btn)
    nine("seg.focus", r_btn, None, t["accent"], two, padding=pad_btn)
    nine("seg.on.focus", r_btn, t["accent"], t["ink"], two, padding=pad_btn)

    # Tabs: a rounded hover fill, and an accent underline under the chosen tab.
    tb = px(10)
    tw, th = 2 * tb + 2, 2 * tb + 2
    bar = px(3)

    def tab(name: str, fill=None, underline=None, ring=None) -> None:
        c = shapes.Canvas(tw, th)
        if fill:
            c.rrect((0, 0, tw, th - bar - one), px(6), rgb(fill))
        if ring:
            c.rrect((0, 0, tw, th - bar - one), px(6), None, rgb(ring), two)
        if underline:
            c.rrect((px(8), th - bar, tw - px(8), th), bar / 2, rgb(underline))
        out[name] = (c.grow(tb, tb, MIDDLE, MIDDLE).flatten(t["page"]).b64(),
                     {"border": tb, "sticky": "nsew", "width": tw, "height": th})

    tab("tab")
    tab("tab.hover", fill=t["hover"])
    tab("tab.on", underline=t["accent"])
    tab("tab.on.focus", underline=t["accent"], ring=t["accent"])
    # The notebook's client area: a hairline under the tab row, nothing else.
    c = shapes.Canvas(3, 3)
    for i in range(3):
        c.px[i] = rgb(t["grid"])
    out["tabs.client"] = (c.grow(1, 1, MIDDLE, MIDDLE).b64(), {"border": 1, "sticky": "nsew", "width": 3, "height": 3})

    # Check box: a rounded square, filled with the accent and ticked when chosen. The picture is wider than the box
    # by the gap to the label.
    s, gap = px(16), px(7)
    cw, ch = s + 2 + gap, s + 2

    def check(name: str, fill, border, tick=None) -> None:
        c = shapes.Canvas(cw, ch)
        c.rrect((1, 1, 1 + s, 1 + s), px(4), rgb(fill) if fill else None, rgb(border), one)
        if tick:
            c.polyline([(1 + 0.25 * s, 1 + 0.53 * s), (1 + 0.43 * s, 1 + 0.71 * s), (1 + 0.76 * s, 1 + 0.32 * s)],
                       max(1.5, 1.7 * u), rgb(tick))
        out[name] = (c.b64(), {"sticky": ""})

    check("check", None, t["muted"])
    check("check.hover", t["hover"], t["ink2"])
    check("check.on", t["accent"], t["accent"], t["accent_ink"])
    check("check.on.hover", t["accent_hover"], t["accent_hover"], t["accent_ink"])
    check("check.disabled", None, t["border"])
    check("check.on.disabled", t["border"], t["border"], t["muted"])

    # Switch: a pill track with a knob, left when off and right (on the accent) when on.
    sw, sh = px(34), px(18)
    ww, wh = sw + 2 + gap, sh + 2

    def switch(name: str, track, border, knob, on: bool) -> None:
        c = shapes.Canvas(ww, wh)
        c.rrect((1, 1, 1 + sw, 1 + sh), sh / 2, rgb(track) if track else None, rgb(border) if border else None, one)
        rad = sh / 2 - px(4) + (u if on else 0)
        cx = 1 + (sw - sh / 2 if on else sh / 2)
        c.circle(cx, 1 + sh / 2, rad, rgb(knob))
        out[name] = (c.b64(), {"sticky": ""})

    switch("switch", None, t["muted"], t["ink2"], False)
    switch("switch.hover", t["hover"], t["ink2"], t["ink"], False)
    switch("switch.on", t["accent"], None, t["accent_ink"], True)
    switch("switch.on.hover", t["accent_hover"], None, t["accent_ink"], True)
    switch("switch.disabled", None, t["border"], t["border"], False)
    switch("switch.on.disabled", t["border"], None, t["muted"], True)

    # Drop-down chevron.
    aw, ah = px(22), px(14)

    def chevron(name: str, colour) -> None:
        c = shapes.Canvas(aw, ah)
        mx, my, d = aw / 2 - u, ah / 2, 3.6 * u
        c.polyline([(mx - d, my - d / 2), (mx, my + d / 2), (mx + d, my - d / 2)], max(1.2, 1.5 * u), rgb(colour))
        out[name] = (c.b64(), {"sticky": ""})

    chevron("arrow", t["ink2"])
    chevron("arrow.disabled", t["muted"])

    # Slim scrollbar: a rounded thumb in a clear trough; the trough takes the style's background.
    bw, thumb = px(12), px(6)
    tb2 = thumb // 2 + 2
    for name, colour in (("thumb", t["thumb"]), ("thumb.hover", t["thumb_hover"])):
        c = shapes.Canvas(bw, 2 * tb2 + 2)
        x0 = (bw - thumb) / 2
        c.rrect((x0, 1, x0 + thumb, 2 * tb2 + 1), thumb / 2, rgb(colour))
        out[name] = (c.grow(0, tb2, 1, MIDDLE).flatten(t["card"]).b64(),
                     {"border": (0, tb2, 0, tb2), "sticky": "nsew", "width": bw, "height": 2 * tb2 + 2})
    out["trough"] = (shapes.Canvas(bw, 3).grow(0, 1, 1, MIDDLE).b64(),
                     {"border": (0, 1, 0, 1), "sticky": "ns", "width": bw, "height": 3})

    return out


def _scale(root) -> float:
    """Pixels per 96-dpi pixel: 1.0 at 100 % (or in a process that does not declare DPI awareness), 1.5 at 150 %."""
    try:
        return max(1.0, float(root.tk.call("tk", "scaling")) / (96 / 72))
    except Exception:
        return 1.0


def _images(root, t: dict) -> dict:
    """Create or recolour the PhotoImages for `t` on root's interpreter; returns name -> (image, element options)."""
    import tkinter as tk

    store = root.__dict__.setdefault("_theme_images", {})
    out = {}
    for name, (data, opts) in _pictures(t, _scale(root)).items():
        img = store.get(name)
        if img is None:
            img = store[name] = tk.PhotoImage(master=root, data=data)
        else:
            img.configure(data=data)   # elements keep the same image, so a theme change needs no new elements
        out[name] = (img, opts)
    return out


def _element(s, name: str, imgs: dict, base: str, states: list[tuple[str, str]]) -> None:
    """An image element `name` drawing picture `base`, with ("state ...", picture) overrides in priority order."""
    if name in s.element_names():
        return
    img, opts = imgs[base]
    spec = [img] + [(tuple(st.split()), imgs[p][0]) for st, p in states]
    s.element_create(name, "image", *spec, **opts)


def apply(root, theme: str | None = None) -> dict:
    """Style every ttk widget of root's interpreter for the system theme (or `theme`) and return its palette."""
    from tkinter import ttk

    t = THEMES[theme or system_theme()]
    s = ttk.Style(root)
    s.theme_use("clam")
    imgs = _images(root, t)
    base = (FONT, 10)
    strong = FONT_STRONG[0]
    weight = FONT_STRONG[1]
    s.configure(".", background=t["page"], foreground=t["ink"], font=base, bordercolor=t["border"],
                lightcolor=t["card"], darkcolor=t["card"], troughcolor=t["page"], focuscolor=t["accent"])

    # Cards and chips. Card.TFrame is the plain card surface (rows and groups inside a card); CardBox.TFrame is the
    # card itself, rounded and outlined, on the page.
    s.configure("Card.TFrame", background=t["card"])
    _element(s, "CardBox.bg", imgs, "card", [])
    s.layout("CardBox.TFrame", [("CardBox.bg", {"sticky": "nsew"})])
    s.configure("CardBox.TFrame", background=t["page"])
    _element(s, "Pill.bg", imgs, "pill", [])
    s.layout("Pill.TFrame", [("Pill.bg", {"sticky": "nsew"})])
    s.configure("Pill.TFrame", background=t["page"])

    s.configure("TLabel", background=t["page"], foreground=t["ink"])
    for name, fg, font in (("", t["ink"], base), ("Muted", t["muted"], (FONT, 9)), ("Sub", t["ink2"], base),
                           ("Title", t["ink"], (strong, 12, weight)), ("Big", t["ink"], (strong, 18, weight))):
        s.configure(f"Card.{name}.TLabel" if name else "Card.TLabel", background=t["card"], foreground=fg, font=font)
    s.configure("Card.Name.TLabel", background=t["card"], foreground=t["ink"], font=(strong, 10, weight))
    s.configure("Head.TLabel", background=t["page"], foreground=t["ink"], font=(strong, 17, weight))
    s.configure("HeadSub.TLabel", background=t["page"], foreground=t["ink2"])
    s.configure("Warn.TLabel", background=t["card"], foreground=t["warn"])
    s.configure("Bad.TLabel", background=t["card"], foreground=t["bad"])
    s.configure("Good.TLabel", background=t["card"], foreground=t["good"])
    s.configure("Card.Head.TLabel", background=t["card"], foreground=t["ink2"], font=(strong, 9, weight))
    # A state in a tinted, rounded chip: Running, Stopped, Starting... The text is 5:1 or more on its tint.
    for state in ("good", "warn", "bad", "off"):
        cap = state.capitalize()
        _element(s, f"Badge{cap}.bg", imgs, f"badge.{state}", [])
        s.layout(f"Badge.{cap}.TLabel", [(f"Badge{cap}.bg", {"sticky": "nsew", "children": [
            ("Label.padding", {"sticky": "nsew", "children": [("Label.label", {"sticky": "nsew"})]})]})])
        s.configure(f"Badge.{cap}.TLabel", background=t["card"], foreground=t[f"{state}_ink"], font=(FONT, 9))

    # Text fields and drop-downs: a rounded field, outlined; 2 px accent outline on focus, a darker one on hover.
    field_states = [("disabled", "field.disabled"), ("focus", "field.focus"), ("hover", "field.hover")]
    _element(s, "RField.field", imgs, "field", field_states)
    s.layout("TEntry", [("RField.field", {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])
    s.configure("TEntry", background=t["card"], fieldbackground=t["card"], foreground=t["ink"], insertcolor=t["ink"],
                padding=1, selectbackground=t["select"], selectforeground=t["ink"])
    s.map("TEntry", foreground=[("disabled", t["muted"])])
    _element(s, "RCombo.field", imgs, "field", field_states)
    _element(s, "RCombo.downarrow", imgs, "arrow", [("disabled", "arrow.disabled")])
    s.layout("TCombobox", [("RCombo.field", {"sticky": "nsew", "children": [
        ("RCombo.downarrow", {"side": "right", "sticky": "ns"}),
        ("Combobox.padding", {"expand": "1", "sticky": "nsew", "children": [("Combobox.textarea", {"sticky": "nsew"})]})]})])
    s.configure("TCombobox", background=t["card"], fieldbackground=t["card"], foreground=t["ink"], padding=1,
                arrowcolor=t["ink2"], insertcolor=t["ink"])
    # Hide clam's own cue for a focused read-only box (its selected text): the field's outline shows focus instead.
    s.map("TCombobox", fieldbackground=[("readonly", t["card"])], foreground=[("disabled", t["muted"]), ("readonly", t["ink"])],
          selectbackground=[("readonly", t["card"])], selectforeground=[("readonly", t["ink"])])
    root.option_add("*TCombobox*Listbox.background", t["card"])
    root.option_add("*TCombobox*Listbox.foreground", t["ink"])
    root.option_add("*TCombobox*Listbox.font", base)
    root.option_add("*TCombobox*Listbox.borderWidth", 0)
    root.option_add("*TCombobox*Listbox.relief", "flat")
    # The chosen row: the accent fill with its ink (3:1 or more against the card), not a tint of the card.
    root.option_add("*TCombobox*Listbox.selectBackground", t["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", t["accent_ink"])

    # Buttons: rounded, filled and outlined. Keyboard focus is a 2 px outline: accent on plain buttons, ink on the
    # accent and danger ones (3:1 or more either way). The pictures' corners show the style's background, the card.
    def button(style: str, element: str, pic: str, fg: str, disabled_fg: str) -> None:
        _element(s, element, imgs, pic, [("disabled", f"{pic}.disabled"), ("pressed", f"{pic}.press" if f"{pic}.press" in imgs else f"{pic}.hover"),
                                          ("focus active", f"{pic}.focus.hover" if f"{pic}.focus.hover" in imgs else f"{pic}.focus"),
                                          ("focus", f"{pic}.focus"), ("active", f"{pic}.hover")])
        s.layout(style, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
        s.configure(style, background=t["card"], foreground=fg, padding=(8, 2), anchor="center")
        s.map(style, foreground=[("disabled", disabled_fg)], background=[("active", t["card"])])

    button("TButton", "RButton.bg", "btn", t["ink"], t["muted"])
    button("Accent.TButton", "RAccent.bg", "accent", t["accent_ink"], t["muted"])
    button("Danger.TButton", "RDanger.bg", "danger", t["danger"], t["muted"])

    # Progress bar: a thin flat track and bar. ttk image elements here made Tk 9.0.4 loop forever while an
    # indeterminate bar animates, so this one stays Tk's own drawing.
    s.configure("Horizontal.TProgressbar", background=t["accent"], troughcolor=t["grid"], bordercolor=t["grid"],
                lightcolor=t["accent"], darkcolor=t["accent"], thickness=max(6, round(8 * _scale(root))))

    # A segmented control (Usage's period and grouping): rounded segments, the chosen one on the accent.
    _element(s, "Seg.bg", imgs, "seg", [("focus selected", "seg.on.focus"), ("selected active", "seg.on.hover"),
                                         ("selected", "seg.on"), ("focus", "seg.focus"), ("active", "seg.hover")])
    s.layout("Seg.TRadiobutton", [("Seg.bg", {"sticky": "nsew", "children": [("Radiobutton.padding", {"sticky": "nsew", "children": [
        ("Radiobutton.label", {"sticky": "nsew"})]})]})])
    s.configure("Seg.TRadiobutton", background=t["card"], foreground=t["ink2"], padding=(8, 2))
    s.map("Seg.TRadiobutton", foreground=[("selected", t["accent_ink"]), ("active", t["ink"])],
          background=[("active", t["card"])])

    # Check boxes and switches: the indicator picture (box or switch, with the gap to its label), then the label.
    # Keyboard focus is a 2 px accent outline around the whole control (clam draws it for a solid relief).
    def toggle(style: str, element: str, pic: str) -> None:
        _element(s, element, imgs, pic, [("disabled selected", f"{pic}.on.disabled"), ("disabled", f"{pic}.disabled"),
                                          ("selected active", f"{pic}.on.hover"), ("selected", f"{pic}.on"),
                                          ("active", f"{pic}.hover")])
        s.layout(style, [("Checkbutton.border", {"sticky": "nswe", "children": [("Checkbutton.padding", {"sticky": "nswe", "children": [
            (element, {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "w"})]})]})])
        s.configure(style, background=t["card"], foreground=t["ink"], relief="flat", padding=(2, 2, 4, 2), borderwidth=2,
                    bordercolor=t["card"], lightcolor=t["card"], darkcolor=t["card"])
        s.map(style, background=[("active", t["card"])], foreground=[("disabled", t["muted"])],
              relief=[("focus", "solid")], bordercolor=[("focus", t["accent"])])

    toggle("TCheckbutton", "RCheck.indicator", "check")
    toggle("Switch.TCheckbutton", "RSwitch.indicator", "switch")
    for style in ("Page.TCheckbutton", "Page.Switch.TCheckbutton"):
        s.configure(style, background=t["page"], bordercolor=t["page"], lightcolor=t["page"], darkcolor=t["page"])
        s.map(style, background=[("active", t["page"])])

    # Tabs: flat labels on the page; the chosen one in ink with an accent underline, the others in ink2 with a
    # rounded hover fill. A hairline under the row separates the tabs from their content.
    _element(s, "RTab.tab", imgs, "tab", [("selected focus", "tab.on.focus"), ("selected", "tab.on"), ("active", "tab.hover")])
    s.layout("TNotebook.Tab", [("RTab.tab", {"sticky": "nsew", "children": [("Notebook.padding", {"sticky": "nsew", "children": [
        ("Notebook.label", {"sticky": ""})]})]})])
    s.configure("TNotebook.Tab", background=t["page"], foreground=t["ink2"], padding=(14, 6, 14, 10), font=(FONT, 10))
    # clam gives the chosen tab other padding, which dropped its label below the others: the same for every state.
    s.map("TNotebook.Tab", foreground=[("selected", t["ink"]), ("active", t["ink"])], background=[("selected", t["page"])],
          expand=[("selected", (0, 0, 0, 0))], padding=[("selected", (14, 6, 14, 10))])
    _element(s, "RTabs.client", imgs, "tabs.client", [])
    s.layout("TNotebook", [("RTabs.client", {"sticky": "nsew"})])
    s.configure("TNotebook", background=t["page"], borderwidth=0, tabmargins=(0, 0, 0, 0))

    s.configure("Treeview", background=t["card"], fieldbackground=t["card"], foreground=t["ink"], rowheight=28,
                borderwidth=0, bordercolor=t["card"], lightcolor=t["card"], darkcolor=t["card"])
    s.map("Treeview", background=[("selected", t["accent"])], foreground=[("selected", t["accent_ink"])])
    s.configure("Treeview.Heading", background=t["card"], foreground=t["ink2"], relief="flat", font=(strong, 9, weight),
                padding=(6, 5), bordercolor=t["grid"], lightcolor=t["card"], darkcolor=t["grid"])
    s.map("Treeview.Heading", background=[("active", t["hover"])])

    # Slim scrollbars: a rounded thumb, no arrows. The trough is clear, so it takes the style's background: the card
    # by default, the page for Page.Vertical.TScrollbar.
    _element(s, "RScroll.trough", imgs, "trough", [])
    _element(s, "RScroll.thumb", imgs, "thumb", [("pressed", "thumb.hover"), ("active", "thumb.hover")])
    s.layout("Vertical.TScrollbar", [("RScroll.trough", {"sticky": "ns", "children": [
        ("RScroll.thumb", {"expand": "1", "sticky": "nsew"})]})])
    # clam maps other backgrounds onto disabled (all of it in view) and active scrollbars; keep the surface's.
    for style, bg in (("Vertical.TScrollbar", t["card"]), ("Page.Vertical.TScrollbar", t["page"])):
        s.configure(style, background=bg, troughcolor=bg)
        s.map(style, background=[("disabled", bg), ("pressed", bg), ("active", bg)])

    # Enter presses the focused button, as on Windows (ttk answers only Space). "break" keeps a window's own
    # <Return> binding (the installer's Next and Install) from also running when Back or Cancel has the focus.
    root.bind_class("TButton", "<Return>", lambda e: (e.widget.invoke(), "break")[1])

    return t

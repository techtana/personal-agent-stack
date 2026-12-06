# Desktop windows with Tkinter on Windows

## What this is and why the project needs it

Agent Stack has no web front end for its own control surface. The tray window (`scripts/tray.py`), the installer
(`scripts/installer.py`) and voice typing's floating buttons (`scripts/stacklib/dictation/overlay.py`) are desktop
windows built with Python's Tkinter, the binding to the Tk toolkit that ships with Python. That choice keeps the app
close to the standard library (the theme needs no Pillow), which matters because Smart App Control judges compiled
modules one by one. The price is that Tk is old, has a few sharp edges on Windows, and does not draw modern controls by itself. This file explains how Tk
works, how the project made it look current, and which bugs cost time. The UX rules the windows follow are in the
`ux-rules` skill, whose references start at
[../../.claude/skills/ux-rules/references/README.md](../../.claude/skills/ux-rules/references/README.md); they are not
repeated here.

## The ideas, built up from zero

**Widgets and the event loop.** A **widget** is one piece of a window: a button, a label, a text field, a frame that
holds other widgets. Tk keeps all widgets in one tree. The program then calls `mainloop()`, which is the **event
loop**: it waits for something to happen (a click, a key, a timer, a redraw request), runs the code attached to that
event, and goes back to waiting.

Think of a single cook in a small kitchen. Orders arrive on a rail. The cook takes one order at a time and finishes
it before looking at the next. If one order takes ten minutes, every other order waits, and the diners see nothing
happen. That is a frozen window. The analogy stops working in one place: a real cook can be helped by other cooks, but
Tk cannot. Only the thread that created the widgets may touch them. Another thread that changes a label can crash the
program or corrupt state, and nothing warns you first.

So the project uses the pattern the tray shows: a background thread (the status poller, a start or stop worker, the
tray icon's menu callbacks) puts a small function on a queue (`ui_queue`), and the Tk thread empties that queue on a
timer. `after(ms, fn)` asks Tk to call `fn` later, from the Tk thread, and the queue drain in `tray.py` runs this way
every 100 ms. An **idle task** is a related idea: `update_idletasks()` makes Tk finish pending layout and redraw work
now, without handling user events. It is how code measures a widget's real size before using it.

**ttk, themes and styles.** Tk has two widget families. The classic one draws the same on every platform and is hard
to restyle. **ttk** ("themed Tk") separates a widget's behaviour from its look. The look comes from a **theme**. A
theme defines **styles**, and a style defines a **layout**: a tree of **elements**, the smallest drawn parts (a
border, a padding box, a label, a focus ring). `style.configure` sets a style's fixed options (colours, fonts,
padding). `style.map` sets options that depend on **states** such as `focus`, `disabled`, `active`, `pressed` and
`selected`; the first matching entry wins, so the order of entries matters.

The project builds on the `clam` theme because its elements take colours from options, so one palette can drive
everything. Clam has quirks. It draws a border only when the relief is `solid` or `raised`. A custom layout that
leaves out the `X.focus` element shows no keyboard focus at all. And it maps its own padding and backgrounds onto
some states (the selected tab, disabled scrollbars), which the project overrides.

**Image elements and 9-slice stretching.** ttk cannot round corners with colour options. It can, however, draw an
element from a small picture, an **image element**. To make a picture fit any size, Tk uses **9-slice stretching**:
the picture is cut by a border into nine parts. The four corners stay as they are, the four edges stretch in one
direction, and the centre stretches in both.

Think of a picture frame cut at the corners. You can make a frame of any size from the same four corner pieces and
four straight strips. The analogy stops working at the strips: a real strip is cut to length, while Tk fills the
space by tiling the picture's middle, one blit (copy to screen) per tile. A 2-pixel middle therefore needs many
blits, which turns out to matter a lot (see the worked example).

`stacklib/shapes.py` makes these pictures. It draws anti-aliased rounded rectangles in pure Python from signed
distances to the shape's edge, and writes PNG data with an alpha channel (transparency). No Pillow is needed.
`theme.py` hands the PNG to `tk.PhotoImage`, registers it with `style.element_create(name, "image", ...)`, and lists
state overrides as extra pictures (`btn.hover`, `btn.focus`, `btn.disabled`).

**Worked example: one card.** The first version of the pictures had soft (partly transparent) corner pixels and a
2-pixel middle. On Tk 9.0.4 for Windows, a photo with any partial alpha is drawn by reading the screen back for each
blit. With a 2-pixel middle, the code comment in `theme.py` counts tens of thousands of blits for one card, and
`update()` seemed to hang: the lessons file records minutes for one card. Three changes fixed it. The corners are
flattened over the style's background colour, so every pixel is fully clear or fully opaque (`Canvas.flatten`). The
middle is repeated to 64 pixels (`MIDDLE = 64`, `Canvas.grow`). And each element is told its small size, so a button
does not ask for the size of the grown picture. A picture whose corners are b pixels wide is drawn at 2b + 2, then
grown to 2b + 64. The project's test (`test_stretched_pictures_draw_fast_in_tk`) checks all three rules on every
stretched picture.

**Geometry managers and `<Configure>`.** A **geometry manager** (`pack`, `grid`, `place`) decides each widget's size
and position. Tk sends a `<Configure>` event to a widget when its size changes. If a handler for that event changes a
size, which causes another `<Configure>`, the two can chase each other forever. The project hit this with a box that
capped its own height from the page height minus its own height. The fix was to measure the rest of the page once
(set the box to 1 pixel, call `update_idletasks`), and then compare only against that fixed figure.

**Scrolling and the wheel.** Tk frames do not scroll. The usual answer is a **canvas** holding a frame, with a
scrollbar tied to the canvas. The mouse wheel goes to the widget under the pointer. A read-only combobox under the
pointer would take the wheel and change its value, so the project binds `TCombobox` `<MouseWheel>` to scroll the
parent and returns `"break"`, which stops other handlers.

**Theme, contrast and keyboard.** `theme.system_theme()` reads the Windows setting `AppsUseLightTheme` from the
registry and picks the `light` or `dark` palette; `dark_title_bar` asks the Desktop Window Manager for a dark title
bar. Text colours must reach a contrast ratio of 4.5:1 against their background, the WCAG AA level. For the keyboard,
ttk buttons answer Space but not Enter, so `apply()` binds `<Return>` on the `TButton` class and returns `"break"`
so a window's own Enter handler does not also run.

**DPI.** On a scaled display (150%), a process that does not declare **DPI awareness** (dots per inch) gets bitmap
scaling from Windows: text looks soft. The installer calls `SetProcessDpiAwareness(1)` before creating Tk. Theme
pictures take a scale factor from Tk's `scaling` setting.

**The tray icon.** The icon in the notification area comes from **pystray**, which runs its own thread. Its menu
callbacks run on that thread, not the Tk thread, so they post to `ui_queue`. Icon updates must be serialised.

**Talking to Windows directly.** Python's `ctypes` calls Win32 functions. The project uses it for the clipboard (open
it with an owner window made on the same thread), the text caret position (`GetGUIThreadInfo`) and for taking the
keyboard focus (`AttachThreadInput`).

## Rules of thumb and typical numbers

| Rule or figure | Value | Source |
|---|---|---|
| Only the Tk thread touches widgets; other threads post to `ui_queue`, drained by `after` | every 100 ms in the tray | `scripts/tray.py` (`_drain_ui_queue`) |
| Stretched pictures: clear-or-opaque pixels, middle at least 64 px, element size set small | `MIDDLE = 64` | `scripts/stacklib/theme.py`; lessons 2026-12-02 |
| Making the whole set of pictures | 0.2-0.3 s, once per window | state.md item 44 |
| Text contrast | 4.5:1 or more on page and card | `theme.py` comments; `tests/test_theme.py` |
| Focus ring and selected-row fill | 2 px outline; 3:1 or more | `theme.py` comments |
| Progress bars | clam's own drawing, never an image element | lessons 2026-12-02 |
| Screen budget of the agent session | 1024 x 768 | lessons 2026-11-09 |
| Installer features table width | about 1,000 px before one more column; about 1,100 px after; 1,003 px with a marks-only column | lessons 2026-11-09; state.md item 42 |
| Speed of a status check of stopped services | run in parallel; a refused localhost connection takes about 2 s | lessons 2026-11-01 |
| Click feedback | no I/O between a click and its visible change | lessons 2026-11-01 |
| Tray row update after Start/Stop click | 6-9 ms measured | state.md, tray UX note of 2026-11-01 (before the Verified section) |
| Python and Tk versions behind the bugs below | Python 3.14.7, Tk 9.0.4, Windows 11 | lessons 2026-11-07, 2026-12-02 |

## Common misconceptions and edge cases

**"A thread can update a label if it takes care."** It cannot. Use the queue, even for one word.

**"A hung window is always slow code."** Not always. The 2026-12-02 hang was Tk drawing, not Python code, and a Python
profiler showed nothing useful. `py-spy dump --native` found it, because it shows the native frames (`Tk_PhotoGetImage`,
`XGetImage`) under the Python ones.

**"Soft edges are always nicer."** In ttk image elements on this Tk, they cost minutes. The edges are flattened over
the known background instead. The consequence: a rounded control sits only on the background it was flattened for.
That is why `CardBox.TFrame` and the buttons have a style background of the card, and `Page.*` variants exist for
widgets on the page.

**"An image element works anywhere."** Not for the progress bar. An image element used as the bar of an indeterminate
`Progressbar`, or an image trough around Tk's own bar, made Tk loop forever once it animated. Clam's drawn elements
stay there.

**"A removed focus ring is only cosmetic."** A custom layout without `X.focus` hides the keyboard focus entirely. The
project maps `relief=solid` plus a `bordercolor` on the `focus` state to get a 2 px ring, or uses an image that
changes on `focus`.

**"Clipboard calls from Tk are fine."** Tk 9.0's `clipboard_clear` crashed Python 3.14.7 on Windows with an access
violation. The project uses the Win32 clipboard through `ctypes`, with an owner window created per operation and
destroyed after `CloseClipboard`. A window left as clipboard owner on a thread without a message loop could block
another program's `EmptyClipboard`; this was found in review, not seen in practice.

**"The icon can be swapped from any thread."** In pystray on Windows, two threads swapping the icon image at once fail
with WinError 1402, so updates are serialised.

**"A popup menu opened by a background app gets the keyboard."** It did not. A plain `SetForegroundWindow` was refused
when the process had no recent input. What worked: a 1-pixel window with alpha 0 at the spot, brought to the front,
and `AttachThreadInput` to the front window's thread for the call, then detached. Hand the front back to the original
window before destroying the 1-pixel one. `GetGUIThreadInfo` gives the system caret; browsers and Electron apps often
do not show one, so the code falls back to the pointer.

**"A hidden Tk window can be captured."** Tk paints nothing in a window placed off-screen. See how the project checks
a window's look in section 5.

**"The tests cover every menu."** A Tk menu that calls the app by method name fails only when clicked. A renamed
method passed all unit tests. A test reads `overlay.py` with `ast` and checks each `app.<name>` against the `App`
class.

**Mouse wheel on Linux.** The X11 wheel bindings were not verified (state.md, tray UX note of 2026-11-01).

## How the project uses it

| File | Role |
|---|---|
| `scripts/stacklib/theme.py` | The palette (`THEMES`, light and dark), `system_theme`, `dark_title_bar`, `apply(root)` that styles every ttk widget, and `MIDDLE`. Both big windows call `apply()`; change colours here once. |
| `scripts/stacklib/shapes.py` | `Canvas` (rounded rectangles, anti-aliased by signed distance), `flatten`, `grow`, `png`, `mix`, `rgb`. Pure Python. |
| `scripts/tray.py` | The tray window (Overview, Usage, Settings tabs), the pystray icon, the `ui_queue` and its drain. |
| `scripts/installer.py` | The installer, DPI awareness, the three-step page layout. |
| `scripts/stacklib/dictation/overlay.py` | Voice typing's floating mic, pencil and speaker buttons and their bubble. No window there takes the focus, so the caret and selection stay in the app being used. |
| `scripts/stacklib/dictation/winsys.py` | The `ctypes` layer: clipboard, `AttachThreadInput`, `GetGUIThreadInfo`. |
| `tests/test_theme.py` | Pictures draw at 1.0, 1.5 and 2.0 scale; stretched pictures are fast; badge text contrast is 4.5:1 or more. |

**Style names.** `CardBox.TFrame` is a card (rounded, outlined) on the page; `Card.TFrame` is the plain surface
inside it. `Pill.TFrame` is a chip. `Badge.Good`, `Badge.Warn`, `Badge.Bad` and `Badge.Off` with `.TLabel` are tinted
state badges (Running, Stopped, Starting, Not installed). `Switch.TCheckbutton` is an on/off switch, and
`Page.TCheckbutton` and `Page.Switch.TCheckbutton` are the same on the page background. `Seg.TRadiobutton` is one
segment of a segmented control. `Accent.TButton` is the one primary action on a page; `Danger.TButton` is outlined
in the danger colour. `Page.Vertical.TScrollbar` is a scrollbar on the page background.

**Checking a window's look without showing it.** Keep the window on-screen but invisible: `attributes("-alpha", 0.0)`,
`lower()` it under every other window, then call `PrintWindow(hwnd, dc, 2)` (flag PW_RENDERFULLCONTENT) on
`int(win.wm_frame(), 16)`. State.md reports renders with services stubbed; how each was captured is not always
recorded. Tests build windows withdrawn, which get no `<Configure>` events, so sizes must also be set at idle time.

**What was left out, and why.** No Pillow, because every extra compiled package is another file Smart App Control may
refuse. No image element for progress bars (they hung Tk). No Tk clipboard calls (they crashed).

## What we found

- 2026-10-25: pystray on Windows needs icon updates serialised; two threads swapping the icon fail with WinError 1402
  ([lessons](../../memory/lessons.md)).
- 2026-11-01: ttk's clam draws a border only for solid or raised relief, a custom layout without `X.focus` hides
  keyboard focus, and the wheel over a combobox must scroll its parent. A refused localhost connection takes about 2 s,
  so status checks run in parallel (lessons; tray fixes in [state.md](../../memory/state.md) under item 13).
- 2026-11-07: Tk 9.0's `clipboard_clear` crashes Python 3.14.7; use the Win32 clipboard. A window left as clipboard
  owner can stall other programs (lessons). A Tk menu that calls a missing method fails only on click, so an `ast`
  test checks method names (lessons). Tk paints nothing off-screen; the alpha 0 and PrintWindow method works
  (lessons).
- 2026-11-08: a popup menu from a background app needs a 1-pixel front window and `AttachThreadInput` (lessons).
- 2026-11-09: the agent session's screen is 1024 x 768, and one more table column made the installer's features table
  too wide; compare the window's requested width with 1024 after adding to a table (lessons; state.md item 42).
- 2026-12-02: the modern rounded look (state.md item 44). Image elements with partial alpha and a small middle took
  minutes to draw one card; flattening edges and a 64-pixel middle fixed it. Image-element progress bars loop forever.
  A box that capped its height from the page height fed back through `<Configure>`; a withdrawn window needs sizing at
  idle (lessons).
- 2026-12-02: the installer's progress page could not scroll on a 1080-pixel screen; the step list now scrolls in a
  capped box (state.md item 44).

## Open questions

- 150% display scaling: the pictures take a scale factor and tests draw at 1.5 and 2.0, but the look on a real scaled
  screen was not checked (state.md item 44).
- The tray declares no DPI awareness; the installer does (state.md item 13). Whether to add it to the tray is open.
- Keyboard focus rings: the states are mapped but were not looked at by eye (state.md item 44).
- Linux and macOS: not checked for the theme, the wheel bindings or pystray (state.md items 13 and 44).
- The live tray runs the installed app's code, so the new look appears only after `install.cmd` is rerun and the tray
  restarts (state.md item 44).
- A selected row's look when rows carry red or grey text on the accent fill was not verified (state.md item 13).

## Sources and further reading

| Source | What it gives |
|---|---|
| `memory/lessons.md`, entries of 2026-10-25, 2026-11-01, 2026-11-07, 2026-11-08, 2026-11-09, 2026-12-02 | The bugs and fixes listed above |
| `memory/state.md` items 13, 37, 42 and 44 | Tray and installer look, what was verified and what was not |
| `scripts/stacklib/theme.py`, `scripts/stacklib/shapes.py`, `tests/test_theme.py` | The code and the checks |
| `docs/design/DECISIONS.md` (the installer table entry that mentions the 1024-pixel screen) | Why the Fit column holds marks only |
| [ux-rules references](../../.claude/skills/ux-rules/references/README.md) | The UX rule catalog the windows follow |
| [Python `tkinter.ttk`](https://docs.python.org/3/library/tkinter.ttk.html) | The ttk API as Python exposes it |
| [Tcl/Tk `ttk::style`](https://www.tcl-lang.org/man/tcl9.0/TkCmd/ttk_style.html) | Layouts, elements, `configure` and `map` |

## Changes

- 2026-12-05: first version.

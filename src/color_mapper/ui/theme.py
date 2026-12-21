"""theme.py - every color and size of the editor, and the Qt stylesheet.

How Qt styling works
--------------------
Qt widgets can be styled with a *Qt Style Sheet* (QSS), a dialect of CSS::

    QPushButton[pill="true"] { background: #202020; border-radius: 15px; }
    QPushButton[pill="true"]:hover { background: #d9d9d9; }

``[pill="true"]`` matches widgets whose *dynamic property* ``pill`` is true
(set in Python with ``button.setProperty("pill", True)``). That's how one
stylesheet tells a menu pill from a tab from a channel card without a
subclass for each.

Instead of a hand-written .qss file, :func:`build_stylesheet` generates the
stylesheet from a :class:`Palette` (the colors) and a :class:`Metrics` (the
sizes). Changing a preference (theme, font size, UI size) just builds a new
stylesheet and applies it to the whole app: every widget restyles itself.

The design
----------
Taken from the Figma concept: rounded cards, fully rounded "pill" buttons, soft
drop shadows, Roboto Bold for text and Reem Kufi Bold for the big channel
letters. Rule from docs/UI_REDESIGN.md: every button is *dark* normally and
turns *light* when hovered, pressed or switched on. That holds in both themes;
the light theme ("clean white") differs in its window and card colors.

Sizes below are the Figma sizes scaled by about 0.6 (the design is drawn
for a 1940 px wide window), rounded to friendly numbers. ``Metrics.ui_scale``
then scales everything for the user's "UI size" preference.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..palette import color_code

FONT_UI = "Roboto"         # bundled in ui/fonts, loaded by app.load_fonts()
FONT_LETTER = "Reem Kufi"


@dataclass(frozen=True)
class Palette:
    """The colors of one theme. ``frozen=True`` makes it read-only.

    Colors are named by *role* ("button", "card"), not by look ("dark"),
    because the same role is dark in one theme and light in the other.
    Each background has its text color next to it.
    """
    window: str          # window and dialog background
    text: str            # text directly on the window, the panel or the status bar
    panel: str           # the channel container and the status bar
    # channel cards
    card: str
    card_text: str
    inset: str           # pills and the swatch tray inside a card
    muted: str           # disabled text
    # the selected channel card
    sel_card: str
    sel_text: str
    sel_pill: str
    sel_muted: str
    # buttons, menus and tabs: normal, and "active" = hovered, pressed or on
    button: str
    button_text: str
    button_hi: str       # a button that's off but hovered (tabs), or disabled
    active: str
    active_text: str
    # small pills inside a card, when hovered
    pill_hover: str
    pill_hover_text: str
    # the rest
    mid: str             # lit slider tracks, the divider between views
    track: str           # slider tracks otherwise
    scroll: str          # scrollbar handles
    viewport: str        # behind the image (dark in both themes, on purpose:
    checker_a: str       # textures are always judged against the same backdrop)
    checker_b: str
    hint: str            # text on the empty viewport
    accent: str          # marks selected swatches
    shadow: str          # drop-shadow color, #AARRGGBB


LIGHT = Palette(
    window="#f1f3f5", text="#23272b", panel="#e3e7eb",
    card="#ffffff", card_text="#23272b", inset="#eef1f4", muted="#99a2ab",
    sel_card="#23272b", sel_text="#f1f3f5", sel_pill="#3a4046", sel_muted="#8a939c",
    button="#23272b", button_text="#f1f3f5", button_hi="#3a4046",
    active="#ffffff", active_text="#23272b",
    pill_hover="#23272b", pill_hover_text="#f1f3f5",
    mid="#b9c2ca", track="#59626b", scroll="#b3bcc5",
    viewport="#2a2d30", checker_a="#3a3e42", checker_b="#2f3337", hint="#9aa3ab",
    accent="#12a5bd", shadow="#30000000",
)

DARK = Palette(
    window="#3a3a3a", text="#d9d9d9", panel="#2b2b2b",
    card="#161616", card_text="#d9d9d9", inset="#242424", muted="#8a8a8a",
    sel_card="#d9d9d9", sel_text="#161616", sel_pill="#a4a4a4", sel_muted="#6c6c6c",
    button="#161616", button_text="#d9d9d9", button_hi="#242424",
    active="#d9d9d9", active_text="#161616",
    pill_hover="#d9d9d9", pill_hover_text="#161616",
    mid="#4a4a4a", track="#4a4a4a", scroll="#5a5a5a",
    viewport="#1e1e1e", checker_a="#2c2c2c", checker_b="#242424", hint="#8a8a8a",
    accent="#3ad0e0", shadow="#80000000",
)

THEMES = {"light": LIGHT, "dark": DARK}


@dataclass(frozen=True)
class Metrics:
    """Sizes in pixels at 100% (before scaling) and the two user scales.

    ``px(n)`` scales a size by the UI-size preference; ``pt(n)`` scales a
    font size by both preferences (bigger UI also means bigger text).
    """
    ui_scale: float = 1.0
    font_scale: float = 1.0

    def px(self, n: float) -> int:
        return max(1, round(n * self.ui_scale))

    def pt(self, n: float) -> int:
        """Font size in *pixels* (Qt's ``font-size: 13px``), never below 9."""
        return max(9, round(n * self.ui_scale * self.font_scale))

    # Named sizes (at 100%). Kept here so widgets and the stylesheet agree.
    # Anything holding text takes the larger of its design height and what the
    # text needs, so a big "text size" preference can't cut letters off.
    @property
    def pill_h(self) -> int:          # menu and option pills
        return max(self.px(30), round(self.pt(13) * 1.5))

    @property
    def field_h(self) -> int:         # text and number boxes
        return self.pill_h

    @property
    def small_pill_h(self) -> int:    # Merge / Split buttons on a channel card
        return max(self.px(26), round(self.pt(11) * 1.5))

    @property
    def tab_h(self) -> int:           # Original / Color Map / Reconstruction
        return max(self.px(40), round(self.pt(19) * 1.5))

    @property
    def title_h(self) -> int:         # the window's own title bar
        return max(self.px(52), self.pill_h + self.px(10))

    @property
    def status_h(self) -> int:        # status bar (at least)
        return max(self.px(36), round(self.pt(15) * 1.8), self.info_h + self.px(8))

    @property
    def info_h(self) -> int:          # the pills in the status bar
        return max(self.px(24), round(self.pt(13) * 1.5))

    # -- channel card: two columns above a swatch tray --
    @property
    def name_h(self) -> int:
        return max(self.px(41), round(self.pt(20) * 1.4))

    @property
    def coverage_h(self) -> int:
        return max(self.px(18), round(self.pt(11) * 1.5))

    @property
    def tray_h(self) -> int:
        return self.swatch + self.px(8)

    @property
    def card_pad(self) -> int:        # between a card's edge and its contents
        return self.px(9)

    @property
    def card_gap(self) -> int:        # between the pieces inside a card
        return self.px(5)

    @property
    def card_radius(self) -> int:
        return self.px(26)

    @property
    def swatch(self) -> int:          # one round color in a swatch tray
        return self.px(30)

    @property
    def badge(self) -> int:           # the round channel-letter badge
        return self.px(31)

    @property
    def _text_room(self) -> float:
        """Extra width for cards whose text is large compared to the UI: a big
        "text size", or a small "UI size" (text never goes below 9 px)."""
        ratio = self.pt(11) / (11 * self.ui_scale)
        return max(1.0, 1 + 0.75 * (ratio - 1))

    @property
    def card_w(self) -> int:          # channel card (at least: it can stretch)
        return self.px(288 * self._text_room)

    @property
    def card_h(self) -> int:
        """Added up from the parts, so a card always fits its contents."""
        left = self.name_h + self.card_gap + self.coverage_h
        right = 2 * self.small_pill_h + self.card_gap
        return 2 * self.card_pad + max(left, right) + self.card_gap + self.tray_h

    @property
    def hex_w(self) -> int:           # hex card, right of the channel card
        return self.px(116 * self._text_room)

    @property
    def gap(self) -> int:
        return self.px(12)

    # -- slider --
    # Qt draws a square handle as soon as its radius is more than half its
    # width or height. Rounding each size by itself does that at most UI
    # sizes, so both are made even, and the rest is worked out from them.
    @property
    def slider_handle(self) -> int:
        return 2 * max(4, round(8 * self.ui_scale))

    @property
    def slider_groove(self) -> int:
        return 2 * max(1, round(4 * self.ui_scale))


# The theme in use. Dialogs and menus are created on the fly all over the app;
# they read it here instead of having it passed through every call.
_current: tuple[Palette, Metrics] = (DARK, Metrics())
_code_style = "hex"


def current() -> tuple[Palette, Metrics]:
    """The palette and sizes in use right now."""
    return _current


def set_current(pal: Palette, m: Metrics, code_style: str = "hex") -> None:
    global _current, _code_style
    _current, _code_style = (pal, m), code_style


def code(rgb, alpha: int = 255) -> str:
    """A color code the way the user wants to see (and copy) it."""
    return color_code(rgb, alpha, _code_style)


@dataclass(frozen=True)
class ScrollSizes:
    """The scrollbars' widths and corner radii, in pixels, at one UI size.

    Qt draws *square* corners when a radius is more than half of what it
    rounds, so each radius here is half the real width, rounded down. Scaling
    a radius on its own doesn't work: at 120%, ``px(4)`` is 5 but the handle
    of the track is only 9 pixels wide.
    """
    bar: int            # the hover scrollbars: vertical width, ...
    bar_radius: int
    flat: int           # ... and horizontal height
    flat_radius: int
    track: int          # the color window's bar, the gap included
    gap: int            # between the list and the track
    track_radius: int
    handle_margin: int  # around the handle, inside the track
    handle: int         # the handle's real width
    handle_radius: int


def scroll_sizes(m: Metrics) -> ScrollSizes:
    bar, flat = m.px(8), m.px(6)
    track, gap, margin = m.px(20), m.px(6), m.px(3)
    handle = max(2, track - gap - 2 * margin)
    return ScrollSizes(bar=bar, bar_radius=bar // 2, flat=flat, flat_radius=flat // 2,
                       track=track, gap=gap, track_radius=(track - gap) // 2,
                       handle_margin=margin, handle=handle, handle_radius=handle // 2)


def build_stylesheet(p: Palette, m: Metrics) -> str:
    """The whole app's QSS for palette ``p`` at sizes ``m``.

    Selectors used (set as dynamic properties by widgets.py):
      ``pill``      rounded buttons: "dark" (normal), "small" (in cards), "flat" (title bar),
                    "group" (a label with its control), "info" (status bar)
      ``tab``       the viewport's toggle tabs
      ``card``      rounded frames: "dark" (normal), "selected", "dialog", and the
                    pills inside a card: "name", "coverage", "tray"
      ``role``      text labels: "title", "small", "status", "letter", "hex", "hint"
    """
    r_pill = m.pill_h // 2
    r_small = m.small_pill_h // 2
    s = scroll_sizes(m)
    return f"""
    * {{
        font-family: "{FONT_UI}";
        font-weight: 700;
        font-size: {m.pt(13)}px;
    }}
    QMainWindow, #CentralWidget {{ background: {p.window}; }}
    QToolTip {{
        background: {p.button}; color: {p.button_text};
        border: 1px solid {p.mid}; border-radius: {m.px(10)}px;   /* (see widgets.RoundToolTips) */
        padding: {m.px(1)}px {m.px(5)}px;     /* (Qt adds the 5 once more on every side) */
    }}

    /* ---- pills: one look normally, the "active" one when hovered, pressed or on ---- */
    QPushButton[pill="dark"], QToolButton[pill="dark"] {{
        background: {p.button}; color: {p.button_text};
        border: none; border-radius: {r_pill}px;
        min-height: {m.pill_h}px; max-height: {m.pill_h}px;
        padding: 0 {m.px(16)}px;
    }}
    QPushButton[pill="dark"]:hover, QPushButton[pill="dark"]:checked,
    QPushButton[pill="dark"]:pressed, QToolButton[pill="dark"]:hover,
    QToolButton[pill="dark"]:pressed {{
        background: {p.active}; color: {p.active_text};
    }}
    QPushButton[pill="dark"]:disabled {{ background: {p.button_hi}; color: {p.muted}; }}
    QPushButton[pill="dark"]::menu-indicator,
    QToolButton[pill="dark"]::menu-indicator {{ image: none; width: 0; }}

    /* ---- title bar: menus are plain text until hovered or open ---- */
    QFrame[bar="title"] {{ background: {p.window}; }}
    QPushButton[pill="flat"], QToolButton[pill="flat"] {{
        background: transparent; color: {p.text};
        border: none; border-radius: {r_pill}px;
        min-height: {m.pill_h}px; max-height: {m.pill_h}px;
        padding: 0 {m.px(13)}px; font-size: {m.pt(14)}px;
    }}
    QPushButton[pill="flat"]:hover, QPushButton[pill="flat"]:pressed,
    QToolButton[pill="flat"]:hover, QToolButton[pill="flat"]:pressed,
    QPushButton[pill="flat"][attention="true"] {{
        background: {p.button}; color: {p.button_text};
    }}
    QToolButton[pill="flat"]::menu-indicator {{ image: none; width: 0; }}

    /* small pills inside channel cards */
    QPushButton[pill="small"] {{
        background: {p.inset}; color: {p.card_text};
        border: none; border-radius: {r_small}px;
        min-height: {m.small_pill_h}px; max-height: {m.small_pill_h}px;
        padding: 0 {m.px(10)}px; font-size: {m.pt(11)}px;
    }}
    QPushButton[pill="small"]:hover, QPushButton[pill="small"]:pressed {{
        background: {p.pill_hover}; color: {p.pill_hover_text};
    }}
    QPushButton[pill="small"]:disabled {{ color: {p.muted}; }}
    QFrame[card="selected"] QPushButton[pill="small"] {{
        background: {p.sel_pill}; color: {p.sel_text};
    }}
    QFrame[card="selected"] QPushButton[pill="small"]:hover:enabled {{
        background: {p.sel_text}; color: {p.sel_card};
    }}
    QFrame[card="selected"] QPushButton[pill="small"]:disabled {{ color: {p.sel_muted}; }}
    QPushButton[pill="small"]::menu-indicator {{ image: none; width: 0; }}

    /* a pill that groups a label with its control (stepper, slider). "hot" is
       set by widgets.PillGroup while the mouse is over it: Qt can't style the
       label and slider inside by the pill's own :hover. */
    QFrame[pill="group"] {{
        background: {p.button}; border-radius: {r_pill}px;
        min-height: {m.pill_h}px; max-height: {m.pill_h}px;
    }}
    QFrame[pill="group"][hot="true"] {{ background: {p.active}; }}
    QFrame[pill="group"] QLabel {{ color: {p.button_text}; background: transparent; }}
    QFrame[pill="group"][hot="true"] QLabel {{ color: {p.active_text}; }}
    QFrame[pill="group"] QLabel:disabled {{ color: {p.muted}; }}
    QFrame[pill="group"]:disabled {{ background: {p.button_hi}; }}
    QFrame[pill="group"] QToolButton {{
        background: transparent; color: {p.button_text}; border: none;
        border-radius: {m.px(10)}px; min-width: {m.px(20)}px; max-width: {m.px(20)}px;
        min-height: {m.px(20)}px; max-height: {m.px(20)}px; font-size: {m.pt(15)}px;
    }}
    QFrame[pill="group"][hot="true"] QToolButton {{ color: {p.active_text}; }}
    QFrame[pill="group"][hot="true"] QToolButton:hover {{ background: {p.button}; color: {p.button_text}; }}
    QFrame[pill="group"] QToolButton:disabled,
    QFrame[pill="group"][hot="true"] QToolButton:disabled {{
        background: transparent; color: {p.muted};
    }}

    /* status bar: something to read, not to click, so it never lights up */
    QLabel[pill="info"] {{
        background: {p.window}; color: {p.text}; border-radius: {m.info_h // 2}px;
        min-height: {m.info_h}px; max-height: {m.info_h}px; padding: 0 {m.px(11)}px;
    }}

    /* ---- slider: track with a round handle ---- */
    QSlider {{ min-height: {m.slider_handle + 4}px; background: transparent; }}
    QSlider::groove:horizontal {{
        background: {p.track}; height: {m.slider_groove}px; border-radius: {m.slider_groove // 2}px;
    }}
    QSlider::handle:horizontal {{
        background: {p.button_text}; width: {m.slider_handle}px; height: {m.slider_handle}px;
        margin: -{(m.slider_handle - m.slider_groove) // 2}px 0; border-radius: {m.slider_handle // 2}px;
    }}
    QFrame[hot="true"] QSlider::groove:horizontal {{ background: {p.mid}; }}
    QFrame[hot="true"] QSlider::handle:horizontal {{ background: {p.button}; }}
    QFrame[hot="true"] QSlider::handle:horizontal:hover {{ background: {p.button_hi}; }}
    QSlider::handle:horizontal:disabled {{ background: {p.muted}; }}

    /* ---- viewport tabs: rounded on top only ---- */
    QPushButton[tab="true"] {{
        background: {p.button}; color: {p.button_text}; border: none;
        border-top-left-radius: {m.px(22)}px; border-top-right-radius: {m.px(22)}px;
        min-height: {m.tab_h}px; max-height: {m.tab_h}px;
        padding: 0 {m.px(16)}px; font-size: {m.pt(19)}px;
    }}
    /* when they'd be wider than the views (toolbar.HeadRow) */
    QPushButton[tab="true"][narrow="true"] {{ padding: 0 {m.px(9)}px; font-size: {m.pt(14)}px; }}
    QPushButton[tab="true"]:checked {{ background: {p.active}; color: {p.active_text}; }}
    QPushButton[tab="true"]:hover:!checked {{ background: {p.button_hi}; }}

    /* ---- text ---- */
    QLabel {{ color: {p.text}; background: transparent; }}
    QLabel[role="title"] {{ font-size: {m.pt(20)}px; }}
    QLabel[role="small"] {{ font-size: {m.pt(11)}px; }}
    QLabel[role="hex"] {{ font-size: {m.pt(20)}px; }}
    QLabel[role="letter"] {{ font-family: "{FONT_LETTER}"; font-size: {m.pt(22)}px; }}
    QLabel[role="status"] {{ font-size: {m.pt(15)}px; }}
    QLabel[role="dialog-title"] {{ font-size: {m.pt(16)}px; }}
    QLabel[role="hint"] {{ color: {p.hint}; font-size: {m.pt(16)}px; }}

    /* ---- cards ---- */
    QFrame[card="dark"] {{ border-radius: {m.card_radius}px; background: {p.card}; }}
    QFrame[card="selected"] {{ border-radius: {m.card_radius}px; background: {p.sel_card}; }}
    QFrame[card="dark"] QLabel {{ color: {p.card_text}; }}
    QFrame[card="selected"] QLabel {{ color: {p.sel_text}; }}
    /* Pills inside a card. Qt draws square corners when a radius is more
       than half the height, so each radius comes from its own height. */
    QFrame[card="name"], QFrame[card="coverage"], QFrame[card="tray"] {{
        background: {p.inset};
    }}
    QFrame[card="name"] {{ border-radius: {m.name_h // 2}px; }}
    QFrame[card="coverage"] {{ border-radius: {m.coverage_h // 2}px; }}
    QFrame[card="tray"] {{ border-radius: {m.tray_h // 2}px; }}
    QFrame[card="selected"] QFrame[card="name"], QFrame[card="selected"] QFrame[card="coverage"],
    QFrame[card="selected"] QFrame[card="tray"] {{ background: {p.sel_pill}; }}
    /* shows only in the gap between views, as the divider line */
    QFrame[card="views"] {{ background: {p.mid}; }}
    QFrame[bar="status"] {{ background: {p.panel}; }}

    /* ---- scroll areas and scrollbars: thin rounded bars ---- */
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    /* Every radius comes from scroll_sizes: more than half the width and
       Qt draws square corners instead. */
    QScrollBar:vertical {{
        background: transparent; width: {s.bar}px; margin: {m.card_radius}px 0;
    }}
    QScrollBar:horizontal {{
        background: transparent; height: {s.flat}px; margin: 0 {m.px(12)}px;
    }}
    QScrollBar::handle {{ background: {p.scroll}; border-radius: {s.flat_radius}px; }}
    QScrollBar::handle:vertical {{ min-height: {m.px(40)}px; border-radius: {s.bar_radius}px; }}
    QScrollBar::handle:horizontal {{ min-width: {m.px(30)}px; }}
    /* widgets.show_bar_on_hover: invisible until the mouse is over the area */
    QScrollBar[shown="false"]::handle {{ background: transparent; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    /* track="on": a rounded track in the panel color, a gap away from the
       list, with the handle always showing in it (the color window). The
       width includes the gap: at 100% the track is 14 px wide. */
    QScrollBar[track="on"]:vertical {{
        background: {p.panel}; width: {s.track}px; margin: 0 0 0 {s.gap}px;
        border-radius: {s.track_radius}px;
    }}
    QScrollBar[track="on"]::handle:vertical {{
        background: {p.scroll}; margin: {s.handle_margin}px; border-radius: {s.handle_radius}px;
    }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* ---- menus: widgets.RoundMenu makes the window itself see-through, so
       these rounded corners really show ---- */
    QMenu {{
        background: {p.button}; color: {p.button_text}; border: none;
        border-radius: {m.px(16)}px; padding: {m.px(7)}px;
        icon-size: {m.px(22)}px;
    }}
    QMenu::item {{
        padding: {m.px(6)}px {m.px(18)}px; border-radius: {(m.pt(13) + m.px(12)) // 2}px;
    }}
    QMenu::icon {{ padding-left: {m.px(9)}px; }}
    QMenu::item:selected {{ background: {p.active}; color: {p.active_text}; }}
    QMenu::item:disabled {{ color: {p.muted}; background: transparent; }}
    QMenu::separator {{ height: 1px; background: {p.button_hi}; margin: {m.px(4)}px {m.px(8)}px; }}

    /* ---- input fields ---- */
    QSpinBox, QLineEdit {{
        background: {p.card}; color: {p.card_text}; border: none;
        border-radius: {m.field_h // 2}px; padding: 0 {m.px(12)}px;
        min-height: {m.field_h}px; max-height: {m.field_h}px;
        selection-background-color: {p.accent};
    }}
    QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}
    /* inside a group pill the box is see-through */
    QFrame[pill="group"] QSpinBox {{
        background: transparent; color: {p.button_text}; padding: 0; min-width: {m.px(34)}px;
        min-height: {m.px(20)}px; max-height: {m.px(20)}px;
    }}
    QProgressBar {{
        background: {p.mid}; border: none; border-radius: {m.px(6)}px;
        min-height: {m.px(12)}px; max-height: {m.px(12)}px;
    }}
    QProgressBar::chunk {{ background: {p.accent}; border-radius: {m.px(6)}px; }}
    QCheckBox {{ color: {p.text}; spacing: {m.px(10)}px; }}
    QCheckBox:disabled {{ color: {p.muted}; }}
    """

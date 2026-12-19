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
Taken from the Figma concept: a light grey window, dark rounded cards, fully
rounded "pill" buttons, soft drop shadows, Roboto Bold for text and Reem
Kufi Bold for the big channel letters. Rule from docs/UI_REDESIGN.md: every
interactive element is *dark* normally and turns *light* when hovered,
pressed, selected or switched on.

Sizes below are the Figma sizes scaled by about 0.6 (the design is drawn
for a 1940 px wide window), rounded to friendly numbers. ``Metrics.ui_scale``
then scales everything for the user's "UI size" preference.
"""

from __future__ import annotations

from dataclasses import dataclass

FONT_UI = "Roboto"         # bundled in ui/fonts, loaded by app.load_fonts()
FONT_LETTER = "Reem Kufi"


@dataclass(frozen=True)
class Palette:
    """The colors of one theme. ``frozen=True`` makes it read-only."""
    window: str          # window background
    panel: str           # containers on the window: sidebar, viewport, status bar
    card: str            # dark cards and dark (normal-state) buttons
    inset: str           # slightly lighter areas inside cards
    mid: str             # trays, slider tracks, scrollbars
    light: str           # light (hover / on / selected) elements
    text_on_dark: str    # text on card / button colors
    text_on_light: str   # text on light elements
    text_muted: str      # text on the selected (light) card
    viewport: str        # behind the image
    checker_a: str       # transparency checkerboard
    checker_b: str
    accent: str          # selection outline in the viewport, focus rings
    shadow: str          # drop-shadow color, #AARRGGBB
    scroll: str          # scrollbar handles (they sit on ``panel``)
    select_pill: str = "#a4a4a4"   # pills on the selected (light) card
    select_off: str = "#6c6c6c"    # disabled text on those pills


LIGHT = Palette(
    window="#d9d9d9", panel="#a4a4a4", card="#202020", inset="#303030", mid="#a4a4a4",
    light="#d9d9d9", text_on_dark="#d9d9d9", text_on_light="#202020",
    text_muted="#8a8a8a", viewport="#2a2a2a", checker_a="#3a3a3a",
    checker_b="#2e2e2e", accent="#3ad0e0", shadow="#40000000",
    scroll="#d9d9d9",
)

# Dark theme: the window goes dark and the cards a bit darker still, so the
# same "dark = normal, light = active" rule keeps working.
DARK = Palette(
    window="#3a3a3a", panel="#2b2b2b", card="#161616", inset="#242424", mid="#4a4a4a",
    light="#d9d9d9", text_on_dark="#d9d9d9", text_on_light="#161616",
    text_muted="#8a8a8a", viewport="#1e1e1e", checker_a="#2c2c2c",
    checker_b="#242424", accent="#3ad0e0", shadow="#80000000",
    scroll="#5a5a5a",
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
        return max(self.px(36), round(self.pt(15) * 1.8))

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


def build_stylesheet(p: Palette, m: Metrics) -> str:
    """The whole app's QSS for palette ``p`` at sizes ``m``.

    Selectors used (set as dynamic properties by widgets.py):
      ``pill``      rounded buttons: "dark" (normal), "small" (in cards), "flat" (title bar)
      ``tab``       the viewport's toggle tabs
      ``card``      rounded frames: "dark", "selected", "panel", and the
                    pills inside a card: "name", "coverage", "tray"
      ``role``      text labels: "title", "small", "status", "letter", "hex"
    """
    r_pill = m.pill_h // 2
    r_small = m.small_pill_h // 2
    return f"""
    * {{
        font-family: "{FONT_UI}";
        font-weight: 700;
        font-size: {m.pt(13)}px;
    }}
    QMainWindow, QDialog, #CentralWidget {{
        background: {p.window};
    }}
    QToolTip {{
        background: {p.card}; color: {p.text_on_dark};
        border: none; padding: {m.px(4)}px {m.px(8)}px; border-radius: {m.px(8)}px;
    }}

    /* ---- pills: dark normally, light when hovered, pressed or on ---- */
    QPushButton[pill="dark"], QToolButton[pill="dark"] {{
        background: {p.card}; color: {p.text_on_dark};
        border: none; border-radius: {r_pill}px;
        min-height: {m.pill_h}px; max-height: {m.pill_h}px;
        padding: 0 {m.px(16)}px;
    }}
    QPushButton[pill="dark"]:hover, QPushButton[pill="dark"]:checked,
    QPushButton[pill="dark"]:pressed, QToolButton[pill="dark"]:hover,
    QToolButton[pill="dark"]:pressed {{
        background: {p.light}; color: {p.text_on_light};
    }}
    QPushButton[pill="dark"]:disabled {{
        background: {p.inset}; color: {p.text_muted};
    }}
    QPushButton[pill="dark"][attention="true"] {{
        background: {p.light}; color: {p.text_on_light};
    }}
    QToolButton[pill="dark"]::menu-indicator {{ image: none; width: 0; }}

    /* ---- title bar: menus are plain text until hovered or open ---- */
    QFrame[bar="title"] {{ background: {p.window}; }}
    QPushButton[pill="flat"], QToolButton[pill="flat"] {{
        background: transparent; color: {p.text_on_light};
        border: none; border-radius: {r_pill}px;
        min-height: {m.pill_h}px; max-height: {m.pill_h}px;
        padding: 0 {m.px(13)}px; font-size: {m.pt(14)}px;
    }}
    QMainWindow[theme="dark"] QPushButton[pill="flat"],
    QMainWindow[theme="dark"] QToolButton[pill="flat"] {{ color: {p.text_on_dark}; }}
    QMainWindow QPushButton[pill="flat"]:hover, QMainWindow QPushButton[pill="flat"]:pressed,
    QMainWindow QToolButton[pill="flat"]:hover, QMainWindow QToolButton[pill="flat"]:pressed,
    QMainWindow QPushButton[pill="flat"][attention="true"] {{
        background: {p.card}; color: {p.text_on_dark};
    }}
    QToolButton[pill="flat"]::menu-indicator {{ image: none; width: 0; }}

    /* small pills inside channel cards */
    QPushButton[pill="small"] {{
        background: {p.inset}; color: {p.text_on_dark};
        border: none; border-radius: {r_small}px;
        min-height: {m.small_pill_h}px; max-height: {m.small_pill_h}px;
        padding: 0 {m.px(10)}px; font-size: {m.pt(11)}px;
    }}
    QFrame[card="selected"] QPushButton[pill="small"] {{
        background: {p.select_pill}; color: {p.text_on_light};
    }}
    QFrame[card="selected"] QPushButton[pill="small"]:disabled {{ color: {p.select_off}; }}
    QFrame[card="selected"] QPushButton[pill="small"]:hover:enabled {{
        background: {p.card}; color: {p.text_on_dark};
    }}
    QPushButton[pill="small"]:hover, QPushButton[pill="small"]:pressed {{
        background: {p.light}; color: {p.text_on_light};
    }}
    QPushButton[pill="small"]:disabled {{ color: {p.text_muted}; }}
    QPushButton[pill="small"]::menu-indicator {{ image: none; width: 0; }}

    /* a light pill that groups a label with its control (stepper, slider) */
    QFrame[pill="group"] {{
        background: {p.light}; border-radius: {r_pill}px;
        min-height: {m.pill_h}px; max-height: {m.pill_h}px;
    }}
    QFrame[pill="group"] QLabel {{ color: {p.text_on_light}; background: transparent; }}
    QFrame[pill="group"] QToolButton {{
        background: {p.light}; color: {p.text_on_light}; border: none;
        border-radius: {m.px(10)}px; min-width: {m.px(20)}px; max-width: {m.px(20)}px;
        min-height: {m.px(20)}px; max-height: {m.px(20)}px; font-size: {m.pt(15)}px;
    }}
    QFrame[pill="group"] QToolButton:hover {{ background: {p.card}; color: {p.text_on_dark}; }}
    QFrame[pill="group"] QToolButton:disabled {{ color: {p.mid}; }}
    /* a number box inside a light pill: flat, no arrows (type or scroll) */
    QFrame[pill="group"] QSpinBox {{
        background: transparent; color: {p.text_on_light}; border: none;
        padding: 0; min-height: {m.px(20)}px; min-width: {m.px(34)}px;
    }}
    QFrame[pill="group"] QSpinBox::up-button, QFrame[pill="group"] QSpinBox::down-button {{
        width: 0; border: none;
    }}

    /* ---- slider: grey track, round light handle ---- */
    QSlider::groove:horizontal {{
        background: {p.mid}; height: {m.px(8)}px; border-radius: {m.px(4)}px;
    }}
    QSlider::handle:horizontal {{
        background: {p.card}; width: {m.px(16)}px; height: {m.px(16)}px;
        margin: -{m.px(4)}px 0; border-radius: {m.px(8)}px;
    }}
    QSlider::handle:horizontal:hover {{ background: {p.inset}; }}

    /* ---- viewport tabs: rounded on top only ---- */
    QPushButton[tab="true"] {{
        background: {p.card}; color: {p.text_on_dark}; border: none;
        border-top-left-radius: {m.px(22)}px; border-top-right-radius: {m.px(22)}px;
        min-height: {m.tab_h}px; max-height: {m.tab_h}px;
        padding: 0 {m.px(16)}px; font-size: {m.pt(19)}px;
    }}
    QPushButton[tab="true"]:checked {{ background: {p.light}; color: {p.text_on_light}; }}
    QPushButton[tab="true"]:hover:!checked {{ background: {p.inset}; }}

    /* ---- cards ---- */
    QFrame[card="dark"] {{
        border-radius: {m.card_radius}px; background: {p.card};
    }}
    QFrame[card="selected"] {{
        border-radius: {m.card_radius}px; background: {p.light};
    }}
    /* Pills inside a card. Qt draws square corners when a radius is more
       than half the height, so each radius comes from its own height. */
    QFrame[card="name"], QFrame[card="coverage"], QFrame[card="tray"] {{
        background: {p.inset};
    }}
    QFrame[card="name"] {{ border-radius: {m.name_h // 2}px; }}
    QFrame[card="coverage"] {{ border-radius: {m.coverage_h // 2}px; }}
    QFrame[card="tray"] {{ border-radius: {m.tray_h // 2}px; }}
    QFrame[card="selected"] QFrame[card="name"], QFrame[card="selected"] QFrame[card="coverage"],
    QFrame[card="selected"] QFrame[card="tray"] {{ background: {p.select_pill}; }}
    /* containers on the window: the sidebar and the viewport's surround */
    QFrame[card="panel"] {{ background: {p.panel}; border-radius: {m.card_radius}px; }}
    /* shows only in the gap between views, as the divider line */
    QFrame[card="views"] {{ background: {p.mid}; }}
    QFrame[bar="status"] {{ background: {p.panel}; }}

    /* ---- text ---- */
    QLabel {{ color: {p.text_on_dark}; background: transparent; }}
    QLabel[role="title"] {{ font-size: {m.pt(20)}px; }}
    QLabel[role="small"] {{ font-size: {m.pt(11)}px; }}
    QLabel[role="hex"] {{ font-size: {m.pt(20)}px; }}
    QLabel[role="letter"] {{ font-family: "{FONT_LETTER}"; font-size: {m.pt(22)}px; }}
    QFrame[card="selected"] QLabel {{ color: {p.text_on_light}; }}
    QLabel[role="status"] {{ color: {p.text_on_light}; font-size: {m.pt(15)}px; }}
    QLabel[role="hint"] {{ color: {p.mid}; font-size: {m.pt(16)}px; }}
    QMainWindow[theme="dark"] QLabel[role="status"] {{ color: {p.text_on_dark}; }}

    /* ---- scroll areas and scrollbars: thin rounded grey bars ---- */
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical {{
        background: transparent; width: {m.px(8)}px; margin: {m.card_radius}px 0;
    }}
    QScrollBar:horizontal {{
        background: transparent; height: {m.px(6)}px; margin: 0 {m.px(12)}px;
    }}
    QScrollBar::handle {{ background: {p.scroll}; border-radius: {m.px(3)}px; }}
    QScrollBar::handle:vertical {{ min-height: {m.px(40)}px; border-radius: {m.px(4)}px; }}
    QScrollBar::handle:horizontal {{ min-width: {m.px(30)}px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* ---- menus (File / Edit / Help, Merge Channel, swatch menu) ---- */
    QMenu {{
        background: {p.card}; color: {p.text_on_dark}; border: none;
        border-radius: {m.px(12)}px; padding: {m.px(6)}px;
    }}
    QMenu::item {{ padding: {m.px(6)}px {m.px(18)}px; border-radius: {m.px(8)}px; }}
    QMenu::item:selected {{ background: {p.light}; color: {p.text_on_light}; }}
    QMenu::item:disabled {{ color: {p.text_muted}; }}
    QMenu::separator {{ height: 1px; background: {p.inset}; margin: {m.px(4)}px {m.px(8)}px; }}

    /* ---- dialogs ---- */
    QDialog QLabel {{ color: {p.text_on_light}; }}
    QMainWindow[theme="dark"] QDialog QLabel, QDialog[theme="dark"] QLabel {{ color: {p.text_on_dark}; }}
    QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{
        background: {p.card}; color: {p.text_on_dark}; border: none;
        border-radius: {m.px(10)}px; padding: {m.px(4)}px {m.px(10)}px;
        min-height: {m.px(26)}px;
    }}
    QComboBox QAbstractItemView {{
        background: {p.card}; color: {p.text_on_dark};
        selection-background-color: {p.light}; selection-color: {p.text_on_light};
    }}
    QProgressBar {{
        background: {p.mid}; border: none; border-radius: {m.px(6)}px;
        height: {m.px(12)}px; text-align: center; color: {p.text_on_light};
    }}
    QProgressBar::chunk {{ background: {p.card}; border-radius: {m.px(6)}px; }}
    QCheckBox {{ color: {p.text_on_light}; spacing: {m.px(8)}px; }}
    QDialog[theme="dark"] QCheckBox {{ color: {p.text_on_dark}; }}
    """

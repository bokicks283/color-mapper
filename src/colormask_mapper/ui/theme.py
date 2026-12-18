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
    tab_on: str = "#f5f5f5"   # a switched-on tab: must stand out from the window


LIGHT = Palette(
    window="#d9d9d9", card="#202020", inset="#303030", mid="#a4a4a4",
    light="#d9d9d9", text_on_dark="#d9d9d9", text_on_light="#202020",
    text_muted="#8a8a8a", viewport="#2a2a2a", checker_a="#3a3a3a",
    checker_b="#2e2e2e", accent="#3ad0e0", shadow="#40000000",
)

# Dark theme: the window goes dark and the cards a bit darker still, so the
# same "dark = normal, light = active" rule keeps working.
DARK = Palette(
    window="#2b2b2b", card="#161616", inset="#242424", mid="#4a4a4a",
    light="#d9d9d9", text_on_dark="#d9d9d9", text_on_light="#161616",
    text_muted="#8a8a8a", viewport="#1e1e1e", checker_a="#2c2c2c",
    checker_b="#242424", accent="#3ad0e0", shadow="#80000000", tab_on="#d9d9d9",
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
    @property
    def pill_h(self) -> int:          # menu and option pills
        return self.px(30)

    @property
    def small_pill_h(self) -> int:    # Merge / Split buttons on a channel card
        return self.px(26)

    @property
    def tab_h(self) -> int:           # Original / Color Map / Reconstruction
        return self.px(40)

    @property
    def card_radius(self) -> int:
        return self.px(26)

    @property
    def swatch(self) -> int:          # one round color in a swatch tray
        return self.px(30)

    @property
    def badge(self) -> int:           # the round channel-letter badge
        return self.px(32)

    @property
    def card_w(self) -> int:          # channel card
        return self.px(288)

    @property
    def card_h(self) -> int:
        return self.px(118)

    @property
    def hex_w(self) -> int:           # hex card, right of the channel card
        return self.px(116)

    @property
    def gap(self) -> int:
        return self.px(12)


def build_stylesheet(p: Palette, m: Metrics) -> str:
    """The whole app's QSS for palette ``p`` at sizes ``m``.

    Selectors used (set as dynamic properties by widgets.py):
      ``pill``      rounded buttons: "dark" (normal) or "flat"
      ``tab``       the viewport's toggle tabs
      ``card``      rounded frames: "dark", "inset", "mid", "selected"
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

    /* small pills inside channel cards */
    QPushButton[pill="small"] {{
        background: {p.inset}; color: {p.text_on_dark};
        border: none; border-radius: {r_small}px;
        min-height: {m.small_pill_h}px; max-height: {m.small_pill_h}px;
        padding: 0 {m.px(12)}px; font-size: {m.pt(11)}px;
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
    QPushButton[tab="true"]:checked {{ background: {p.tab_on}; color: {p.text_on_light}; }}
    QPushButton[tab="true"]:hover:!checked {{ background: {p.inset}; }}

    /* ---- cards ---- */
    QFrame[card="dark"] {{
        border-radius: {m.card_radius}px;
        /* A gradient that is darker at the top-left edge imitates the
           design's inset shadow (QSS has no inset shadows). */
        background: qlineargradient(x1:0, y1:0, x2:0.35, y2:0.35,
                                    stop:0 #0c0c0c, stop:1 {p.card});
    }}
    QFrame[card="selected"] {{
        border-radius: {m.card_radius}px;
        background: qlineargradient(x1:0, y1:0, x2:0.35, y2:0.35,
                                    stop:0 #b8b8b8, stop:1 {p.light});
    }}
    QFrame[card="inset"] {{
        background: {p.inset}; border-radius: {m.px(16)}px;
    }}
    QFrame[card="selected"] QFrame[card="inset"] {{ background: {p.mid}; }}
    QFrame[card="viewport"] {{
        background: {p.viewport}; border-radius: {m.card_radius}px;
    }}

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
        background: transparent; width: {m.px(10)}px; margin: {m.px(4)}px 0;
    }}
    QScrollBar:horizontal {{
        background: transparent; height: {m.px(6)}px; margin: 0 {m.px(12)}px;
    }}
    QScrollBar::handle {{ background: {p.mid}; border-radius: {m.px(3)}px; }}
    QScrollBar::handle:vertical {{ min-height: {m.px(40)}px; border-radius: {m.px(5)}px; }}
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

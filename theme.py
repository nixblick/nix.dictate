"""Appearance: "classic" (the look Dictate always had) or "modern".

Everything the modern look needs lives here, so gui.py keeps only a few hooks and merges from
upstream winidi/dictate stay easy. Classic leaves Qt's style, palette and the window's own
stylesheets exactly as they were.
"""
from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap

THEMES = ("classic", "modern")

LIGHT = {
    "bg": "#F1F4FA", "surface": "#FFFFFF", "border": "#DDE3EE", "input": "#C9D1DE",
    "text": "#17191C", "muted": "#58617A", "chip": "#E6EAF3", "hover": "#EDF1FA",
    "accent": "#3B5BDB", "on_accent": "#FFFFFF", "accent_soft": "#E6EBFF",
}
DARK = {
    "bg": "#14161C", "surface": "#1C2029", "border": "#2C3240", "input": "#3A4152",
    "text": "#E8EAF0", "muted": "#9CA4B8", "chip": "#232835", "hover": "#252B38",
    "accent": "#8EA2FF", "on_accent": "#15171A", "accent_soft": "#262C45",
}
NONE = "rgba(0,0,0,0)"
# state: card background, card border, title, hint, dot, dot icon, ring around the dot, level track
STATUS_LIGHT = {
    "ready":        ("#EAF6EE", "#CBE7D4", "#1D6B3A", "#3C664A", "#34A062", "#FFFFFF", "rgba(52,160,98,0.16)", "#CBE7D4"),
    "recording":    ("#FDEDEB", "#F6CFCB", "#B42318", "#8E2A20", "#D92D20", "#FFFFFF", "rgba(217,45,32,0.18)", "#F6CFCB"),
    "transcribing": ("#FFF5DB", "#F3DFA6", "#7A4B00", "#6B4A12", "#E9A100", "#FFFFFF", "rgba(233,161,0,0.18)", "#F3DFA6"),
    "error":        ("#FFF0E6", "#F6D2BA", "#A3420C", "#7A4A2C", "#F07A2B", "#FFFFFF", "rgba(240,122,43,0.16)", "#F6D2BA"),
}
STATUS_DARK = {
    "ready":        ("#16271D", "#24432F", "#9EE2B5", "#BCD9C5", "#4CC27A", "#10231A", "rgba(76,194,122,0.18)", "#24432F"),
    "recording":    ("#361D1E", "#4F2628", "#FFB4AB", "#F2C9C4", "#FF8A80", "#361D1E", "rgba(255,138,128,0.20)", "#4F2628"),
    "transcribing": ("#33291A", "#4A3B20", "#FFD88A", "#EED9B0", "#FFD88A", "#33291A", "rgba(255,216,138,0.16)", "#4A3B20"),
    "error":        ("#30221A", "#553825", "#FFC39E", "#E6C9B5", "#FF9A5C", "#30221A", "rgba(255,154,92,0.18)", "#553825"),
}
STATUS_ICON = {"ready": "mic", "recording": "mic", "transcribing": "wave", "error": "alert"}

# Line icons on a 24 x 24 grid, drawn for this app (stroke = the given color).
ICONS = {
    "file":   '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>'
              '<path d="M9 13v3M12 11v7M15 13v3"/>',
    "book":   '<path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h11"/><path d="M9 8h6"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "sliders": '<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1"/><circle cx="15" cy="7" r="2"/>'
               '<circle cx="9" cy="12" r="2"/><circle cx="17" cy="17" r="2"/>',
    "copy":   '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "mic":    '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0"/><path d="M12 17.5V21"/>',
    "wave":   '<path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2"/>',
    "alert":  '<circle cx="12" cy="12" r="9"/><path d="M12 7v6"/><path d="M12 17h.01"/>',
}

_saved = None      # (style name, palette) before the modern look was first applied
_active = "classic"


def system_dark(app):
    """Dark desktop? Asks Qt's colour scheme, else the palette the app started with."""
    scheme = app.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Dark:
        return True
    if scheme == Qt.ColorScheme.Light:
        return False
    pal = _saved[1] if _saved else app.palette()
    return pal.window().color().lightness() < 128


def tokens(dark):
    return DARK if dark else LIGHT


def status_colors(state, dark):
    table = STATUS_DARK if dark else STATUS_LIGHT
    return table.get(state, table["ready"])


def icon_pixmap(name, color, size=20, stroke=1.8, dpr=2.0):
    from PyQt6.QtSvg import QSvgRenderer
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')
    pix = QPixmap(int(size * dpr), int(size * dpr))
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, pix.width(), pix.height()))
    p.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def icon(name, color, size=20):
    try:
        return QIcon(icon_pixmap(name, color, size))
    except Exception:  # QtSvg missing: buttons keep their text
        return QIcon()


def logo_pixmap(dark, size=32, dpr=2.0):
    t = tokens(dark)
    pix = QPixmap(int(size * dpr), int(size * dpr))
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(t["accent"]))
    p.drawRoundedRect(QRectF(0, 0, pix.width(), pix.height()), 9 * dpr, 9 * dpr)
    try:
        wave = icon_pixmap("wave", t["on_accent"], 18, stroke=2.2, dpr=dpr)
        off = (size - 18) / 2
        p.scale(dpr, dpr)
        p.drawPixmap(QRectF(off, off, 18, 18), wave, QRectF(0, 0, wave.width(), wave.height()))
    except Exception:
        pass
    p.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def dot_pixmap(state, dark, size=56, dpr=2.0):
    """The round status dot: a soft ring, the dot, the state's icon."""
    _bg, _border, _fg, _hint, dot, dot_icon, ring, _track = status_colors(state, dark)
    pix = QPixmap(int(size * dpr), int(size * dpr))
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(dpr, dpr)
    p.setPen(Qt.PenStyle.NoPen)
    if ring != NONE:
        r, g, b, a = (x.strip() for x in ring[ring.index("(") + 1:-1].split(","))
        p.setBrush(QColor(int(r), int(g), int(b), int(float(a) * 255)))
        p.drawEllipse(QRectF(0, 0, size, size))
    p.setBrush(QColor(dot))
    p.drawEllipse(QRectF(5, 5, size - 10, size - 10))
    try:
        ico = icon_pixmap(STATUS_ICON.get(state, "mic"), dot_icon, 24, stroke=2.0, dpr=dpr)
        off = (size - 24) / 2
        p.drawPixmap(QRectF(off, off, 24, 24), ico, QRectF(0, 0, ico.width(), ico.height()))
    except Exception:
        pass
    p.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def make_palette(dark):
    t = tokens(dark)
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: t["bg"], QPalette.ColorRole.WindowText: t["text"],
        QPalette.ColorRole.Base: t["surface"], QPalette.ColorRole.AlternateBase: t["hover"],
        QPalette.ColorRole.Text: t["text"], QPalette.ColorRole.Button: t["surface"],
        QPalette.ColorRole.ButtonText: t["text"], QPalette.ColorRole.BrightText: t["on_accent"],
        QPalette.ColorRole.Highlight: t["accent"], QPalette.ColorRole.HighlightedText: t["on_accent"],
        QPalette.ColorRole.ToolTipBase: t["surface"], QPalette.ColorRole.ToolTipText: t["text"],
        QPalette.ColorRole.PlaceholderText: t["muted"], QPalette.ColorRole.Link: t["accent"],
        QPalette.ColorRole.Light: t["surface"], QPalette.ColorRole.Midlight: t["hover"],
        QPalette.ColorRole.Mid: t["border"], QPalette.ColorRole.Dark: t["input"],
        QPalette.ColorRole.Shadow: t["input"],
    }
    for role, color in roles.items():
        pal.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["muted"]))
    return pal


def app_stylesheet(dark):
    """Scoped rules only: no bare QWidget, so painted widgets (the pie overlay) stay as they are.
    Combo and spin boxes are left to Fusion and the palette, which keeps their arrows."""
    t = tokens(dark)
    return f"""
QPushButton {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['input']};
    border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['chip']}; }}
QPushButton:default {{ background: {t['accent']}; color: {t['on_accent']}; border-color: {t['accent']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QToolButton {{ color: {t['text']}; border: none; border-radius: 8px; padding: 6px; }}
QToolButton:hover {{ background: {t['hover']}; }}
QToolButton:disabled {{ color: {t['muted']}; }}
QLineEdit, QPlainTextEdit {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['input']};
    border-radius: 8px; padding: 5px 8px; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {t['accent']}; }}
QTabWidget::pane {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 12px; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {t['muted']}; border: none; border-bottom: 2px solid transparent;
    padding: 8px 16px; margin-right: 4px; }}
QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}
QTableWidget {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 12px;
    gridline-color: {t['border']}; }}
QHeaderView::section {{ background: {t['bg']}; color: {t['muted']}; border: none;
    border-bottom: 1px solid {t['border']}; padding: 6px; }}
QToolTip {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px 8px; }}
QMenu {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['hover']}; color: {t['text']}; }}
"""


def apply(app, name):
    """Switch the whole application to a look; returns the name in use."""
    global _saved, _active
    name = name if name in THEMES else "classic"
    if name == "modern":
        if _saved is None:
            _saved = (app.style().name(), QPalette(app.palette()))
        dark = system_dark(app)
        app.setStyle("Fusion")
        app.setPalette(make_palette(dark))
        app.setStyleSheet(app_stylesheet(dark))
    elif _active == "modern":
        app.setStyleSheet("")
        app.setStyle(_saved[0])
        app.setPalette(_saved[1])
    _active = name
    return name


# ---------------------------------------------------------------- main window
_STATIC = ("title_label", "ver_label", "info_label", "last_label", "last", "history_label", "history", "copy_btn")


def style_main(win, name, dark):
    """The window's own stylesheets for the look. Classic gets back exactly what it had."""
    widgets = {k: getattr(win, k, None) for k in _STATIC}
    widgets = {k: w for k, w in widgets.items() if w is not None}
    if not hasattr(win, "_classic_styles"):
        win._classic_styles = {k: w.styleSheet() for k, w in widgets.items()}
    center = Qt.AlignmentFlag.AlignCenter
    left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    if name != "modern":
        for k, w in widgets.items():
            w.setStyleSheet(win._classic_styles.get(k, ""))
        win.logo_label.hide()
        win.status_dot.hide()
        win.time_label.hide()
        win.status_label.setAlignment(center)
        win.hint_label.setAlignment(center)
        win.status_texts.setSpacing(6)
        win.hint_label.setWordWrap(False)
        win.status_card.layout().setContentsMargins(16, 18, 16, 16)
        win.level_bar.setFixedHeight(6)
        return
    t = tokens(dark)
    section = f"font-size: 12px; font-weight: 600; color: {t['muted']};"
    styles = {
        "title_label": f"font-size: 19px; font-weight: 600; color: {t['text']};",
        "ver_label": f"color: {t['muted']}; font-size: 12px; padding-top: 4px;",
        "info_label": f"color: {t['muted']}; font-size: 12px; padding: 0 2px;",
        "last_label": section,
        "history_label": section,
        "last": f"QTextEdit {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};"
                f" border-radius: 14px; padding: 8px 10px; font-size: 15px; }}",
        "history": f"QListWidget {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};"
                   f" border-radius: 14px; padding: 6px; outline: none; }}"
                   f"QListWidget::item {{ padding: 7px 8px; border-radius: 8px; }}"
                   f"QListWidget::item:hover {{ background: {t['hover']}; }}"
                   f"QListWidget::item:selected {{ background: {t['accent_soft']}; color: {t['text']}; }}",
        "copy_btn": f"QToolButton {{ border: 1px solid {t['border']}; border-radius: 8px; padding: 4px 10px; }}"
                    f"QToolButton:hover {{ background: {t['hover']}; }}",
    }
    for k, w in widgets.items():
        w.setStyleSheet(styles.get(k, ""))
    win.logo_label.setPixmap(logo_pixmap(dark))
    win.logo_label.show()
    win.status_dot.show()
    win.status_label.setAlignment(left)
    win.hint_label.setAlignment(left)
    win.status_texts.setSpacing(2)
    win.hint_label.setWordWrap(True)
    win.status_card.layout().setContentsMargins(18, 16, 18, 16)
    win.level_bar.setFixedHeight(8)


def style_buttons(win, name, dark, labels):
    """Header buttons: text (classic) or icons with the text as tooltip (modern).
    labels: {attr: text} for the header buttons, as the window would show them."""
    from PyQt6.QtCore import QSize
    t = tokens(dark)
    names = {"file_btn": "file", "words_btn": "book", "recs_btn": "folder", "settings_btn": "sliders"}
    for attr, ico in names.items():
        b = getattr(win, attr)
        if name == "modern":
            b.setIcon(icon(ico, t["muted"]))
            b.setIconSize(QSize(20, 20))
            if not b.icon().isNull():
                b.setText("")
                if attr == "settings_btn":
                    b.setToolTip(labels[attr])
                    b.setFlat(True)
                    b.setStyleSheet(f"QPushButton {{ border: none; background: transparent; padding: 8px; border-radius: 10px; }}"
                                    f"QPushButton:hover {{ background: {t['hover']}; }}")
        else:
            b.setIcon(QIcon())
            b.setText(labels[attr])
            if attr == "settings_btn":
                b.setFlat(False)
                b.setStyleSheet("")
    cb = win.copy_btn
    if name == "modern":
        cb.setIcon(icon("copy", t["text"], 15))
        cb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    else:
        cb.setIcon(QIcon())
        cb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)


def style_status(win, state, dark):
    """Status card in the modern look; returns the colour for the level meter."""
    bg, border, fg, hint, dot, dot_icon, ring, _track = status_colors(state, dark)
    win.status_card.setStyleSheet(
        f"QFrame#statusCard {{ background: {bg}; border: 1px solid {border}; border-radius: 16px; }}")
    win.status_label.setStyleSheet(f"font-size: 22px; font-weight: 600; color: {fg}; background: transparent;")
    win.hint_label.setStyleSheet(f"color: {hint}; font-size: 13px; background: transparent;")
    win.status_dot.setStyleSheet("background: transparent;")
    win.status_dot.setPixmap(dot_pixmap(state, dark))
    win.time_label.setStyleSheet(f"font-size: 26px; font-weight: 600; color: {fg}; background: transparent;")
    win.time_label.setVisible(state == "recording")
    return fg


def level_bar_qss(color, state, dark):
    track = status_colors(state, dark)[7]
    return (f"QProgressBar {{ background: {track}; border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background: {color}; width: 10px; margin-right: 3px; border-radius: 2px; }}")

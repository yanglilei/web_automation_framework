"""Desktop theme styles and local appearance preferences."""

import re
from weakref import WeakKeyDictionary

from PyQt5 import sip
from PyQt5.QtCore import QObject, QPointF, QSettings, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PyQt5.QtWidgets import QApplication, QComboBox


CANVAS = "#f3f6fa"
SURFACE = "#ffffff"
BORDER = "#dce3ec"
TEXT = "#17283d"
MUTED = "#53657a"
ACCENT = "#185caa"
ACCENT_HOVER = "#104c91"
ACCENT_FOCUS = "#104583"
SELECTED = "#e5effd"
SUCCESS = "#146447"
WARNING = "#865600"
ERROR = "#aa261e"

THEME_OPTIONS = {"blue": "蓝色", "cyan": "青色"}
THEME_SETTING = "appearance/theme"
COLOR_LITERAL = re.compile(r"#[0-9a-f]{6}\b", re.IGNORECASE)
CYAN_COLORS = {
    CANVAS: "#eff7f7",
    BORDER: "#d5e6e7",
    TEXT: "#173337",
    MUTED: "#49676a",
    ACCENT: "#087681",
    ACCENT_HOVER: "#076572",
    ACCENT_FOCUS: "#075662",
    SELECTED: "#d9f0f1",
    "#aebdce": "#adc7c8",
    "#f5f9ff": "#f2fbfb",
    "#eef2f7": "#eaf2f2",
    "#eef4fc": "#e6f5f6",
    "#e0ebf9": "#d9eeef",
    "#102d53": "#093c43",
    "#627286": "#566d70",
    "#edf1f6": "#ebf2f2",
    "#f6f8fb": "#f3f8f8",
    "#eff3f8": "#e8f3f3",
    # Existing parameter and workflow dialog styles.
    "#1665c1": "#087681",
    "#125eae": "#076572",
    "#145cb0": "#076572",
    "#226ac2": "#087681",
    "#215994": "#076572",
    "#175fae": "#076572",
    "#e4efff": "#d9f0f1",
    "#e9f2ff": "#e6f5f6",
    "#edf5ff": "#e6f5f6",
    "#f5f7fb": "#eff7f7",
    "#d9e0eb": "#d5e6e7",
    "#d9e3ee": "#d5e6e7",
    "#d9e3ef": "#d5e6e7",
    "#dbe3ee": "#d5e6e7",
    "#bccbdd": "#adc7c8",
    "#bfccdc": "#adc7c8",
    "#c8d4e4": "#adc7c8",
    "#c8d5e4": "#adc7c8",
}

CONTROLS = f"""
    QLabel {{ color: {TEXT}; }}
    QLabel[heading="true"] {{ font-size: 15px; font-weight: 600; }}
    QLabel[pageTitle="true"] {{ font-size: 22px; font-weight: 600; }}
    QLabel[muted="true"] {{ color: {MUTED}; }}
    QLabel[tone="success"] {{ color: {SUCCESS}; }}
    QLabel[tone="warning"] {{ color: {WARNING}; }}
    QLabel[tone="error"] {{ color: {ERROR}; }}
    QFrame[card="true"], QFrame#quickTemplatePopup {{
        background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
        background: {SURFACE}; color: {TEXT}; border: 1px solid #aebdce;
        border-radius: 5px; padding: 5px 8px;
    }}
    QComboBox {{ padding-right: 22px; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
    QPlainTextEdit:focus {{ border-color: {ACCENT}; background: #f5f9ff; }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
    QDoubleSpinBox:disabled, QPlainTextEdit:disabled {{
        color: {MUTED}; background: #eef2f7; border-color: {BORDER};
    }}
    QPushButton {{
        color: {TEXT}; background: {SURFACE}; border: 1px solid #aebdce;
        border-radius: 5px; padding: 6px 11px;
    }}
    QPushButton:hover {{ background: #eef4fc; }}
    QPushButton:pressed {{ background: #e0ebf9; }}
    QPushButton[mode="true"]:checked {{
        color: {ACCENT}; background: {SELECTED}; border-color: {ACCENT}; font-weight: 600;
    }}
    QPushButton[role="primary"]:enabled {{
        color: {SURFACE}; background: {ACCENT}; border-color: {ACCENT}; font-weight: 600;
    }}
    QPushButton[role="primary"]:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton[role="danger"]:enabled {{ color: {ERROR}; border-color: #dfb6b2; }}
    QPushButton:focus {{ border-color: {ACCENT}; background: {SELECTED}; }}
    QPushButton[role="primary"]:focus {{ border-color: #102d53; background: {ACCENT_FOCUS}; }}
    QPushButton:disabled {{ color: #627286; background: #edf1f6; border-color: {BORDER}; }}
    QTableWidget {{
        background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER};
        gridline-color: {BORDER}; alternate-background-color: #f6f8fb;
        selection-background-color: {SELECTED}; selection-color: {TEXT};
    }}
    QTableWidget:focus {{ border-color: {ACCENT}; }}
    QHeaderView::section {{
        background: #eff3f8; color: {MUTED}; font-weight: 600;
        border: 0; border-bottom: 1px solid {BORDER}; padding: 6px;
    }}
"""

TABLE_FILTERS = CONTROLS + f"""
    QComboBox, QLineEdit {{ padding-top: 3px; padding-bottom: 3px; }}
    QPushButton {{ padding-top: 4px; padding-bottom: 4px; }}
    QComboBox::drop-down {{
        subcontrol-origin: padding; subcontrol-position: top right; width: 20px;
        border: none; background: transparent;
    }}
    QComboBox QAbstractItemView {{
        background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER};
        selection-background-color: {SELECTED}; selection-color: {TEXT};
    }}
"""

TABS = f"""
    QTabWidget::pane {{ background: {CANVAS}; border: 1px solid {BORDER}; top: -1px; }}
    QTabBar::tab {{ color: {MUTED}; background: {CANVAS}; padding: 8px 14px; font-size: 14px; }}
    QTabBar::tab:selected {{
        color: {ACCENT}; background: {SURFACE}; border-bottom: 2px solid {ACCENT}; font-weight: 600;
    }}
    QTabBar::tab:hover, QTabBar::tab:focus {{ background: {SELECTED}; }}
"""

NAVIGATION = f"""
    QWidget#desktopSidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
    QListWidget#desktopNavigation {{ background: {SURFACE}; border: 1px solid transparent; outline: 0; }}
    QListWidget#desktopNavigation::item {{
        min-height: 40px; margin: 2px 0; padding-left: 9px; border-radius: 6px; color: {TEXT};
    }}
    QListWidget#desktopNavigation::item:hover {{ background: #eef4fc; }}
    QListWidget#desktopNavigation::item:selected {{
        color: {ACCENT}; background: {SELECTED}; font-weight: 600;
    }}
    QWidget#desktopContent {{ background: {CANVAS}; }}
    QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; }}
    QStatusBar QLabel {{ padding: 0 4px; color: {MUTED}; }}
    QStatusBar QLabel[tone="success"] {{ color: {SUCCESS}; }}
    QStatusBar QLabel[tone="error"] {{ color: {ERROR}; }}
"""


def style_table_filters(fields, query_button):
    for widget in fields:
        if isinstance(widget, QComboBox):
            widget.setMinimumHeight(0)
        use_theme(widget, TABLE_FILTERS)
    use_theme(query_button, TABLE_FILTERS)


class DesktopTheme(QObject):
    changed = pyqtSignal()

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.settings = QSettings(QSettings.IniFormat, QSettings.UserScope, "webAutomationFramework", "Desktop")
        saved = self.settings.value(THEME_SETTING, "blue", type=str)
        self.name = saved if saved in THEME_OPTIONS else "blue"
        self.styles = WeakKeyDictionary()
        self._apply_palette()

    def color(self, blue_color):
        return CYAN_COLORS.get(blue_color.lower(), blue_color) if self.name == "cyan" else blue_color

    def stylesheet(self, blue_style):
        if self.name == "blue":
            return blue_style
        return COLOR_LITERAL.sub(lambda match: self.color(match.group()), blue_style)

    def apply(self, widget, blue_style):
        self.styles[widget] = blue_style
        widget.setStyleSheet(self.stylesheet(blue_style))

    def set_theme(self, name):
        if name not in THEME_OPTIONS or name == self.name:
            return
        self.name = name
        self.settings.setValue(THEME_SETTING, name)
        self.settings.sync()
        self._apply_palette()
        for widget, blue_style in list(self.styles.items()):
            if sip.isdeleted(widget):
                del self.styles[widget]
            else:
                widget.setStyleSheet(self.stylesheet(blue_style))
        self.changed.emit()

    def _apply_palette(self):
        palette = self.app.palette()
        palette.setColor(QPalette.Highlight, QColor(self.color(ACCENT)))
        palette.setColor(QPalette.HighlightedText, QColor(SURFACE))
        palette.setColor(QPalette.Link, QColor(self.color(ACCENT)))
        self.app.setPalette(palette)


def desktop_theme():
    app = QApplication.instance()
    if not hasattr(app, "_desktop_theme"):
        app._desktop_theme = DesktopTheme(app)
    return app._desktop_theme


def use_theme(widget, stylesheet):
    desktop_theme().apply(widget, stylesheet)


def set_tone(label, tone):
    if label.property("tone") != tone:
        label.setProperty("tone", tone)
        label.style().unpolish(label)
        label.style().polish(label)


def navigation_icon(name):
    lines = {
        "settings": [((3, 5), (15, 5)), ((3, 9), (15, 9)), ((3, 13), (15, 13)),
                     ((6, 3.5), (6, 6.5)), ((11, 7.5), (11, 10.5)), ((7, 11.5), (7, 14.5))],
        "batches": [((3, 6), (9, 3)), ((9, 3), (15, 6)), ((15, 6), (9, 9)),
                    ((9, 9), (3, 6)), ((3, 9), (9, 12)), ((9, 12), (15, 9)),
                    ((3, 12), (9, 15)), ((9, 15), (15, 12))],
        "logs": [((6, 6), (12, 6)), ((6, 9), (12, 9)), ((6, 12), (10, 12))],
        "activation": [((9, 9), (9, 12))],
    }
    pixmap = QPixmap(QSize(36, 36))
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(desktop_theme().color(ACCENT)), 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    for start, end in lines[name]:
        painter.drawLine(QPointF(*start), QPointF(*end))
    if name == "logs":
        painter.drawRoundedRect(3, 2, 12, 14, 2, 2)
    elif name == "activation":
        painter.drawArc(6, 2, 6, 9, 0, 180 * 16)
        painter.drawRoundedRect(4, 7, 10, 8, 2, 2)
    painter.end()
    return QIcon(pixmap)

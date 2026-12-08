"""桌面界面的浅色与深色配色。"""

from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette


# 每组颜色依次对应深色和浅色，共用一份控件样式。
COLORS = {
    "window": ("#121216", "#f6f7fb"),
    "panel": ("#1c1c23", "#ffffff"),
    "current": ("#242231", "#f4f0ff"),
    "group": ("#25252e", "#f7f8fc"),
    "track": ("#423755", "#e5dbf6"),
    "field": ("#16161d", "#ffffff"),
    "border": ("#353541", "#d9dce7"),
    "control_border": ("#4a4a5a", "#a4a9bb"),
    "text": ("#ececf4", "#202235"),
    "title": ("#faf8ff", "#151629"),
    "muted": ("#aeb0c2", "#50556c"),
    "disabled": ("#87899d", "#64697e"),
    "pill": ("#30303e", "#edf0f7"),
    "accent_surface": ("#383053", "#eee7ff"),
    "accent_text": ("#dacaff", "#4f318f"),
    "accent": ("#beaaff", "#6244ad"),
    "accent_hover": ("#d3c2ff", "#503492"),
    "accent_pressed": ("#a891ef", "#412775"),
    "on_accent": ("#20143d", "#ffffff"),
    "success_surface": ("#193b34", "#e0f3eb"),
    "success_text": ("#98edd1", "#145844"),
    "warning_surface": ("#3c2b32", "#fff0e8"),
    "warning_text": ("#ffd0b2", "#823d20"),
    "danger": ("#422b3a", "#ffeaf0"),
    "danger_hover": ("#563347", "#ffdae5"),
    "danger_border": ("#805668", "#bc7088"),
    "danger_text": ("#ffd4e1", "#882641"),
    "button": ("#2d2d38", "#edf0f7"),
    "button_hover": ("#3b3b49", "#e4e8f3"),
    "button_pressed": ("#23232e", "#d9dfee"),
    "scroll": ("#595970", "#949ab1"),
}


def apply_theme(app, theme):
    colors = {name: light if theme == "light" else dark for name, (dark, light) in COLORS.items()}
    app.styleHints().setColorScheme(Qt.ColorScheme.Light if theme == "light" else Qt.ColorScheme.Dark)
    palette = app.style().standardPalette()
    roles = QPalette.ColorRole
    for role, color in (
        (roles.Window, "window"), (roles.WindowText, "text"), (roles.Base, "field"),
        (roles.AlternateBase, "group"), (roles.Text, "text"), (roles.Button, "button"),
        (roles.ButtonText, "text"), (roles.Highlight, "accent"), (roles.HighlightedText, "on_accent"),
        (roles.PlaceholderText, "muted"), (roles.ToolTipBase, "panel"), (roles.ToolTipText, "text"),
        (roles.Mid, "control_border"), (roles.Link, "accent_text"),
    ):
        palette.setColor(role, QColor(colors[color]))
    for role in (roles.WindowText, roles.Text, roles.ButtonText, roles.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors["disabled"]))
    app.setPalette(palette)
    stylesheet = Path(__file__).with_name("qt_theme.qss").read_text(encoding="utf-8")
    app.setStyleSheet(Template(stylesheet).substitute(colors))
    return colors

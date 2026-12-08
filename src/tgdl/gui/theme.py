"""色・文字・スタイルシート。

暗室（ダークルーム）がモチーフ。グラファイトの3段階の暗さで面を分け、
アクセントは「セーフライトの琥珀色」1色だけ。影とグラデーションは使わない。
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase

# ---- 色
BG = "#13151A"        # ウィンドウの地・サイドバー
SURFACE = "#1A1D23"   # メイン領域
RAISED = "#23272F"    # 入力欄・チップ・タイルの下地
HOVER = "#2B303A"
LINE = "#272B33"
TEXT = "#E6E8EE"
MUTED = "#8C92A1"
FAINT = "#5B6170"     # 飾りの線・無効の文字だけに使う（地との差が 3:1 未満なので、読ませる文字には使わない）
ACCENT = "#F2A541"    # セーフライトの琥珀
ACCENT_HI = "#F8BA66"
ON_ACCENT = "#21160A"
LOCK = "#E8695E"      # 保存制限
OK = "#5CC28C"

# アバターの色（チャットIDから選ぶ）。どれも暗い地で読める明度にそろえる
AVATAR_COLORS = ["#C9824A", "#5E8FC2", "#8A74C9", "#4FA58F", "#C2668A", "#9AA34E", "#5A9FB0", "#B9785E"]

RADIUS_TILE = 6
RADIUS_CTRL = 8


def c(hex_: str, alpha: int | None = None) -> QColor:
    col = QColor(hex_)
    if alpha is not None:
        col.setAlpha(alpha)
    return col


def _family(candidates: list[str]) -> str:
    have = set(QFontDatabase.families())
    for f in candidates:
        if f in have:
            return f
    return QFont().family()


UI_FAMILY = "Yu Gothic UI"


def init_fonts() -> None:
    global UI_FAMILY
    UI_FAMILY = _family(["Yu Gothic UI", "Meiryo UI", "BIZ UDPGothic", "Segoe UI"])


def font(px: int = 13, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(UI_FAMILY)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def stylesheet() -> str:
    return f"""
* {{
    font-family: "{UI_FAMILY}";
    font-size: 13px;
    color: {TEXT};
    outline: 0;
}}
QMainWindow, QDialog, #Root {{ background: {BG}; }}
#Sidebar {{ background: {BG}; }}
#Main {{ background: {SURFACE}; border-top-left-radius: 12px; }}
#QueuePanel {{ background: {BG}; }}

QLabel[role="title"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: 15px; font-weight: 600; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="faint"] {{ color: {MUTED}; font-size: 12px; }}
QLabel[role="error"] {{ color: {LOCK}; }}
QLabel[role="lockpill"] {{
    color: {LOCK}; background: {c(LOCK).darker(380).name()};
    border-radius: 10px; padding: 2px 10px; font-size: 12px;
}}
QLabel a {{ color: {ACCENT}; }}

QLineEdit, QSpinBox, QDateEdit {{
    background: {RAISED}; border: 1px solid transparent; border-radius: {RADIUS_CTRL}px;
    padding: 7px 10px; selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};
}}
QLineEdit:focus, QSpinBox:focus, QDateEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit[size="large"] {{ font-size: 15px; padding: 10px 12px; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: 0; }}
QDateEdit::drop-down {{ border: 0; width: 22px; }}

QPushButton {{
    background: {RAISED}; border: 0; border-radius: {RADIUS_CTRL}px; padding: 8px 16px;
}}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:disabled {{ color: {FAINT}; }}
QPushButton[variant="primary"] {{ background: {ACCENT}; color: {ON_ACCENT}; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {ACCENT_HI}; }}
QPushButton[variant="primary"]:disabled {{ background: {RAISED}; color: {FAINT}; }}
QPushButton[variant="ghost"] {{ background: transparent; color: {MUTED}; padding: 6px 10px; }}
QPushButton[variant="ghost"]:hover {{ background: {RAISED}; color: {TEXT}; }}
QPushButton[variant="retry"] {{ background: {RAISED}; color: {ACCENT}; padding: 7px 10px; }}
QPushButton[variant="retry"]:hover {{ background: {HOVER}; color: {ACCENT_HI}; }}
#OverallBox {{ background: {SURFACE}; border-radius: 10px; }}
QPushButton[variant="stop"] {{ background: transparent; color: {MUTED}; padding: 7px 10px; }}
QPushButton[variant="stop"]:hover {{ background: {c(LOCK).darker(380).name()}; color: {LOCK}; }}
QPushButton[variant="danger"] {{ background: transparent; color: {LOCK}; }}
QPushButton[variant="danger"]:hover {{ background: {c(LOCK).darker(380).name()}; }}

QToolButton {{ background: transparent; border: 0; border-radius: {RADIUS_CTRL}px; padding: 6px; }}
QToolButton:hover {{ background: {RAISED}; }}
QToolButton:checked {{ background: {RAISED}; }}
QToolButton[seg="true"] {{ padding: 5px; border-radius: 7px; }}
QToolButton[seg="true"]:checked {{ background: {HOVER}; }}
#SegGroup {{ background: {RAISED}; border-radius: 9px; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover, QSplitter::handle:pressed {{ background: rgba(242,165,65,90); }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* フォーカス枠（Tab で来たときに今どこにいるかを示す）。枠の 2px は余白から差し引き、大きさを変えない */
QPushButton:focus {{ border: 2px solid {ACCENT}; padding: 6px 14px; }}
QPushButton[variant="primary"]:focus {{ border-color: {TEXT}; }}
QPushButton[variant="ghost"]:focus {{ padding: 4px 8px; }}
QPushButton[variant="retry"]:focus, QPushButton[variant="stop"]:focus {{ padding: 5px 8px; }}
QToolButton:focus {{ border: 2px solid {ACCENT}; padding: 4px; }}
QToolButton[seg="true"]:focus {{ padding: 3px; }}
QToolButton[chip="true"]:focus {{ padding: 3px 0px; }}

QToolButton[chip="true"] {{
    background: transparent; color: {MUTED}; border-radius: 15px; padding: 5px 0px;
}}
QToolButton[chip="true"]:hover {{ color: {TEXT}; background: {RAISED}; }}
QToolButton[chip="true"]:checked {{ background: {TEXT}; color: {BG}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {HOVER}; border-radius: 3px; min-height: 40px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {FAINT}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QScrollBar:horizontal {{ height: 0; }}

QListView {{ background: transparent; border: 0; }}
QScrollArea {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QMenu {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {HOVER}; }}

QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px 8px; }}

QCalendarWidget QWidget {{ alternate-background-color: {RAISED}; }}
QCalendarWidget QAbstractItemView {{ background: {SURFACE}; selection-background-color: {ACCENT}; selection-color: {ON_ACCENT}; }}
QCalendarWidget QToolButton {{ color: {TEXT}; }}
#qt_calendar_navigationbar {{ background: {RAISED}; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; background: {RAISED}; border: 1px solid {HOVER}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
"""

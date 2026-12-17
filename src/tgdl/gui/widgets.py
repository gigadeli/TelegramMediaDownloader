"""共通の小さな部品。"""

from __future__ import annotations

import asyncio
import traceback
from typing import Awaitable, Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QToolButton, QWidget

from . import theme as T


def label(text: str = "", role: str | None = None, *, wrap: bool = False) -> QLabel:
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def button(text: str, variant: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if variant:
        b.setProperty("variant", variant)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    # クリックではフォーカスを移さない（フォーカス枠は Tab で来たときだけ出す。Windows の作法に合わせる）
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    return b


def name_icon(b: QWidget, text: str) -> None:
    """アイコンだけのボタンに名前を付ける。ツールチップと、読み上げソフトに渡す名前の両方に入れる。"""
    b.setToolTip(text)
    b.setAccessibleName(text)


class ElidedLabel(QLabel):
    """幅が足りないと「…」で省略し、全文はツールチップで読めるラベル（改行ごとに省略する）。"""

    def __init__(self, text: str = "", role: str | None = None):
        super().__init__()
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        if role:
            self.setProperty("role", role)
        self.setText(text)

    def text(self) -> str:
        return self._full

    def setText(self, text: str) -> None:
        self._full = text
        self.setAccessibleName(text)
        self._elide()
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        lines = self._full.split("\n")
        return QSize(max(fm.horizontalAdvance(s) for s in lines) + 4, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(60, super().minimumSizeHint().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self) -> None:
        fm = self.fontMetrics()
        shown = "\n".join(fm.elidedText(s, Qt.TextElideMode.ElideRight, self.width())
                          for s in self._full.split("\n"))
        super().setText(shown)
        self.setToolTip(self._full if shown != self._full else "")


CHIP_PAD_X = 10


def chip(text: str) -> QToolButton:
    """切り替えボタン（丸い小さなボタン）。文字が省略されないよう、最小幅を文字の幅から決める。"""
    b = QToolButton()
    b.setText(text)
    b.setCheckable(True)
    b.setProperty("chip", True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    width = QFontMetrics(T.font(13)).horizontalAdvance(text) + CHIP_PAD_X * 2 + 4
    b.setMinimumWidth(width)
    b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    b.setFixedWidth(width)
    return b


def spawn(coro: Awaitable, on_error: Callable[[str], None] | None = None) -> asyncio.Task:
    """コルーチンを走らせ、失敗したら on_error に伝える。"""

    async def runner():
        try:
            return await coro
        except asyncio.CancelledError:
            raise
        except Exception as e:  # 画面を落とさずに知らせる
            traceback.print_exc()
            if on_error:
                on_error(f"{type(e).__name__}: {e}")

    return asyncio.ensure_future(runner())


def paint_avatar(p: QPainter, rect: QRectF, chat_id: int, initials: str, pm: QPixmap | None) -> None:
    path = QPainterPath()
    path.addEllipse(rect)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setClipPath(path)
    if pm is not None and not pm.isNull():
        src = pm.rect()
        side = min(src.width(), src.height())
        crop = QRectF((src.width() - side) / 2, (src.height() - side) / 2, side, side)
        p.drawPixmap(rect, pm, crop)
    else:
        col = QColor(T.AVATAR_COLORS[abs(chat_id) % len(T.AVATAR_COLORS)])
        p.fillRect(rect, col.darker(165))
        p.setPen(col.lighter(135))
        p.setFont(T.font(int(rect.height() * 0.42), T.QFont.Weight.DemiBold))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, initials)
    p.restore()


class Mark(QWidget):
    """ロゴ: セーフライト（暗室の安全灯）をかたどった丸。"""

    def __init__(self, size: int = 40, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        paint_mark(p, QRectF(self.rect()))
        p.end()


def paint_mark(p: QPainter, r: QRectF) -> None:
    """ロゴを r の中に描く。"""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(r.topLeft())
    s = r.width()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(T.c(T.ACCENT)))
    p.drawEllipse(QRectF(0, 0, s, s))
    # 下向きの矢印を地の色で抜く
    p.setBrush(QBrush(T.c(T.BG)))
    stem = QRectF(s * 0.44, s * 0.22, s * 0.12, s * 0.36)
    p.drawRoundedRect(stem, s * 0.04, s * 0.04)
    arrow = QPainterPath()
    arrow.moveTo(QPointF(s * 0.28, s * 0.48))
    arrow.lineTo(QPointF(s * 0.72, s * 0.48))
    arrow.lineTo(QPointF(s * 0.50, s * 0.72))
    arrow.closeSubpath()
    p.drawPath(arrow)
    p.restore()


class Toast(QLabel):
    """画面下に短く出るお知らせ。"""

    # 画面下の操作バー（高さ 64px の選択バー）に重ならないよう、その上に出す
    BOTTOM_GAP = 64 + 16

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWordWrap(True)
        self.setMaximumWidth(520)
        self.setStyleSheet(
            f"background:{T.TEXT}; color:{T.BG}; border-radius:10px; padding:10px 16px; font-weight:600;"
        )
        self.hide()
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)

    def show_text(self, text: str, ms: int = 3800) -> None:
        self.setText(text)
        self.adjustSize()
        par = self.parentWidget()
        self.move((par.width() - self.width()) // 2, par.height() - self.height() - self.BOTTOM_GAP)
        self.raise_()
        self.show()
        self._timer.start(ms)

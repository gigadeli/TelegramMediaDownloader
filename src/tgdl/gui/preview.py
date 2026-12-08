"""拡大表示。メイン画面の上に重ねて出す。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from ..media import format_size
from . import icons
from . import theme as T
from .media_view import reveal
from .models import KIND_LABEL, MediaItem, fmt_duration
from .widgets import button, label, name_icon, spawn


class _Canvas(QWidget):
    def __init__(self):
        super().__init__()
        self.pm: QPixmap | None = None
        self.note = ""

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        if self.pm is not None and not self.pm.isNull():
            w, h = self.pm.width() / self.pm.devicePixelRatio(), self.pm.height() / self.pm.devicePixelRatio()
            s = min(r.width() / w, r.height() / h, 1.0 if w > 600 else 3.0)
            tw, th = w * s, h * s
            p.drawPixmap(QRectF(r.center().x() - tw / 2, r.center().y() - th / 2, tw, th), self.pm, QRectF(self.pm.rect()))
        if self.note:
            p.setFont(T.font(13, QFont.Weight.Medium))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(self.note) + 28
            box = QRectF(r.center().x() - tw / 2, r.bottom() - 52, tw, 34)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c("#0C0D10", 220))
            p.drawRoundedRect(box, 17, 17)
            p.setPen(T.c(T.TEXT))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.note)
        p.end()


class Preview(QWidget):
    save_requested = Signal(object)  # MediaItem
    step = Signal(int)               # -1 / +1

    def __init__(self, parent: QWidget, core):
        super().__init__(parent)
        self.core = core
        self.item: MediaItem | None = None
        self._task = None
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("Preview { background: rgba(9,10,13,240); }")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 22)
        v.setSpacing(14)

        top = QHBoxLayout()
        self.meta = label("", None)
        self.meta.setStyleSheet("font-size:14px; font-weight:600;")
        self.sub = label("", "muted")
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(self.meta)
        col.addWidget(self.sub)
        top.addLayout(col, 1)
        close = QToolButton()
        close.setIcon(icons.icon("close", T.TEXT, 22))
        name_icon(close, "閉じる（Esc）")
        close.clicked.connect(self.close_preview)
        top.addWidget(close, alignment=Qt.AlignmentFlag.AlignTop)
        v.addLayout(top)

        mid = QHBoxLayout()
        self.prev = QToolButton()
        self.prev.setIcon(icons.icon("chevron_left", T.TEXT, 28))
        name_icon(self.prev, "前へ（←）")
        self.prev.clicked.connect(lambda: self.step.emit(-1))
        self.next = QToolButton()
        self.next.setIcon(icons.icon("chevron_right", T.TEXT, 28))
        name_icon(self.next, "次へ（→）")
        self.next.clicked.connect(lambda: self.step.emit(1))
        self.canvas = _Canvas()
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        mid.addWidget(self.prev)
        mid.addWidget(self.canvas, 1)
        mid.addWidget(self.next)
        v.addLayout(mid, 1)

        bottom = QHBoxLayout()
        self.text = label("", "muted", wrap=True)
        bottom.addWidget(self.text, 1)
        bottom.addSpacing(24)
        self.btn_reveal = button("保存したファイルの場所を開く", "ghost")
        self.btn_reveal.clicked.connect(lambda: self.item and self.item.saved_path and reveal(self.item.saved_path))
        self.btn_save = button("保存", "primary")
        self.btn_save.setIcon(icons.icon("download", T.ON_ACCENT, 16))
        self.btn_save.setMinimumWidth(120)
        self.btn_save.clicked.connect(lambda: self.item and self.save_requested.emit(self.item))
        bottom.addWidget(self.btn_reveal)
        bottom.addWidget(self.btn_save)
        v.addLayout(bottom)
        self.hide()

    def show_item(self, item: MediaItem) -> None:
        if not self.isVisible():
            # 閉じたときに元の場所（一覧の今の位置など）へキーボードを戻す
            self._return_focus = QApplication.focusWidget()
        self.item = item
        self.setGeometry(self.parentWidget().rect())
        bits = [KIND_LABEL.get(item.kind, item.kind), format_size(item.size)]
        if item.width and item.height:
            bits.append(f"{item.width}×{item.height}")
        if item.duration:
            bits.append(fmt_duration(item.duration))
        self.meta.setText(item.name or item.date.strftime("%Y年%m月%d日 %H:%M"))
        self.sub.setText(("{:%Y年%m月%d日 %H:%M}    ".format(item.date) if item.name else "") + "    ".join(bits))
        self.text.setText(item.text[:400])
        self.refresh_saved()
        self.canvas.pm = item.thumb if item.thumb_sharp else item.extra.get("blur")
        self.canvas.note = ""
        if item.kind == "photo":
            self.canvas.note = "元の画質で読み込んでいます…"
            if self._task:
                self._task.cancel()
            self._task = spawn(self._load_full(item), self._fail)
        elif item.kind in ("video", "video_note", "animation"):
            self.canvas.note = "動画は保存してから再生できます"
        elif self.canvas.pm is None:
            self.canvas.note = "このファイルはプレビューできません"
        self.canvas.update()
        self.show()
        self.raise_()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.setFocus()

    def refresh_saved(self) -> None:
        if not self.item:
            return
        saved = bool(self.item.saved_path)
        self.btn_reveal.setVisible(saved)
        self.btn_save.setText("もう一度保存" if saved else "保存")

    async def _load_full(self, item: MediaItem) -> None:
        pm = await self.core.full_image(item)
        if self.item is not item:
            return
        if pm is not None:
            self.canvas.pm = pm
        self.canvas.note = ""
        self.canvas.update()

    def _fail(self, text: str) -> None:
        self.canvas.note = "元の画像を読み込めませんでした"
        self.canvas.update()

    def close_preview(self) -> None:
        if self._task:
            self._task.cancel()
        self.item = None
        self.hide()
        back = getattr(self, "_return_focus", None)
        self._return_focus = None
        try:
            if back is not None and back.isVisible():
                back.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:  # 戻す先がもう消えている
            pass

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close_preview()
        elif e.key() == Qt.Key.Key_S and e.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if self.item:
                self.save_requested.emit(self.item)
        elif e.key() in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self.step.emit(-1)
        elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self.step.emit(1)
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        # 画像の外をクリックしたら閉じる
        if not self.canvas.geometry().contains(e.position().toPoint()):
            self.close_preview()

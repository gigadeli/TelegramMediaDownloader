"""右側: 保存の進み具合。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ..downloader import Result
from ..media import format_size
from . import icons
from . import theme as T
from .media_view import reveal
from .models import MediaItem
from .widgets import button, label

ROW_H = 62


class QueueRow(QWidget):
    def __init__(self, item: MediaItem, chat_title: str):
        super().__init__()
        self.item = item
        self.chat_title = chat_title
        self.name = item.name or f"{item.date:%Y%m%d_%H%M%S}_{item.msg_id}{item.ext}"
        self.state = "waiting"  # waiting / running / done / skipped / failed
        self.current = 0
        self.total = item.size or 0
        self.detail = "待機中"
        self.path: str | None = None
        self.setFixedHeight(ROW_H)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    @property
    def finished(self) -> bool:
        return self.state in ("done", "skipped", "failed")

    def start(self, total: int | None) -> None:
        self.state = "running"
        self.total = total or self.total
        self.detail = "保存しています"
        self.update()

    def progress(self, current: int, total: int) -> None:
        self.current, self.total = current, total or self.total
        self.detail = f"{format_size(current)} / {format_size(self.total)}"
        self.update()

    def finish(self, r: Result) -> None:
        self.path = str(r.path) if r.path else None
        if r.status == "done":
            self.state, self.detail = "done", f"保存しました（{format_size(r.size)}）"
            self.current = self.total
        elif r.status == "skipped":
            self.state, self.detail = "skipped", r.reason or "スキップ"
        else:
            self.state, self.detail = "failed", f"失敗: {r.reason}"
        self.setToolTip(self.path or r.reason or "")
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.path else Qt.CursorShape.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, e):
        if self.path and e.button() == Qt.MouseButton.LeftButton:
            reveal(self.path)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(4, 3, -4, -3)
        if self.underMouse() and self.path:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.RAISED))
            p.drawRoundedRect(r, 8, 8)

        th = QRectF(r.left() + 8, r.center().y() - 20, 40, 40)
        clip = QPainterPath()
        clip.addRoundedRect(th, 5, 5)
        p.save()
        p.setClipPath(clip)
        p.fillRect(th, T.c(T.RAISED))
        pm = self.item.thumb if self.item.thumb_sharp else self.item.extra.get("blur")
        if pm is not None:
            from .media_view import _draw_cover
            _draw_cover(p, pm, th)
        else:
            icons.paint(p, "file", T.FAINT, th.adjusted(10, 10, -10, -10))
        p.restore()

        tx = th.right() + 12
        w = r.right() - tx - 8
        p.setFont(T.font(12, QFont.Weight.Medium))
        p.setPen(T.c(T.TEXT if self.state != "skipped" else T.MUTED))
        p.drawText(QRectF(tx, r.top() + 8, w, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideMiddle, int(w)))

        color = {"done": T.OK, "failed": T.LOCK}.get(self.state, T.MUTED)
        p.setFont(T.font(11))
        p.setPen(T.c(color))
        p.drawText(QRectF(tx, r.top() + 27, w, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.detail, Qt.TextElideMode.ElideRight, int(w)))

        if self.state in ("running", "waiting"):
            bar = QRectF(tx, r.bottom() - 9, w, 3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.RAISED))
            p.drawRoundedRect(bar, 1.5, 1.5)
            if self.total and self.current:
                done = QRectF(bar.left(), bar.top(), bar.width() * min(1.0, self.current / self.total), bar.height())
                p.setBrush(T.c(T.ACCENT))
                p.drawRoundedRect(done, 1.5, 1.5)
        p.end()


class QueuePanel(QWidget):
    open_root = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("QueuePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(320)
        self.rows: dict[tuple[int, int], QueueRow] = {}

        v = QVBoxLayout(self)
        v.setContentsMargins(14, 22, 10, 12)
        v.setSpacing(10)

        head = QHBoxLayout()
        head.setContentsMargins(6, 0, 0, 0)
        head.addWidget(label("保存", "heading"))
        self.summary = label("", "muted")
        head.addWidget(self.summary)
        head.addStretch(1)
        self.btn_clear = button("完了を消す", "ghost")
        self.btn_clear.clicked.connect(self.clear_finished)
        head.addWidget(self.btn_clear)
        folder = button("", "ghost")
        folder.setIcon(icons.icon("folder", T.MUTED, 18))
        folder.setToolTip("保存先のフォルダを開く")
        folder.clicked.connect(self.open_root)
        head.addWidget(folder)
        v.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(0)
        self.empty = label("選んだメディアを保存すると、ここに進み具合が表示されます。クリックすると保存先のフォルダが開きます。", "faint", wrap=True)
        self.empty.setContentsMargins(6, 4, 6, 0)
        self.list.addWidget(self.empty)
        self.list.addStretch(1)
        self.scroll.setWidget(holder)
        v.addWidget(self.scroll, 1)
        self._update_summary()

    def add(self, key, item: MediaItem, chat_title: str) -> QueueRow:
        old = self.rows.pop(key, None)
        if old is not None:
            old.deleteLater()
        row = QueueRow(item, chat_title)
        self.rows[key] = row
        self.list.insertWidget(1, row)  # 新しいものを上に
        self._update_summary()
        return row

    def row(self, key) -> QueueRow | None:
        return self.rows.get(key)

    def clear_finished(self) -> None:
        for key, row in list(self.rows.items()):
            if row.finished:
                self.rows.pop(key)
                row.deleteLater()
        self._update_summary()

    def _update_summary(self) -> None:
        active = sum(1 for r in self.rows.values() if not r.finished)
        self.empty.setVisible(not self.rows)
        self.btn_clear.setVisible(any(r.finished for r in self.rows.values()))
        self.summary.setText(f"残り {active} 件" if active else "")

    def refresh_summary(self) -> None:
        self._update_summary()

    @property
    def active_count(self) -> int:
        return sum(1 for r in self.rows.values() if not r.finished)

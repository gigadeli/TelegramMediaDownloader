"""右側: 保存の進み具合。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ..downloader import Result
from ..media import format_size
from . import icons
from . import theme as T
from .media_view import reveal
from .models import ChatItem, MediaItem
from .widgets import button, label

ROW_H = 62


class QueueRow(QWidget):
    def __init__(self, item: MediaItem, chat: ChatItem):
        super().__init__()
        self.item = item
        self.chat = chat
        self.chat_title = chat.title
        self.changed = lambda: None      # 状態が変わったら QueuePanel に知らせる
        self.retry = lambda: None        # 失敗した行をクリックしたとき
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
        self.changed()

    def progress(self, current: int, total: int) -> None:
        self.current, self.total = current, total or self.total
        self.detail = f"{format_size(current)} / {format_size(self.total)}"
        self.update()
        self.changed()

    @property
    def fraction(self) -> float:
        """全体の進み具合に足す、この行の割合（0〜1）。"""
        if self.finished:
            return 1.0
        if self.state == "running" and self.total:
            return min(1.0, self.current / self.total)
        return 0.0

    def finish(self, r: Result) -> None:
        self.path = str(r.path) if r.path else None
        if r.status == "done":
            self.state, self.detail = "done", f"保存しました（{format_size(r.size)}）"
            self.current = self.total
        elif r.status == "skipped":
            self.state, self.detail = "skipped", r.reason or "スキップ"
        else:
            self.state, self.detail = "failed", f"失敗: {r.reason}"
        if self.state == "failed":
            self.setToolTip(f"{r.reason or '保存できませんでした'}\nクリックするともう一度保存します")
        else:
            self.setToolTip(self.path or r.reason or "")
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._clickable else Qt.CursorShape.ArrowCursor)
        self.update()
        self.changed()

    @property
    def _clickable(self) -> bool:
        return bool(self.path) or self.state == "failed"

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.state == "failed":
            self.retry()
        elif self.path:
            reveal(self.path)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(4, 3, -4, -3)
        if self.underMouse() and self._clickable:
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
        if self.state == "failed":  # 右端に「もう一度」の印
            ic = QRectF(r.right() - 30, r.center().y() - 9, 18, 18)
            icons.paint(p, "refresh", T.ACCENT if self.underMouse() else T.MUTED, ic)
            w -= 28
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


class OverallProgress(QWidget):
    """今回まとめて保存しているぶんの、全体の進み具合。"""

    H = 58

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.H)
        self.total = self.finished = self.done = self.skipped = self.failed = 0
        self.fraction = 0.0
        self.bytes_done = self.bytes_total = 0

    def set_rows(self, rows: list[QueueRow]) -> None:
        self.total = len(rows)
        self.finished = sum(r.finished for r in rows)
        self.done = sum(r.state == "done" for r in rows)
        self.skipped = sum(r.state == "skipped" for r in rows)
        self.failed = sum(r.state == "failed" for r in rows)
        self.fraction = sum(r.fraction for r in rows) / self.total if rows else 0.0
        sized = [r for r in rows if r.state not in ("skipped", "failed")]
        self.bytes_total = sum(r.total for r in sized)
        self.bytes_done = sum(r.total if r.state == "done" else min(r.current, r.total) for r in sized)
        self.setToolTip(self.detail_text())
        self.update()

    @property
    def running(self) -> bool:
        return self.finished < self.total

    def title_text(self) -> str:
        if self.running:
            return f"保存中  {self.finished} / {self.total} 件"
        return "完了" if not self.failed else "完了（失敗あり）"

    def detail_text(self) -> str:
        if self.running:
            if self.bytes_total:
                return f"{format_size(self.bytes_done)} / {format_size(self.bytes_total)}"
            return "大きさを確かめています"
        parts = []
        if self.done:
            parts.append(f"{self.done} 件保存")
        if self.skipped:
            parts.append(f"{self.skipped} 件は保存済み")
        if self.failed:
            parts.append(f"{self.failed} 件失敗")
        return "、".join(parts)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        pct = f"{int(self.fraction * 100)}%"

        p.setFont(T.font(12))
        pct_w = p.fontMetrics().horizontalAdvance("100%") + 4
        p.setPen(T.c(T.MUTED))
        p.drawText(QRectF(r.right() - pct_w, 0, pct_w, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, pct)

        p.setFont(T.font(13, QFont.Weight.DemiBold))
        p.setPen(T.c(T.TEXT))
        tw = r.width() - pct_w - 8
        p.drawText(QRectF(0, 0, tw, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.title_text(), Qt.TextElideMode.ElideRight, int(tw)))

        bar = QRectF(0, 28, r.width(), 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.c(T.RAISED))
        p.drawRoundedRect(bar, 3, 3)
        if self.fraction > 0:
            fill = QRectF(bar.left(), bar.top(), max(bar.height(), bar.width() * self.fraction), bar.height())
            color = T.ACCENT if self.running else (T.LOCK if self.failed else T.OK)
            p.setBrush(T.c(color))
            p.drawRoundedRect(fill, 3, 3)

        p.setFont(T.font(11))
        p.setPen(T.c(T.LOCK if (self.failed and not self.running) else T.MUTED))
        p.drawText(QRectF(0, 40, r.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.detail_text(), Qt.TextElideMode.ElideRight, int(r.width())))
        p.end()


class QueuePanel(QWidget):
    open_root = Signal()
    retry_requested = Signal(list)  # [QueueRow]

    def __init__(self):
        super().__init__()
        self.setObjectName("QueuePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(320)
        self.rows: dict[tuple[int, int], QueueRow] = {}
        self.batch: list[tuple[int, int]] = []  # 全体の進み具合を数える対象（保存が止まっている間に足した所から）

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
        self.btn_clear.setToolTip("保存できた行を消します（失敗した行は残します）")
        self.btn_clear.clicked.connect(self.clear_finished)
        head.addWidget(self.btn_clear)
        folder = button("", "ghost")
        folder.setIcon(icons.icon("folder", T.MUTED, 18))
        folder.setToolTip("保存先のフォルダを開く")
        folder.clicked.connect(self.open_root)
        head.addWidget(folder)
        v.addLayout(head)

        self.overall_box = QFrame()
        self.overall_box.setObjectName("OverallBox")
        ob = QVBoxLayout(self.overall_box)
        ob.setContentsMargins(14, 12, 14, 12)
        ob.setSpacing(10)
        self.overall = OverallProgress()
        ob.addWidget(self.overall)
        self.btn_retry = button("", "retry")
        self.btn_retry.setIcon(icons.icon("refresh", T.ACCENT, 16))
        self.btn_retry.clicked.connect(self.retry_failed)
        ob.addWidget(self.btn_retry)
        v.addWidget(self.overall_box)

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

    def add(self, key, item: MediaItem, chat: ChatItem) -> QueueRow:
        if self.active_count == 0:  # 保存が止まっていたら、ここから新しく数え直す
            self.batch = []
        old = self.rows.pop(key, None)
        if old is not None:
            old.deleteLater()
        row = QueueRow(item, chat)
        row.changed = self._update_summary
        row.retry = lambda r=row: self.retry_requested.emit([r])
        self.rows[key] = row
        if key not in self.batch:
            self.batch.append(key)
        self.list.insertWidget(1, row)  # 新しいものを上に
        self._update_summary()
        return row

    def row(self, key) -> QueueRow | None:
        return self.rows.get(key)

    @property
    def failed_rows(self) -> list[QueueRow]:
        return [r for r in self.rows.values() if r.state == "failed"]

    def retry_failed(self) -> None:
        rows = self.failed_rows
        if rows:
            self.retry_requested.emit(rows)

    def clear_finished(self) -> None:
        for key, row in list(self.rows.items()):
            if row.state in ("done", "skipped"):
                self.rows.pop(key)
                row.deleteLater()
        self.batch = [k for k in self.batch if k in self.rows]
        self._update_summary()

    def _update_summary(self) -> None:
        active = sum(1 for r in self.rows.values() if not r.finished)
        self.empty.setVisible(not self.rows)
        self.btn_clear.setVisible(any(r.state in ("done", "skipped") for r in self.rows.values()))
        self.summary.setText(f"残り {active} 件" if active else "")

        batch = [self.rows[k] for k in self.batch if k in self.rows]
        self.overall_box.setVisible(bool(batch))
        self.overall.set_rows(batch)
        failed = len(self.failed_rows)
        self.btn_retry.setText(f"失敗した {failed} 件を再取得")
        self.btn_retry.setVisible(failed > 0)

    def refresh_summary(self) -> None:
        self._update_summary()

    @property
    def active_count(self) -> int:
        return sum(1 for r in self.rows.values() if not r.finished)

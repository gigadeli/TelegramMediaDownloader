"""右側: 保存の進み具合。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QActionGroup, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenu, QScrollArea, QToolButton, QVBoxLayout, QWidget

from ..downloader import Result
from ..media import format_size
from . import icons
from . import theme as T
from .media_view import reveal
from .models import ChatItem, MediaItem
from .widgets import button, label, name_icon

ROW_H = {"detail": 62, "compact": 34}
VIEWS = [("detail", "詳しく（サムネイルと進み具合）"), ("compact", "コンパクト（1 行ずつ）")]
FILTERS = [("all", "すべて"), ("active", "保存中・待機中"), ("done", "完了"), ("problem", "失敗・中止")]
MIN_W, MAX_W = 220, 640


class QueueRow(QWidget):
    def __init__(self, item: MediaItem, chat: ChatItem, view: str = "detail"):
        super().__init__()
        self.item = item
        self.chat = chat
        self.chat_title = chat.title
        self.name = item.name or f"{item.date:%Y%m%d_%H%M%S}_{item.msg_id}{item.ext}"
        self.state = "waiting"  # waiting / running / done / skipped / failed / cancelled
        self.current = 0
        self.total = item.size or 0
        self.detail = "待機中"
        self.path: str | None = None
        self.task = None                 # 保存しているタスク（中止に使う）
        self.cancel_requested = False    # タスクができる前に中止された
        self.force = False               # 保存済みでも保存し直す（「もう一度保存」）
        self.changed = lambda: None      # 状態が変わったら QueuePanel に知らせる
        self.retry = lambda: None        # 失敗・中止した行をクリックしたとき
        self.view = view
        self.setFixedHeight(ROW_H[view])
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._update_tip()

    # ---------------------------------------------------------- 状態

    @property
    def finished(self) -> bool:
        return self.state in ("done", "skipped", "failed", "cancelled")

    @property
    def active(self) -> bool:
        return self.state in ("waiting", "running")

    @property
    def retryable(self) -> bool:
        return self.state in ("failed", "cancelled")

    @property
    def fraction(self) -> float:
        """全体の進み具合に足す、この行の割合（0〜1）。"""
        if self.finished:
            return 1.0
        if self.state == "running" and self.total:
            return min(1.0, self.current / self.total)
        return 0.0

    def matches(self, flt: str) -> bool:
        return {"all": True, "active": self.active, "done": self.state in ("done", "skipped"),
                "problem": self.retryable}[flt]

    def set_view(self, view: str) -> None:
        self.view = view
        self.setFixedHeight(ROW_H[view])
        self.update()

    def start(self, total: int | None) -> None:
        self.state = "running"
        self.total = total or self.total
        self.detail = "保存しています"
        self._changed()

    def progress(self, current: int, total: int) -> None:
        self.current, self.total = current, total or self.total
        self.detail = f"{format_size(current)} / {format_size(self.total)}"
        self._changed()

    def finish(self, r: Result) -> None:
        self.path = str(r.path) if r.path else None
        self.task = None
        if r.status == "done":
            self.state, self.detail = "done", f"保存しました（{format_size(r.size)}）"
            self.current = self.total
        elif r.status == "skipped":
            self.state, self.detail = "skipped", r.reason or "スキップ"
        elif r.status == "cancelled":
            self.state, self.detail = "cancelled", "中止しました"
        else:
            self.state, self.detail = "failed", f"失敗: {r.reason}"
        self._reason = r.reason
        self._update_tip()
        self._changed()

    def cancel(self) -> None:
        """保存を止める。待機中ならすぐ、保存中なら途中のファイルを消して止まる。"""
        if not self.active:
            return
        self.cancel_requested = True
        if self.task is not None and not self.task.done():
            self.task.cancel()
        self.detail = "中止しています…"
        self.update()

    def _changed(self) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor if (self.path or self.retryable)
                       else Qt.CursorShape.ArrowCursor)
        self.update()
        self.changed()

    def _update_tip(self) -> None:
        if self.state == "failed":
            tip = f"{getattr(self, '_reason', None) or '保存できませんでした'}\nクリックするともう一度保存します"
        elif self.state == "cancelled":
            tip = "中止しました。クリックするともう一度保存します"
        elif self.active:
            tip = f"{self.name}\n右端の × で中止できます"
        else:
            tip = self.path or self.detail
        self.setToolTip(tip)

    # ---------------------------------------------------------- 操作

    def action_rect(self) -> QRectF:
        """右端の操作ボタン（中止 × ／ 再取得 ↻）の場所。"""
        r = QRectF(self.rect()).adjusted(4, 3, -4, -3)
        return QRectF(r.right() - 32, r.center().y() - 13, 26, 26)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        on_action = self.action_rect().contains(e.position())
        if self.active and on_action:
            self.cancel()
        elif self.retryable:
            self.retry()
        elif self.path:
            reveal(self.path)

    def mouseMoveEvent(self, e):
        self.update()  # 操作ボタンの上かどうかで色を変える

    # ---------------------------------------------------------- 描画

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(4, 3, -4, -3)
        hover = self.underMouse()
        if hover and (self.path or self.retryable or self.active):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.RAISED))
            p.drawRoundedRect(r, 8, 8)
        if self.view == "compact":
            self._paint_compact(p, r, hover)
        else:
            self._paint_detail(p, r, hover)
        p.end()

    def _action_icon(self, p: QPainter, hover: bool) -> bool:
        """右端の操作ボタンを描く。描いたら True。"""
        ar = self.action_rect()
        pos = self.mapFromGlobal(QCursor.pos())
        over = hover and ar.contains(QPointF(pos))
        if self.retryable:
            icons.paint(p, "refresh", T.ACCENT if hover else T.MUTED, ar.adjusted(4, 4, -4, -4))
            return True
        if self.active and hover:
            if over:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.c(T.LOCK).darker(300))
                p.drawEllipse(ar)
            icons.paint(p, "close", T.LOCK if over else T.MUTED, ar.adjusted(6, 6, -6, -6), 2.0)
            return True
        return False

    def _status_color(self) -> str:
        return {"done": T.OK, "failed": T.LOCK}.get(self.state, T.MUTED)

    def _paint_detail(self, p: QPainter, r: QRectF, hover: bool) -> None:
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
        if self._action_icon(p, hover):
            w -= 30

        p.setFont(T.font(12, QFont.Weight.Medium))
        p.setPen(T.c(T.TEXT if self.state not in ("skipped", "cancelled") else T.MUTED))
        p.drawText(QRectF(tx, r.top() + 8, w, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideMiddle, int(w)))

        p.setFont(T.font(11))
        p.setPen(T.c(self._status_color()))
        p.drawText(QRectF(tx, r.top() + 27, w, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.detail, Qt.TextElideMode.ElideRight, int(w)))

        if self.active:
            self._bar(p, QRectF(tx, r.bottom() - 9, w, 3))

    def _bar(self, p: QPainter, bar: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.c(T.RAISED if self.view == "detail" else T.HOVER))
        p.drawRoundedRect(bar, bar.height() / 2, bar.height() / 2)
        if self.total and self.current:
            done = QRectF(bar.left(), bar.top(), bar.width() * min(1.0, self.current / self.total), bar.height())
            p.setBrush(T.c(T.ACCENT))
            p.drawRoundedRect(done, bar.height() / 2, bar.height() / 2)

    def _paint_compact(self, p: QPainter, r: QRectF, hover: bool) -> None:
        ic = QRectF(r.left() + 8, r.center().y() - 8, 16, 16)
        if self.state == "running":  # 小さな円で進み具合
            p.setPen(QPen(T.c(T.HOVER), 2.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(ic.adjusted(1, 1, -1, -1))
            frac = self.fraction
            if frac > 0:
                pen = QPen(T.c(T.ACCENT), 2.2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawArc(ic.adjusted(1, 1, -1, -1), 90 * 16, -int(360 * 16 * frac))
        else:
            name, color = {"done": ("check", T.OK), "skipped": ("check", T.MUTED), "failed": ("alert", T.LOCK),
                           "cancelled": ("stop", T.MUTED), "waiting": ("clock", T.MUTED)}[self.state]
            icons.paint(p, name, color, ic, 2.0)

        tx = ic.right() + 10
        right = r.right() - 8
        if not self._action_icon(p, hover):
            if self.state == "running":
                side = f"{int(self.fraction * 100)}%"
            else:
                side = {"done": format_size(self.total) if self.total else "保存", "skipped": "保存済み",
                        "failed": "失敗", "cancelled": "中止", "waiting": "待機"}[self.state]
            p.setFont(T.font(11))
            sw = p.fontMetrics().horizontalAdvance(side) + 4
            p.setPen(T.c(self._status_color() if self.state != "running" else T.ACCENT))
            p.drawText(QRectF(right - sw, r.top(), sw, r.height()),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, side)
            right -= sw + 8
        else:
            right -= 34
        w = max(20, right - tx)
        p.setFont(T.font(12))
        p.setPen(T.c(T.TEXT if self.state not in ("skipped", "cancelled") else T.MUTED))
        p.drawText(QRectF(tx, r.top(), w, r.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideMiddle, int(w)))
        if self.state == "running":
            self._bar(p, QRectF(tx, r.bottom() - 3, w, 2))


class OverallProgress(QWidget):
    """今回まとめて保存しているぶんの、全体の進み具合。"""

    H = 58

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.H)
        self.total = self.finished = self.done = self.skipped = self.failed = self.cancelled = 0
        self.fraction = 0.0
        self.bytes_done = self.bytes_total = 0

    def set_rows(self, rows: list[QueueRow]) -> None:
        self.total = len(rows)
        self.finished = sum(r.finished for r in rows)
        self.done = sum(r.state == "done" for r in rows)
        self.skipped = sum(r.state == "skipped" for r in rows)
        self.failed = sum(r.state == "failed" for r in rows)
        self.cancelled = sum(r.state == "cancelled" for r in rows)
        self.fraction = sum(r.fraction for r in rows) / self.total if rows else 0.0
        sized = [r for r in rows if r.state not in ("skipped", "failed", "cancelled")]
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
        if self.failed:
            return "完了（失敗あり）"
        return "完了（中止あり）" if self.cancelled else "完了"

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
        if self.cancelled:
            parts.append(f"{self.cancelled} 件中止")
        return "、".join(parts)

    def _bar_color(self) -> str:
        if self.running:
            return T.ACCENT
        if self.failed:
            return T.LOCK
        return T.MUTED if self.cancelled else T.OK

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
            p.setBrush(T.c(self._bar_color()))
            p.drawRoundedRect(fill, 3, 3)

        p.setFont(T.font(11))
        p.setPen(T.c(T.LOCK if (self.failed and not self.running) else T.MUTED))
        p.drawText(QRectF(0, 40, r.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.detail_text(), Qt.TextElideMode.ElideRight, int(r.width())))
        p.end()


class QueuePanel(QWidget):
    open_root = Signal()
    retry_requested = Signal(list)   # [QueueRow]
    view_changed = Signal(str, str)  # (表示方法, 絞り込み)

    def __init__(self):
        super().__init__()
        self.setObjectName("QueuePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(MIN_W)
        self.setMaximumWidth(MAX_W)
        self.rows: dict[tuple[int, int], QueueRow] = {}
        self.batch: list[tuple[int, int]] = []  # 全体の進み具合を数える対象（保存が止まっている間に足した所から）
        self.view = "detail"
        self.filter = "all"

        v = QVBoxLayout(self)
        v.setContentsMargins(14, 22, 10, 12)
        v.setSpacing(10)

        head = QHBoxLayout()
        head.setContentsMargins(6, 0, 0, 0)
        head.setSpacing(2)
        head.addWidget(label("保存", "heading"))
        head.addSpacing(8)
        self.summary = label("", "muted")
        head.addWidget(self.summary)
        head.addStretch(1)
        self.btn_clear = button("完了を消す", "ghost")
        self.btn_clear.setToolTip("保存できた行を消します（失敗・中止した行は残します）")
        self.btn_clear.clicked.connect(self.clear_finished)
        head.addWidget(self.btn_clear)

        self.btn_view = QToolButton()
        self.btn_view.setIcon(icons.icon("rows", T.MUTED, 18))
        name_icon(self.btn_view, "表示方法と絞り込み")
        self.btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.btn_view)
        menu.addSection("表示")
        self.view_actions = QActionGroup(menu)
        for key, text in VIEWS:
            a = menu.addAction(text)
            a.setCheckable(True)
            a.setChecked(key == self.view)
            a.setData(key)
            self.view_actions.addAction(a)
        menu.addSection("絞り込み")
        self.filter_actions = QActionGroup(menu)
        for key, text in FILTERS:
            a = menu.addAction(text)
            a.setCheckable(True)
            a.setChecked(key == self.filter)
            a.setData(key)
            self.filter_actions.addAction(a)
        self.view_actions.triggered.connect(lambda a: self.set_view(a.data()))
        self.filter_actions.triggered.connect(lambda a: self.set_filter(a.data()))
        self.btn_view.setMenu(menu)
        head.addWidget(self.btn_view)

        folder = QToolButton()
        folder.setIcon(icons.icon("folder", T.MUTED, 18))
        name_icon(folder, "保存先のフォルダを開く")
        folder.setCursor(Qt.CursorShape.PointingHandCursor)
        folder.clicked.connect(self.open_root)
        head.addWidget(folder)
        v.addLayout(head)

        self.overall_box = QFrame()
        self.overall_box.setObjectName("OverallBox")
        ob = QVBoxLayout(self.overall_box)
        ob.setContentsMargins(14, 12, 14, 12)
        ob.setSpacing(8)
        self.overall = OverallProgress()
        ob.addWidget(self.overall)
        self.btn_retry = button("", "retry")
        self.btn_retry.setIcon(icons.icon("refresh", T.ACCENT, 16))
        self.btn_retry.setToolTip("失敗・中止したファイルをもう一度保存します")
        self.btn_retry.clicked.connect(self.retry_failed)
        ob.addWidget(self.btn_retry)
        self.btn_stop = button("残りを中止", "stop")
        self.btn_stop.setIcon(icons.icon("stop", T.MUTED, 16))
        self.btn_stop.setToolTip("保存中・待機中のものをすべて止めます。途中まで受け取ったファイルは消します")
        self.btn_stop.clicked.connect(self.cancel_all)
        ob.addWidget(self.btn_stop)
        v.addWidget(self.overall_box)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(0)
        self.empty = label("", "faint", wrap=True)
        self.empty.setContentsMargins(6, 4, 6, 0)
        self.list.addWidget(self.empty)
        self.list.addStretch(1)
        self.scroll.setWidget(holder)
        v.addWidget(self.scroll, 1)
        self._update_summary()

    # ---------------------------------------------------------- 行

    def add(self, key, item: MediaItem, chat: ChatItem) -> QueueRow:
        if self.active_count == 0:  # 保存が止まっていたら、ここから新しく数え直す
            self.batch = []
        old = self.rows.pop(key, None)
        if old is not None:
            old.deleteLater()
        row = QueueRow(item, chat, self.view)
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

    @property
    def retryable_rows(self) -> list[QueueRow]:
        return [r for r in self.rows.values() if r.retryable]

    def retry_failed(self) -> None:
        rows = self.retryable_rows
        if rows:
            self.retry_requested.emit(rows)

    def cancel_all(self) -> None:
        for r in list(self.rows.values()):
            r.cancel()

    def reset(self) -> None:
        """すべての行を消す（ログアウトしたとき）。"""
        for row in self.rows.values():
            row.deleteLater()
        self.rows, self.batch = {}, []
        self._update_summary()

    def clear_finished(self) -> None:
        for key, row in list(self.rows.items()):
            if row.state in ("done", "skipped"):
                self.rows.pop(key)
                row.deleteLater()
        self.batch = [k for k in self.batch if k in self.rows]
        self._update_summary()

    # ---------------------------------------------------------- 表示方法

    def set_view(self, view: str) -> None:
        if view not in ROW_H:
            view = "detail"
        self.view = view
        for a in self.view_actions.actions():
            a.setChecked(a.data() == view)
        for r in self.rows.values():
            r.set_view(view)
        self.view_changed.emit(self.view, self.filter)

    def set_filter(self, flt: str) -> None:
        if flt not in dict(FILTERS):
            flt = "all"
        self.filter = flt
        for a in self.filter_actions.actions():
            a.setChecked(a.data() == flt)
        self.btn_view.setIcon(icons.icon("rows", T.MUTED if flt == "all" else T.ACCENT, 18))
        self._update_summary()
        self.view_changed.emit(self.view, self.filter)

    # ---------------------------------------------------------- 表示の更新

    def _update_summary(self) -> None:
        active = sum(1 for r in self.rows.values() if not r.finished)
        shown = 0
        for r in self.rows.values():
            ok = r.matches(self.filter)
            if r.isHidden() == ok:
                r.setVisible(ok)
            shown += ok
        if not self.rows:
            self.empty.setText("選んだメディアを保存すると、ここに進み具合が表示されます。"
                               "クリックすると保存先のフォルダが開きます。")
        else:
            self.empty.setText(f"「{dict(FILTERS)[self.filter]}」に当てはまる項目はありません。")
        self.empty.setVisible(shown == 0)
        self.btn_clear.setVisible(any(r.state in ("done", "skipped") for r in self.rows.values()))
        self.summary.setText(f"残り {active} 件" if active else "")

        batch = [self.rows[k] for k in self.batch if k in self.rows]
        retry = len(self.retryable_rows)
        # 再取得は今回の分に限らないので、進み具合を出さないときも枠は残す
        self.overall_box.setVisible(bool(batch) or retry > 0)
        self.overall.setVisible(bool(batch))
        self.overall.set_rows(batch)
        self.btn_retry.setText(f"{retry} 件を再取得")
        self.btn_retry.setVisible(retry > 0)
        self.btn_stop.setVisible(active > 0)

    def refresh_summary(self) -> None:
        self._update_summary()

    @property
    def active_count(self) -> int:
        return sum(1 for r in self.rows.values() if not r.finished)

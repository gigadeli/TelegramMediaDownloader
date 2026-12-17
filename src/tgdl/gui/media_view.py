"""中央: 選んだチャットのメディアをサムネイルで並べる。"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, time as dtime, timedelta

from PySide6.QtCore import (
    QAbstractListModel,
    QDate,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QFont, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QCalendarWidget,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from ..media import format_size
from . import icons
from . import theme as T
from .core import Core
from .models import FILTERS, KIND_LABEL, ChatItem, MediaItem, fmt_day, fmt_duration
from .widgets import ElidedLabel, button, chip, label, name_icon, spawn

PAGE = 60
ALBUM_MAX = 10  # 1 つのアルバムに入る最大件数
HINT = ("クリックで選択。ドラッグや Shift+クリックでまとめて選べます。ダブルクリックで拡大。\n"
        "キーボードでは 矢印と Space で選択、Enter で拡大、Ctrl+S で保存。")
START = ("チャットを選んでください",
         "左の一覧から選ぶと、写真や動画がここに並びます。保存制限のあるチャットには鍵の印が付いています。")
TILE_TARGET = 196   # 大きいタイル
TILE_SMALL = 116    # 小さいタイル（サムネイルだけ）
LIST_H = 66         # 一覧（1 行ずつ）
GAP = 3
VIEW_MODES = [("large", "grid", "大きいタイル"), ("small", "grid_small", "小さいタイル（サムネイルだけ）"),
              ("list", "list", "1 行ずつの一覧（名前・日時・大きさ）")]
FADE_S = 0.22


# ====================================================================== モデル

class MediaModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items: list[MediaItem] = []
        self._pos: dict[tuple[int, int], int] = {}

    def clear(self) -> None:
        self.beginResetModel()
        self.items, self._pos = [], {}
        self.endResetModel()

    def append(self, new: list[MediaItem]) -> None:
        new = [i for i in new if i.key not in self._pos]
        if not new:
            return
        start = len(self.items)
        self.beginInsertRows(QModelIndex(), start, start + len(new) - 1)
        for i, item in enumerate(new, start):
            self._pos[item.key] = i
            self.items.append(item)
        self.endInsertRows()
        self._number_albums()

    def _number_albums(self) -> None:
        groups: dict[int, list[MediaItem]] = {}
        for it in self.items:
            if it.grouped_id:
                groups.setdefault(it.grouped_id, []).append(it)
        for members in groups.values():
            members.sort(key=lambda m: m.msg_id)
            for n, m in enumerate(members, 1):
                m.album_index, m.album_count = n, len(members)

    def changed(self, item: MediaItem) -> None:
        row = self._pos.get(item.key)
        if row is not None:
            i = self.index(row)
            self.dataChanged.emit(i, i)

    def find(self, key) -> MediaItem | None:
        row = self._pos.get(key)
        return self.items[row] if row is not None else None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return item
        if role == Qt.ItemDataRole.AccessibleTextRole:
            # 読み上げソフト用の 1 行（タイルは絵で描くので、ここで中身を言葉にする）
            parts = [item.name or KIND_LABEL.get(item.kind, item.kind),
                     f"{item.date:%Y/%m/%d %H:%M}", format_size(item.size) if item.size else ""]
            state = dl_state(item)
            if state:
                parts.append(_state_text(item, state))
                if state == "failed":
                    parts.append((item.extra.get("dl") or {}).get("reason") or "")
            return "、".join(p for p in parts if p)
        if role == Qt.ItemDataRole.ToolTipRole:
            parts = [KIND_LABEL.get(item.kind, item.kind), item.date.strftime("%Y-%m-%d %H:%M"), format_size(item.size)]
            if item.name:
                parts.insert(0, item.name)
            tip = "\n".join(parts)
            st = item.extra.get("dl") or {}
            if item.saved_path:
                tip += f"\n\n保存済み: {item.saved_path}"
            elif st.get("state") == "failed":
                tip += f"\n\n前回は保存できませんでした: {st.get('reason') or ''}"
            if item.text:
                tip += "\n\n" + item.text[:200]
            return tip
        return None


# ====================================================================== タイル

def _draw_cover(p: QPainter, pm: QPixmap, r: QRectF) -> None:
    w, h = pm.width(), pm.height()
    if not w or not h:
        return
    scale = max(r.width() / w, r.height() / h)
    sw, sh = r.width() / scale, r.height() / scale
    p.drawPixmap(r, pm, QRectF((w - sw) / 2, (h - sh) / 2, sw, sh))


def _badge(p: QPainter, x: float, y: float, text: str, icon: str | None = None, *, color=T.TEXT,
           fill=None, anchor_right: bool = False, anchor_bottom: bool = True) -> QRectF:
    p.setFont(T.font(11, QFont.Weight.DemiBold))
    fm = p.fontMetrics()
    iw = 12 if icon else 0
    w = fm.horizontalAdvance(text) + 14 + (iw + (4 if text else 0))
    h = 20
    bx = x - w if anchor_right else x
    by = y - h if anchor_bottom else y
    rect = QRectF(bx, by, w, h)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(T.c(fill) if fill else T.c("#0C0D10", 200))
    p.drawRoundedRect(rect, 10, 10)
    tx = bx + 7
    if icon:
        icons.paint(p, icon, color, QRectF(tx, by + 4, 12, 12), 2.2)
        tx += iw + 4
    p.setPen(T.c(color))
    p.drawText(QRectF(tx, by, w, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
    return rect


def dl_state(item: MediaItem) -> str | None:
    """一覧に出す保存の状態: saved / failed / running / waiting / None。"""
    st = item.extra.get("dl")
    if st and st.get("state") in ("running", "waiting"):
        return st["state"]
    if item.saved_path:
        return "saved"
    if st and st.get("state") == "failed":
        return "failed"
    return None


# 状態ごとの見せ方: (文字, 印, 文字色, 地の色)
STATE_STYLE = {
    "saved": ("保存済み", "check", "#0E2A1B", T.OK),
    "failed": ("失敗", "alert", "#2A0F0D", T.LOCK),
    "running": ("保存中", None, T.ON_ACCENT, T.ACCENT),
    "waiting": ("待機中", "clock", T.TEXT, "#3A3F4A"),
}


def _state_text(item: MediaItem, state: str) -> str:
    text = STATE_STYLE[state][0]
    if state == "running":
        frac = item.extra.get("dl", {}).get("frac") or 0
        text = f"保存中 {int(frac * 100)}%"
    return text


def _paint_ring(p: QPainter, r: QRectF, color: str) -> None:
    p.setPen(QPen(T.c(color), 2.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(r.adjusted(1.25, 1.25, -1.25, -1.25), T.RADIUS_TILE - 1, T.RADIUS_TILE - 1)


def _paint_thumb(p: QPainter, r: QRectF, item: MediaItem, grid: "MediaGrid", placeholder) -> None:
    blur = item.extra.get("blur")
    sharp = item.thumb if item.thumb_sharp else None
    if blur is not None:
        _draw_cover(p, blur, r)
    if sharp is not None:
        t0 = item.extra.get("fade")
        alpha = 1.0 if t0 is None else min(1.0, (time.monotonic() - t0) / FADE_S)
        if alpha < 1.0:
            grid.keep_animating()
        p.setOpacity(alpha)
        _draw_cover(p, sharp, r)
        p.setOpacity(1.0)
    if blur is None and sharp is None:
        placeholder(p, r, item)


class TileDelegate(QStyledItemDelegate):
    def __init__(self, grid: "MediaGrid"):
        super().__init__(grid)
        self.grid = grid

    def sizeHint(self, option, index):
        if self.grid.mode == "list":
            return QSize(max(200, self.grid.viewport().width() - 1), LIST_H)
        return self.grid.gridSize()

    def paint(self, p: QPainter, option, index):
        item: MediaItem = index.data(Qt.ItemDataRole.UserRole)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.grid.mode == "list":
            self._paint_row(p, QRectF(option.rect), item, selected, hover)
        else:
            self._paint_tile(p, QRectF(option.rect), item, selected, hover, small=self.grid.mode == "small")
        if option.state & QStyle.StateFlag.State_HasFocus and self.grid.kbd_focus:
            # キーボードで動かしている「今の位置」。選択（琥珀）・保存済み（緑）・失敗（赤）と別の白い枠
            pen = QPen(T.c(T.TEXT), 2)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            fr = QRectF(option.rect).adjusted(1, 1, -1, -1)
            if self.grid.mode == "list":
                fr = fr.adjusted(0, 1, -4, -1)
            p.drawRoundedRect(fr, T.RADIUS_TILE + 1, T.RADIUS_TILE + 1)
        p.restore()

    # ---------------------------------------------------------- タイル

    def _paint_tile(self, p: QPainter, rect: QRectF, item: MediaItem, selected: bool, hover: bool, *, small: bool):
        gap = 2 if small else GAP
        r = rect.adjusted(gap, gap, -gap, -gap)
        state = dl_state(item)
        clip = QPainterPath()
        clip.addRoundedRect(r, T.RADIUS_TILE, T.RADIUS_TILE)
        p.setClipPath(clip)
        p.fillRect(r, T.c(T.RAISED))
        _paint_thumb(p, r, item, self.grid, self._placeholder)

        # 保存済みは少し暗くして「もう済んだ」ことが一目で分かるように
        if state == "saved" and not selected:
            p.fillRect(r, T.c("#000000", 105))
        elif state == "failed":
            p.fillRect(r, T.c(T.LOCK, 38))

        pad = 6 if small else 8
        x0, y1 = r.left() + pad, r.bottom() - pad
        if not small:
            # 種類の印（左下）
            if item.kind in ("video", "video_note"):
                _badge(p, x0, y1, fmt_duration(item.duration), "play")
            elif item.kind == "animation":
                _badge(p, x0, y1, "GIF")
            elif item.kind == "document" and (item.extra.get("blur") is not None or item.thumb_sharp):
                _badge(p, x0, y1, (item.ext or "").lstrip(".").upper() or "FILE")
            if item.album_count > 1:
                _badge(p, r.right() - 8, r.top() + 8, f"{item.album_index}/{item.album_count}",
                       anchor_right=True, anchor_bottom=False)
        elif item.kind in ("video", "video_note", "animation"):
            icons.paint(p, "play", "#FFFFFF", QRectF(x0, y1 - 14, 14, 14))

        # 保存の状態（右下）。小さいタイルでは丸い印だけ
        if state:
            label_text, icon, fg, bg = STATE_STYLE[state]
            if small:
                dot = QRectF(r.right() - pad - 20, y1 - 20, 20, 20)
                p.setPen(Qt.PenStyle.NoPen)
                if state == "running":  # 進み具合の輪
                    frac = item.extra.get("dl", {}).get("frac") or 0
                    p.setBrush(T.c("#0C0D10", 210))
                    p.drawEllipse(dot)
                    ring = dot.adjusted(3, 3, -3, -3)
                    p.setPen(QPen(T.c(T.HOVER), 2.4))
                    p.drawEllipse(ring)
                    pen = QPen(T.c(T.ACCENT), 2.4)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.setPen(pen)
                    p.drawArc(ring, 90 * 16, -int(360 * 16 * frac))
                    icon = None
                else:
                    p.setBrush(T.c(bg))
                    p.drawEllipse(dot)
                if icon:
                    icons.paint(p, icon, fg, dot.adjusted(4, 4, -4, -4), 2.6)
            else:
                _badge(p, r.right() - 8, y1, _state_text(item, state), icon, color=fg, fill=bg, anchor_right=True)
            if state == "running":
                frac = item.extra.get("dl", {}).get("frac") or 0
                bar = QRectF(r.left(), r.bottom() - 4, r.width(), 4)
                p.fillRect(bar, T.c("#000000", 150))
                p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * frac, bar.height()), T.c(T.ACCENT))
        elif hover and item.size and not small:
            _badge(p, r.right() - 8, y1, format_size(item.size), anchor_right=True)

        # 選択
        if selected:
            p.fillRect(r, T.c(T.ACCENT, 34))
        elif hover:
            p.fillRect(r, T.c("#FFFFFF", 14))
        p.setClipping(False)
        if selected:
            _paint_ring(p, r, T.ACCENT)
        elif state in ("saved", "failed"):
            _paint_ring(p, r, STATE_STYLE[state][3])
        dsz = 18 if small else 22
        dot = QRectF(r.left() + pad, r.top() + pad, dsz, dsz)
        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.ACCENT))
            p.drawEllipse(dot)
            icons.paint(p, "check", T.ON_ACCENT, dot.adjusted(4, 4, -4, -4), 2.8)
        elif hover:
            p.setPen(QPen(T.c("#FFFFFF", 225), 1.6))
            p.setBrush(T.c("#000000", 70))
            p.drawEllipse(dot.adjusted(1, 1, -1, -1))

    # ---------------------------------------------------------- 一覧の 1 行

    def _paint_row(self, p: QPainter, rect: QRectF, item: MediaItem, selected: bool, hover: bool):
        r = rect.adjusted(0, 2, -4, -2)
        state = dl_state(item)
        if selected or hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.ACCENT, 30) if selected else T.c("#FFFFFF", 10))
            p.drawRoundedRect(r, 8, 8)
        # 状態の縦線（左端）
        if state in ("saved", "failed", "running"):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(STATE_STYLE[state][3]))
            p.drawRoundedRect(QRectF(r.left(), r.top() + 8, 3, r.height() - 16), 1.5, 1.5)

        # 選択の丸
        dot = QRectF(r.left() + 14, r.center().y() - 10, 20, 20)
        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.ACCENT))
            p.drawEllipse(dot)
            icons.paint(p, "check", T.ON_ACCENT, dot.adjusted(4, 4, -4, -4), 2.8)
        else:
            p.setPen(QPen(T.c(T.TEXT if hover else T.MUTED), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(dot.adjusted(1, 1, -1, -1))

        th = QRectF(dot.right() + 12, r.top() + 5, r.height() - 10, r.height() - 10)
        clip = QPainterPath()
        clip.addRoundedRect(th, 6, 6)
        p.save()
        p.setClipPath(clip)
        p.fillRect(th, T.c(T.RAISED))
        _paint_thumb(p, th, item, self.grid, self._mini_placeholder)
        if state == "saved":
            p.fillRect(th, T.c("#000000", 90))
        p.restore()
        if item.kind in ("video", "video_note", "animation"):
            icons.paint(p, "play", "#FFFFFF", QRectF(th.left() + 4, th.bottom() - 16, 12, 12))

        # 右端: 状態
        right = r.right() - 12
        if state:
            _, icon, fg, bg = STATE_STYLE[state]
            box = _badge(p, right, r.center().y() + 11, _state_text(item, state), icon, color=fg, fill=bg,
                         anchor_right=True)
            right = box.left() - 12

        tx = th.right() + 14
        tw = max(40, right - tx)
        title = item.name or (item.text.strip().splitlines()[0] if item.text.strip() else "") or \
            f"{KIND_LABEL.get(item.kind, item.kind)} #{item.msg_id}"
        p.setFont(T.font(13, QFont.Weight.Medium))
        p.setPen(T.c(T.MUTED if state == "saved" and not selected else T.TEXT))
        p.drawText(QRectF(tx, r.top() + 12, tw, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(tw)))
        meta = [KIND_LABEL.get(item.kind, item.kind)]
        if item.kind in ("video", "video_note", "voice", "audio") and item.duration:
            meta[0] += f" {fmt_duration(item.duration)}"
        meta.append(f"{item.date:%Y/%m/%d %H:%M}")
        if item.size:
            meta.append(format_size(item.size))
        if item.album_count > 1:
            meta.append(f"アルバム {item.album_index}/{item.album_count}")
        if state == "failed":
            reason = item.extra.get("dl", {}).get("reason")
            if reason:
                meta.append(reason)
        p.setFont(T.font(12))
        p.setPen(T.c(T.LOCK if state == "failed" else T.MUTED))
        p.drawText(QRectF(tx, r.top() + 34, tw, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText("    ".join(meta), Qt.TextElideMode.ElideRight, int(tw)))
        if state == "running":
            frac = item.extra.get("dl", {}).get("frac") or 0
            bar = QRectF(tx, r.bottom() - 6, tw, 3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.RAISED))
            p.drawRoundedRect(bar, 1.5, 1.5)
            p.setBrush(T.c(T.ACCENT))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * frac, bar.height()), 1.5, 1.5)

    def _mini_placeholder(self, p: QPainter, r: QRectF, item: MediaItem) -> None:
        icon = {"audio": "music", "voice": "mic"}.get(item.kind, "file")
        icons.paint(p, icon, T.FAINT, r.adjusted(r.width() * 0.28, r.height() * 0.28, -r.width() * 0.28, -r.height() * 0.28))

    def _placeholder(self, p: QPainter, r: QRectF, item: MediaItem) -> None:
        if r.width() < 150:
            self._mini_placeholder(p, r, item)
            return
        icon = {"audio": "music", "voice": "mic"}.get(item.kind, "file")
        cx = r.center().x()
        icons.paint(p, icon, T.FAINT, QRectF(cx - 16, r.top() + r.height() * 0.24, 32, 32), 1.5)
        ext = (item.ext or "").lstrip(".").upper()
        p.setPen(T.c(T.MUTED))
        p.setFont(T.font(18, QFont.Weight.DemiBold))
        top = r.top() + r.height() * 0.24 + 40
        if item.kind == "voice":
            ext = fmt_duration(item.duration) or "ボイス"
        p.drawText(QRectF(r.left(), top, r.width(), 26), Qt.AlignmentFlag.AlignCenter, ext or "FILE")
        if item.name:
            p.setFont(T.font(11))
            p.setPen(T.c(T.MUTED))
            fm = p.fontMetrics()
            name = fm.elidedText(item.name, Qt.TextElideMode.ElideMiddle, int(r.width() - 20))
            p.drawText(QRectF(r.left() + 10, top + 28, r.width() - 20, 18), Qt.AlignmentFlag.AlignCenter, name)


# ====================================================================== グリッド

class MediaGrid(QListView):
    near_end = Signal()
    open_requested = Signal(QModelIndex)  # Enter で拡大表示

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setSpacing(0)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QListView.SelectionMode.MultiSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(40)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setDragEnabled(False)
        self.setAutoScroll(False)  # ドラッグ中のスクロールは自前（_autoscroll_tick）で行う
        self.mode = "large"
        self.kbd_focus = False  # キーボードで操作中だけ「今の位置」の枠を出す
        self.setItemDelegate(TileDelegate(self))
        self.setGridSize(QSize(TILE_TARGET, TILE_TARGET))

        # 上に出る日付（スクロール中の位置がわかるように）
        self.date_pill = QLabel(self.viewport())
        self.date_pill.setStyleSheet(
            f"background: rgba(12,13,16,215); color:{T.TEXT};"
            "border-radius:13px; padding:4px 12px; font-weight:600; font-size:12px;"
        )
        self.date_pill.hide()

        self._anim = QTimer(self, interval=16, timeout=self._tick)
        self._animating = False
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

        # まとめて選択の状態
        self._anchor: int | None = None   # Shift+クリックの起点
        self._drag: dict | None = None
        self._drag_pos = QPoint()
        self._autoscroll = QTimer(self, interval=30, timeout=self._autoscroll_tick)

    def keep_animating(self) -> None:
        self._animating = True
        if not self._anim.isActive():
            self._anim.start()

    def _tick(self) -> None:
        if not self._animating:
            self._anim.stop()
        self._animating = False
        self.viewport().update()

    def set_mode(self, mode: str) -> None:
        """表示方法を変える: large（大きいタイル）/ small（小さいタイル）/ list（1 行ずつ）。"""
        if mode not in ("large", "small", "list"):
            mode = "large"
        self.mode = mode
        if mode == "list":
            self.setViewMode(QListView.ViewMode.ListMode)
            self.setFlow(QListView.Flow.TopToBottom)
            self.setWrapping(False)
            self.setGridSize(QSize())
            self.setUniformItemSizes(False)
        else:
            self.setViewMode(QListView.ViewMode.IconMode)
            self.setFlow(QListView.Flow.LeftToRight)
            self.setWrapping(True)
            self.setUniformItemSizes(True)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(0)
        self._fit()
        self.doItemsLayout()
        self.update_date_pill()

    def _fit(self) -> None:
        w = self.viewport().width()
        if self.mode == "list":
            self.scheduleDelayedItemsLayout()  # 行の幅を表示領域に合わせ直す
            return
        target = TILE_SMALL if self.mode == "small" else TILE_TARGET
        cols = max(2, round(w / target))
        side = (w - 1) // cols  # ぴったりだと折り返しが 1 列減るので 1px 余らせる
        if self.gridSize().width() != side:
            self.setGridSize(QSize(side, side))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()
        self.update_date_pill()

    def _on_scroll(self, value: int) -> None:
        self.update_date_pill()
        bar = self.verticalScrollBar()
        step = LIST_H if self.mode == "list" else self.gridSize().height()
        if bar.maximum() - value < step * 3:
            self.near_end.emit()

    def update_date_pill(self) -> None:
        idx = self.indexAt(QPoint(GAP + 4, GAP + 4))
        if not idx.isValid():
            idx = self.model().index(0, 0) if self.model() and self.model().rowCount() else QModelIndex()
        item = idx.data(Qt.ItemDataRole.UserRole) if idx.isValid() else None
        if item is None:
            self.date_pill.hide()
            return
        self.date_pill.setText(fmt_day(item.date))
        self.date_pill.adjustSize()
        self.date_pill.move((self.viewport().width() - self.date_pill.width()) // 2, 12)
        self.date_pill.show()
        self.date_pill.raise_()

    def selected_items(self) -> list[MediaItem]:
        return [self.model().items[r] for r in sorted(self.selected_rows())]

    # ---------------------------------------------------------- まとめて選択
    # クリック       : 1 件を選ぶ／外す
    # Shift+クリック : 前にクリックしたタイルから、ここまでをすべて選ぶ
    # ドラッグ       : 押したタイルから今のタイルまでを、押したタイルと同じ状態（選ぶ／外す）にそろえる。
    #                  上下の端に寄せると自動でスクロールする
    # Esc            : 選択を解除（Ctrl+A で全選択は Qt 標準）

    def selected_rows(self) -> set[int]:
        return {i.row() for i in self.selectionModel().selectedIndexes()}

    def set_rows(self, rows: set[int]) -> None:
        """選択をまとめて置き換える（1 件ずつ選ぶより速く、通知も 1 回で済む）。"""
        sel = QItemSelection()
        m = self.model()
        for first, last in _runs(sorted(rows)):
            sel.select(m.index(first), m.index(last))
        self.selectionModel().select(sel, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def select_rows(self, rows) -> None:
        self.set_rows(self.selected_rows() | set(rows))

    def _row_at(self, pos: QPoint, *, clamp: bool = False) -> int | None:
        idx = self.indexAt(pos)
        if idx.isValid():
            return idx.row()
        if clamp and self.model() and self.model().rowCount():
            # 最後のタイルより下・右の空白にいるときは、最後のタイルとみなす
            last = self.model().rowCount() - 1
            rect = self.visualRect(self.model().index(last))
            if pos.y() > rect.bottom() or (pos.y() >= rect.top() and pos.x() > rect.right()):
                return last
        return None

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            e.accept()  # 右クリックで選択が変わらないように（メニューは別に出る）
            return
        self._set_kbd_focus(False)
        row = self._row_at(e.position().toPoint())
        if row is None:
            return
        # 「現在の位置」は動かさない（動かすと Qt がそのタイルまで自動でスクロールし、
        #  ダブルクリックやドラッグの途中で画面がずれる）
        self.setFocus()
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier and self._anchor is not None:
            lo, hi = sorted((self._anchor, row))
            self.select_rows(range(lo, hi + 1))
            return
        base = self.selected_rows()
        self._drag = {"start": row, "last": None, "select": row not in base, "base": base}
        self._anchor = row
        self._drag_to_row(row)

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self._drag_pos = e.position().toPoint()
            row = self._row_at(self._drag_pos, clamp=True)
            if row is not None:
                self._drag_to_row(row)
            edge = 48
            y = self._drag_pos.y()
            if y < edge or y > self.viewport().height() - edge:
                if not self._autoscroll.isActive():
                    self._autoscroll.start()
            else:
                self._autoscroll.stop()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        # 左ボタンは選択を自分で扱うので、Qt 標準の「離したときの選択処理」は通さない
        self._drag = None
        self._autoscroll.stop()
        if e.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        row = self._row_at(e.position().toPoint())
        if e.button() == Qt.MouseButton.LeftButton and row is not None:
            self.doubleClicked.emit(self.model().index(row))

    def keyPressEvent(self, e):
        self._set_kbd_focus(True)
        if e.key() == Qt.Key.Key_Escape:
            self.clearSelection()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers():
            if self.currentIndex().isValid():
                self.open_requested.emit(self.currentIndex())
            return
        super().keyPressEvent(e)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        if e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self._set_kbd_focus(True)
            if not self.currentIndex().isValid() and self.model() and self.model().rowCount():
                # 見えている最初のタイルから始める（選択は変えない）
                first = self.indexAt(QPoint(GAP + 4, GAP + 4))
                if not first.isValid():
                    first = self.model().index(0)
                self.selectionModel().setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.viewport().update()

    def _set_kbd_focus(self, on: bool) -> None:
        if self.kbd_focus != on:
            self.kbd_focus = on
            self.viewport().update()

    def _drag_to_row(self, row: int) -> None:
        d = self._drag
        if d is None or row == d["last"]:
            return
        d["last"] = row
        lo, hi = sorted((d["start"], row))
        span = set(range(lo, hi + 1))
        self.set_rows(d["base"] | span if d["select"] else d["base"] - span)

    def _autoscroll_tick(self) -> None:
        if self._drag is None:
            self._autoscroll.stop()
            return
        y, h = self._drag_pos.y(), self.viewport().height()
        # 端に近いほど速く
        step = -max(4, (48 - y) // 2) if y < 48 else max(4, (y - (h - 48)) // 2)
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + step)
        row = self._row_at(self._drag_pos, clamp=True)
        if row is not None:
            self._drag_to_row(row)


def _drop_cut_album(items: list[MediaItem]) -> list[MediaItem]:
    """ページの最後がアルバムの途中かもしれないときは、そのアルバムを次のページに回す。

    途中で切れたまま並べると、「アルバムをすべて選択」で残りが漏れ、「2/4」の総数も違ってしまう。
    """
    gid = items[-1].grouped_id
    if not gid:
        return items
    cut = next(i for i, it in enumerate(items) if it.grouped_id == gid)
    return items[:cut] if 0 < cut and len(items) - cut <= ALBUM_MAX else items


def _runs(rows: list[int]):
    """[1,2,3,7,8] → (1,3), (7,8)"""
    if not rows:
        return
    start = prev = rows[0]
    for r in rows[1:]:
        if r != prev + 1:
            yield start, prev
            start = r
        prev = r
    yield start, prev


# ====================================================================== 画面

class _Empty(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.addStretch(2)
        self.title = label("", "heading")
        self.body = label("", "muted", wrap=True)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.setMaximumWidth(420)
        v.addWidget(self.title, alignment=Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(6)
        v.addWidget(self.body, alignment=Qt.AlignmentFlag.AlignHCenter)
        v.addStretch(3)

    def set(self, title: str, body: str = "") -> None:
        self.title.setText(title)
        self.body.setText(body)
        self.body.setVisible(bool(body))


class MediaView(QWidget):
    save_requested = Signal(object, list)      # (ChatItem, [MediaItem])
    preview_requested = Signal(object)         # MediaItem
    error = Signal(str)
    view_mode_changed = Signal(str)

    def __init__(self, core: Core | None):
        super().__init__()
        self.core = core
        self.chat: ChatItem | None = None
        self.kinds: tuple[str, ...] | None = None
        self.until: datetime | None = None
        self.search_text: str | None = None
        self._gen = 0
        self._loading = False
        self._has_more = False
        self._offset_id = 0
        self._tasks: set[asyncio.Task] = set()

        self.setObjectName("Main")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 22, 22, 0)
        v.setSpacing(14)

        # 見出し
        head = QHBoxLayout()
        head.setSpacing(12)
        self.title = ElidedLabel("チャットを選んでください", "title")
        self.lock = label("保存制限あり", "lockpill")
        self.lock.hide()
        self.count = label("", "muted")
        head.addWidget(self.title)
        head.addWidget(self.lock, alignment=Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        head.addWidget(self.count)
        seg = QWidget()
        seg.setObjectName("SegGroup")
        seg.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(3, 3, 3, 3)
        sl.setSpacing(2)
        self.view_group = QButtonGroup(self)
        for mode, icon_name, tip in VIEW_MODES:
            b = QToolButton()
            b.setProperty("seg", True)
            b.setCheckable(True)
            b.setChecked(mode == "large")
            b.setIcon(icons.icon(icon_name, T.MUTED, 17, active=T.TEXT))
            name_icon(b, f"表示: {tip}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.mode = mode
            self.view_group.addButton(b)
            sl.addWidget(b)
        head.addWidget(seg)
        self.btn_reload = QToolButton()
        self.btn_reload.setIcon(icons.icon("refresh", T.MUTED, 18))
        name_icon(self.btn_reload, "読み込み直す")
        self.btn_reload.clicked.connect(self.reload)
        head.addWidget(self.btn_reload)
        v.addLayout(head)

        # 絞り込み
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.kind_group = QButtonGroup(self)
        for i, (text, kinds) in enumerate(FILTERS):
            b = chip(text)
            b.setChecked(i == 0)
            b.kinds = kinds
            self.kind_group.addButton(b)
            bar.addWidget(b)
        bar.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("本文を検索して Enter")
        self.search.setAccessibleName("本文を検索")
        self.search.setToolTip("本文を検索（入力して Enter）")
        self.search.setMinimumWidth(120)
        self.search.setMaximumWidth(240)
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", T.MUTED, 16), QLineEdit.ActionPosition.LeadingPosition)
        bar.addWidget(self.search)
        bar.addSpacing(6)

        self.btn_date = QToolButton()
        self.btn_date.setIcon(icons.icon("calendar", T.MUTED, 16))
        self.btn_date.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_date.setProperty("chip", True)
        self.btn_date.setStyleSheet("padding: 5px 10px; border-radius: 14px;")
        self.btn_date.setCheckable(True)
        self.btn_date.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_date.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.btn_date)
        self.calendar = QCalendarWidget()
        for obj, text in (("qt_calendar_prevmonth", "前の月"), ("qt_calendar_nextmonth", "次の月")):
            if (nav := self.calendar.findChild(QToolButton, obj)) is not None:
                name_icon(nav, text)
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setMaximumDate(QDate.currentDate())
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(self.calendar)
        menu.addAction(wa)
        self.act_clear_date = QAction("日付の指定をやめる", menu)
        menu.addAction(self.act_clear_date)
        self._update_date()
        self.btn_date.setMenu(menu)
        bar.addWidget(self.btn_date)
        v.addLayout(bar)

        # 本体
        self.stack = QStackedWidget()
        self.model = MediaModel()
        self.grid = MediaGrid()
        self.grid.setModel(self.model)
        self.empty = _Empty()
        self.empty.set(*START)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.grid)
        v.addWidget(self.stack, 1)

        # 選択バー
        sel = QWidget()
        sel.setObjectName("SelBar")
        sel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sel.setFixedHeight(64)
        sel.setStyleSheet(f"#SelBar {{ border-top: 1px solid {T.LINE}; }}")
        sh = QHBoxLayout(sel)
        sh.setContentsMargins(0, 0, 6, 0)
        sh.setSpacing(8)
        self.sel_text = ElidedLabel(HINT, "muted")
        self.sel_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sh.addWidget(self.sel_text, 1)  # 空いた幅はこの文に回す（狭いときは「…」で省略し、全文はツールチップに出す）
        self.btn_all = button("すべて選択", "ghost")
        self.btn_none = button("選択を解除", "ghost")
        self.btn_save = button("保存", "primary")
        self.btn_save.setIcon(icons.icon("download", T.ON_ACCENT, 16))
        self.btn_save.setMinimumWidth(140)
        for b in (self.btn_all, self.btn_none, self.btn_save):
            sh.addWidget(b)
        v.addWidget(sel)

        # 接続
        self.kind_group.buttonClicked.connect(self._on_kind)
        self.view_group.buttonClicked.connect(lambda b: self.set_view_mode(b.mode))
        self.search.returnPressed.connect(self._on_search)
        self.search.textChanged.connect(lambda t: (not t and self.search_text) and self._on_search())
        self.calendar.clicked.connect(self._on_date)
        self.act_clear_date.triggered.connect(self._clear_date)
        self.grid.near_end.connect(self.load_more)
        self.grid.selectionModel().selectionChanged.connect(self._update_selection)
        self.grid.doubleClicked.connect(self._on_double)
        self.grid.open_requested.connect(lambda i: self.preview_requested.emit(i.data(Qt.ItemDataRole.UserRole)))
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save,
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._context_menu)
        self.btn_all.clicked.connect(self.grid.selectAll)
        self.btn_none.clicked.connect(self.grid.clearSelection)
        self.btn_save.clicked.connect(self._save)
        self._update_selection()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # 狭いときは日付ボタンをアイコンだけにして、絞り込みの行に収める
        compact = self.width() < 700
        style = Qt.ToolButtonStyle.ToolButtonIconOnly if compact else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        if self.btn_date.toolButtonStyle() != style:
            self.btn_date.setToolButtonStyle(style)

    def set_view_mode(self, mode: str) -> None:
        self.grid.set_mode(mode)
        for b in self.view_group.buttons():
            b.setChecked(b.mode == self.grid.mode)
        self.view_mode_changed.emit(self.grid.mode)

    # ---------------------------------------------------------- 読み込み

    def set_chat(self, chat: ChatItem) -> None:
        self.chat = chat
        self.title.setText(chat.title)
        self.lock.setVisible(bool(chat.protected))
        self.reload()

    def reset(self) -> None:
        """ログアウトしたときに、前の利用者の内容と絞り込みを消す。"""
        self.chat = None
        self._drop_items()
        self.kinds = self.until = self.search_text = None
        self.kind_group.buttons()[0].setChecked(True)
        self.search.clear()
        self._update_date()
        self.title.setText("チャットを選んでください")
        self.lock.hide()
        self.empty.set(*START)
        self.stack.setCurrentWidget(self.empty)
        self._update_selection()

    def _drop_items(self) -> None:
        """並べているものと、読み込みの途中のものを捨てる。"""
        self._gen += 1
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()
        self.model.clear()
        self._offset_id = 0
        self._has_more = False
        self._loading = False
        self.grid._anchor = None
        self.count.setText("")

    def reload(self) -> None:
        if self.chat is None:
            return
        self._drop_items()
        self._has_more = True
        self.empty.set("読み込んでいます…")
        self.stack.setCurrentWidget(self.empty)
        self._update_selection()
        self.load_more()

    def load_more(self) -> None:
        if self._loading or not self._has_more or self.chat is None or self.core is None:
            return
        self._loading = True
        self._track(spawn(self._load(self._gen), self._on_error))

    def _track(self, task: asyncio.Task) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _on_error(self, text: str) -> None:
        self._loading = False
        self.error.emit(text)
        if not self.model.items:
            self.empty.set("読み込めませんでした", text)

    async def _load(self, gen: int) -> None:
        items = await self.core.media_page(
            self.chat, kinds=self.kinds, until=self.until, search=self.search_text,
            offset_id=self._offset_id, limit=PAGE,
        )
        if gen != self._gen:
            return
        self._loading = False
        self._has_more = len(items) >= PAGE
        if self._has_more:
            items = _drop_cut_album(items)
        if items:
            self._offset_id = items[-1].msg_id
        self.model.append(items)
        self._update_count()
        self._update_selection()
        if not self.model.items:
            self.empty.set("この条件に合うメディアはありません", "種類や日付の絞り込みを変えてみてください。")
            return
        self.stack.setCurrentWidget(self.grid)
        self.grid.update_date_pill()
        for it in items:
            if not it.thumb_sharp:
                self._track(spawn(self._thumb(it, gen)))
        # 画面が埋まらなければ続きを読む
        if self._has_more and self.grid.verticalScrollBar().maximum() == 0:
            self.load_more()

    async def _thumb(self, item: MediaItem, gen: int) -> None:
        pm = await self.core.thumbnail(item)
        if pm is None or gen != self._gen:
            return
        item.thumb, item.thumb_sharp = pm, True
        item.extra["fade"] = time.monotonic()
        self.model.changed(item)
        self.grid.keep_animating()

    def _update_count(self) -> None:
        n = len(self.model.items)
        more = "以上" if self._has_more else ""
        self.count.setText(f"{n} 件{more}")

    # ---------------------------------------------------------- 絞り込み

    def _on_kind(self, btn) -> None:
        self.kinds = btn.kinds
        self.reload()

    def _on_search(self) -> None:
        text = self.search.text().strip() or None
        if text != self.search_text:
            self.search_text = text
            self.reload()

    def _on_date(self, qd: QDate) -> None:
        d = datetime.combine(qd.toPython(), dtime.min) + timedelta(days=1)
        self.until = d.astimezone()
        self._update_date()
        self.btn_date.menu().hide()
        self.reload()

    def _clear_date(self) -> None:
        self.until = None
        self._update_date()
        self.reload()

    def _update_date(self) -> None:
        """日付ボタンの見た目と名前を、今の条件に合わせる（狭いときはアイコンだけなのでツールチップにも出す）。"""
        if self.until is None:
            text, tip = "日付へ移動", "日付へ移動"
        else:
            d = self.until - timedelta(days=1)  # until は指定した日の翌日 0 時
            text = f"{d.year}年{d.month}月{d.day}日以前"
            tip = f"{text}を表示中（この日を含む）。クリックで変更・解除"
        self.btn_date.setText(text)
        name_icon(self.btn_date, tip)
        self.btn_date.setChecked(self.until is not None)
        self.act_clear_date.setText("日付の指定をやめる" if self.until is None else f"「{text}」の指定をやめる")
        self.act_clear_date.setEnabled(self.until is not None)

    # ---------------------------------------------------------- 選択・保存

    def _update_selection(self, *_):
        items = self.grid.selected_items()
        if items:
            total = sum(i.size or 0 for i in items)
            self.sel_text.setText(f"{len(items)} 件を選択中（合計 {format_size(total)}）")
            self.btn_save.setText(f"{len(items)} 件を保存")
        else:
            self.sel_text.setText(HINT)
            self.btn_save.setText("保存")
        self.btn_save.setEnabled(bool(items))
        self.btn_none.setVisible(bool(items))
        n = len(self.model.items)
        # 続きがあるときは「すべて」と言わず、どこまで選ばれるかを書く
        self.btn_all.setText(f"読み込み済みの {n} 件を選択" if self._has_more else "すべて選択")
        self.btn_all.setVisible(n > 0)

    def _save(self) -> None:
        items = self.grid.selected_items()
        if items and self.chat:
            self.save_requested.emit(self.chat, items)
            self.grid.clearSelection()

    def _on_double(self, index: QModelIndex) -> None:
        # 1 回目のクリックで切り替わった選択を元に戻してから拡大する
        self.grid.selectionModel().select(index, QItemSelectionModel.SelectionFlag.Toggle)
        self.preview_requested.emit(index.data(Qt.ItemDataRole.UserRole))

    def _context_menu(self, pos: QPoint) -> None:
        idx = self.grid.indexAt(pos)
        if not idx.isValid():
            return
        item: MediaItem = idx.data(Qt.ItemDataRole.UserRole)
        m = QMenu(self)
        m.addAction("拡大して見る", lambda: self.preview_requested.emit(item))
        m.addAction("これだけ保存", lambda: self.save_requested.emit(self.chat, [item]))
        m.addSeparator()
        day = item.date.date()
        loaded = "（読み込み済みの分）" if self._has_more else ""
        last_day = self.model.items[-1].date.date()
        m.addAction(f"{fmt_day(item.date)}の投稿をすべて選択{loaded if day == last_day else ''}",
                    lambda: self._select_day(day))
        if item.grouped_id:
            # 種類や本文で絞り込んでいると、アルバムの一部しか並んでいないことがある
            m.addAction("アルバムを選択（絞り込みに合う分）" if self.kinds or self.search_text else "アルバムをすべて選択",
                        lambda: self._select_album(item.grouped_id))
        m.addAction("ここから上をすべて選択", lambda: self.grid.select_rows(range(0, idx.row() + 1)))
        m.addAction(f"ここから下をすべて選択{loaded}", lambda: self.grid.select_rows(range(idx.row(), len(self.model.items))))
        if item.saved_path:
            m.addSeparator()
            m.addAction("保存したファイルの場所を開く", lambda: reveal(item.saved_path))
        m.exec(self.grid.viewport().mapToGlobal(pos))

    def _select_album(self, gid: int) -> None:
        self.grid.select_rows(r for r, it in enumerate(self.model.items) if it.grouped_id == gid)

    def _select_day(self, day) -> None:
        self.grid.select_rows(r for r, it in enumerate(self.model.items) if it.date.date() == day)

    def mark_saved(self, key, path: str) -> None:
        item = self.model.find(key)
        if item:
            item.saved_path = path
            item.extra.pop("dl", None)
            self.model.changed(item)

    def set_dl_state(self, key, state: str | None, *, frac: float = 0.0, reason: str | None = None) -> None:
        """保存の状態を一覧に出す。state: waiting / running / failed / None（消す）。"""
        item = self.model.find(key)
        if item is None:
            return
        if state is None:
            item.extra.pop("dl", None)
        else:
            item.extra["dl"] = {"state": state, "frac": frac, "reason": reason}
        self.model.changed(item)

    def neighbors(self, item: MediaItem, step: int) -> MediaItem | None:
        row = self.model._pos.get(item.key)
        if row is None:
            return None
        nxt = row + step
        if 0 <= nxt < len(self.model.items):
            return self.model.items[nxt]
        return None


def reveal(path: str) -> None:
    """エクスプローラーでファイルを選んだ状態で開く。"""
    import subprocess

    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path)])

"""左側: チャット一覧。"""

from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QEasingCurve, QModelIndex, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLineEdit,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import icons
from . import theme as T
from .models import CHAT_KIND_LABEL, ChatItem
from .widgets import Mark, chip, label, name_icon, paint_avatar

ROW_H = 58
RAIL_W = 68        # 閉じたときの幅（アバターだけを並べる）
RAIL_LIMIT = 120   # これより細いときはアバターだけで描く


class ChatModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.all: list[ChatItem] = []
        self.rows: list[ChatItem] = []
        self.query = ""
        self.mode = "all"  # all / protected / favorite

    def set_chats(self, chats: list[ChatItem]) -> None:
        self.all = chats
        self.refilter()

    def refilter(self) -> None:
        q = self.query.casefold()
        rows = [
            c for c in self.all
            if (not q or q in c.title.casefold() or q in (c.username or "").casefold())
            and (self.mode != "protected" or c.protected)
            and (self.mode != "favorite" or c.favorite)
        ]
        # お気に入りを上に。それ以外は Telegram の会話の並び順のまま
        rows.sort(key=lambda c: not c.favorite)
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        chat = self.rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return chat
        if role == Qt.ItemDataRole.DisplayRole:
            return chat.title
        if role == Qt.ItemDataRole.ToolTipRole:
            return chat.title
        return None

    def refresh(self, chat: ChatItem) -> None:
        if chat in self.rows:
            i = self.index(self.rows.index(chat))
            self.dataChanged.emit(i, i)


class ChatDelegate(QStyledItemDelegate):
    star_clicked = Signal(object)

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_H)

    def _star_rect(self, r: QRect) -> QRectF:
        return QRectF(r.right() - 32, r.center().y() - 9, 18, 18)

    def paint(self, p: QPainter, option, index):
        chat: ChatItem = index.data(Qt.ItemDataRole.UserRole)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.rect.width() < RAIL_LIMIT:
            self._paint_rail(p, option.rect, chat, selected, hover)
            p.restore()
            return
        r = option.rect.adjusted(8, 2, -8, -2)
        if selected or hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.RAISED if selected else "#1C1F25"))
            p.drawRoundedRect(QRectF(r), 8, 8)

        av = QRectF(r.left() + 10, r.center().y() - 18, 36, 36)
        paint_avatar(p, av, chat.id, chat.initials, chat.avatar)

        right_pad = 40
        tx = int(av.right()) + 12
        title_rect = QRect(tx, r.top() + 10, r.right() - tx - right_pad, 20)
        p.setFont(T.font(13, QFont.Weight.DemiBold if selected else QFont.Weight.Medium))
        p.setPen(T.c(T.TEXT))
        title = p.fontMetrics().elidedText(chat.title, Qt.TextElideMode.ElideRight, title_rect.width())
        p.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)

        sub_rect = QRect(tx, r.top() + 30, r.right() - tx - right_pad, 18)
        x = sub_rect.left()
        if chat.protected:
            icons.paint(p, "lock", T.LOCK, QRectF(x, sub_rect.center().y() - 6.5, 13, 13), 2.0)
            x += 17
        p.setFont(T.font(12))
        p.setPen(T.c(T.MUTED))
        sub = CHAT_KIND_LABEL.get(chat.kind, chat.kind)
        if chat.username:
            sub += f"  @{chat.username}"
        p.drawText(QRect(x, sub_rect.top(), sub_rect.right() - x, sub_rect.height()),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, sub_rect.right() - x))

        if chat.favorite:
            icons.paint(p, "star_fill", T.ACCENT, self._star_rect(r))
        elif hover:
            icons.paint(p, "star", T.FAINT, self._star_rect(r))
        p.restore()

    def _paint_rail(self, p: QPainter, rect: QRect, chat: ChatItem, selected: bool, hover: bool) -> None:
        """閉じた一覧: アバターだけ。選択中は左に琥珀の線、鍵はアバターの右下に小さく。"""
        cx = rect.center().x()
        box = QRectF(cx - 24, rect.top() + 5, 48, 48)
        if selected or hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.RAISED if selected else "#1C1F25"))
            p.drawRoundedRect(box, 10, 10)
        if selected:
            p.setBrush(T.c(T.ACCENT))
            p.drawRoundedRect(QRectF(rect.left() + 2, box.top() + 12, 3, box.height() - 24), 1.5, 1.5)
        av = box.adjusted(6, 6, -6, -6)
        paint_avatar(p, av, chat.id, chat.initials, chat.avatar)
        if chat.protected:
            dot = QRectF(av.right() - 11, av.bottom() - 11, 15, 15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.c(T.BG))
            p.drawEllipse(dot.adjusted(-2, -2, 2, 2))
            p.setBrush(T.c(T.LOCK))
            p.drawEllipse(dot)
            icons.paint(p, "lock", T.BG, dot.adjusted(3, 3, -3, -3), 2.6)
        if chat.favorite:
            icons.paint(p, "star_fill", T.ACCENT, QRectF(av.right() - 9, av.top() - 4, 13, 13))

    def editorEvent(self, event, model, option, index):
        if option.rect.width() < RAIL_LIMIT:
            return False
        if event.type() == event.Type.MouseButtonRelease:
            r = option.rect.adjusted(8, 2, -8, -2)
            if self._star_rect(r).adjusted(-6, -6, 6, 6).contains(event.position()):
                self.star_clicked.emit(index.data(Qt.ItemDataRole.UserRole))
                return True
        return False


class Sidebar(QWidget):
    chat_selected = Signal(object)
    favorite_toggled = Signal(object)
    settings_clicked = Signal()
    collapsed_changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setObjectName("Sidebar")
        self.open_width = 300
        self.collapsed = False
        self.setFixedWidth(self.open_width)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._anim = QVariantAnimation(self, duration=170, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda w: self.setFixedWidth(int(w)))
        self._anim.finished.connect(self._after_anim)

        v = self._layout = QVBoxLayout(self)
        v.setContentsMargins(12, 16, 12, 12)
        v.setSpacing(12)

        brand = self._brand = QHBoxLayout()
        brand.setContentsMargins(8, 0, 0, 0)
        brand.setSpacing(10)
        self.mark = Mark(22)
        brand.addWidget(self.mark)
        self.name = label("tgdl", "heading")
        brand.addWidget(self.name)
        brand.addStretch(1)
        self.btn_toggle = QToolButton()
        self.btn_toggle.setIcon(icons.icon("panel", T.MUTED, 18, active=T.TEXT))
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        brand.addWidget(self.btn_toggle)
        brand.addStretch(0)  # 閉じたときだけ伸ばして、ボタンを真ん中に置く
        v.addLayout(brand)
        v.addSpacing(4)

        self.search = QLineEdit()
        self.search.setPlaceholderText("チャットを検索")
        self.search.setAccessibleName("チャットを検索")
        self.search.addAction(icons.icon("search", T.MUTED, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        v.addWidget(self.search)

        chips = QHBoxLayout()
        chips.setSpacing(4)
        chips.setContentsMargins(0, 0, 0, 0)
        self.mode_group = QButtonGroup(self)
        for i, (text, mode) in enumerate([("すべて", "all"), ("制限あり", "protected"), ("お気に入り", "favorite")]):
            b = chip(text)
            b.setProperty("mode", mode)
            b.setChecked(i == 0)
            self.mode_group.addButton(b)
            chips.addWidget(b)
        chips.addStretch(1)
        self.chips = QWidget()
        self.chips.setLayout(chips)
        v.addWidget(self.chips)

        self.model = ChatModel()
        self.list = QListView()
        self.list.setModel(self.model)
        self.delegate = ChatDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        v.addWidget(self.list, 1)

        self.status = label("", "faint")
        self.status.setContentsMargins(8, 0, 0, 0)
        v.addWidget(self.status)

        acc = self._acc = QHBoxLayout()
        acc.setContentsMargins(6, 4, 0, 0)
        acc.setSpacing(10)
        # 閉じたときだけ両側に伸びる詰め物を出して、歯車を真ん中に置く（隠れている間は間隔も取らない）
        self._pads = [QWidget(), QWidget()]
        for pad in self._pads:
            pad.hide()
        acc.addWidget(self._pads[0], 1)
        self.account_avatar = QWidget()
        self.account_avatar.setFixedSize(30, 30)
        self.account_avatar.paintEvent = self._paint_account_avatar
        self.account_name = label("", None)
        self._me: ChatItem | None = None
        acc.addWidget(self.account_avatar)
        acc.addWidget(self.account_name, 1)
        gear = self.gear = QToolButton()
        gear.setIcon(icons.icon("settings", T.MUTED, 18))
        name_icon(gear, "設定")
        gear.setCursor(Qt.CursorShape.PointingHandCursor)
        gear.clicked.connect(self.settings_clicked)
        acc.addWidget(gear)
        acc.addWidget(self._pads[1], 1)
        v.addLayout(acc)
        self._update_toggle_tip()

        self.search.textChanged.connect(self._on_query)
        self.mode_group.buttonClicked.connect(self._on_mode)
        self.list.selectionModel().currentChanged.connect(self._on_current)
        self.delegate.star_clicked.connect(self.favorite_toggled)

    # ---------------------------------------------------------- 開閉

    def set_open_width(self, w: int) -> None:
        """開いているときの幅（ウィンドウの広さで変わる）。"""
        self.open_width = w
        if not self.collapsed and self._anim.state() != QVariantAnimation.State.Running:
            self.setFixedWidth(w)

    def set_collapsed(self, collapsed: bool, *, animate: bool = True) -> None:
        if collapsed == self.collapsed:
            return
        self.collapsed = collapsed
        self._update_toggle_tip()
        if collapsed:
            self._apply_rail(True)  # 中身は先に隠してから縮める
        target = RAIL_W if collapsed else self.open_width
        if animate and self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self.width())
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self.setFixedWidth(target)
            self._after_anim()
        self.collapsed_changed.emit(collapsed)

    def _after_anim(self) -> None:
        if not self.collapsed:
            self._apply_rail(False)
        self.list.doItemsLayout()

    def _apply_rail(self, rail: bool) -> None:
        for w in (self.mark, self.name, self.search, self.chips, self.status, self.account_avatar, self.account_name):
            w.setVisible(not rail)
        self._layout.setContentsMargins(*((6, 16, 6, 12) if rail else (12, 16, 12, 12)))
        self._brand.setContentsMargins(0 if rail else 8, 0, 0, 0)
        self._brand.setStretch(self._brand.count() - 1, 1 if rail else 0)
        self._acc.setContentsMargins(0 if rail else 6, 4, 0, 0)
        for pad in self._pads:
            pad.setVisible(rail)
        self.list.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff if rail else Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def _update_toggle_tip(self) -> None:
        name_icon(self.btn_toggle, "チャット一覧を開く（Ctrl+B）" if self.collapsed else "チャット一覧を閉じる（Ctrl+B）")

    def _paint_account_avatar(self, _):
        if not self._me:
            return
        p = QPainter(self.account_avatar)
        paint_avatar(p, QRectF(0, 0, 30, 30), self._me.id, self._me.initials, self._me.avatar)
        p.end()

    def set_me(self, me: ChatItem) -> None:
        self._me = me
        self.account_name.setText(me.title)
        self.account_avatar.update()

    def set_chats(self, chats: list[ChatItem]) -> None:
        self.model.set_chats(chats)
        n = sum(1 for c in chats if c.protected)
        self.status.setText(f"{len(chats)} 件のチャット。保存制限ありは {n} 件")

    def reset(self) -> None:
        """ログアウトしたときに、前の利用者のものを消す。"""
        self.search.clear()
        first = self.mode_group.buttons()[0]
        first.setChecked(True)
        self.model.mode = first.property("mode")
        self.set_chats([])
        self.status.setText("")
        self._me = None
        self.account_name.setText("")
        self.account_avatar.update()

    def set_loading(self, text: str) -> None:
        self.status.setText(text)

    def select(self, chat_id: int) -> None:
        for row, c in enumerate(self.model.rows):
            if c.id == chat_id:
                self.list.setCurrentIndex(self.model.index(row))
                self.list.scrollTo(self.model.index(row))
                return

    def _on_query(self, text: str) -> None:
        self.model.query = text
        self._refilter_keep()

    def _on_mode(self, btn) -> None:
        self.model.mode = btn.property("mode")
        self._refilter_keep()

    def _refilter_keep(self) -> None:
        cur = self.list.currentIndex().data(Qt.ItemDataRole.UserRole)
        self.list.selectionModel().blockSignals(True)
        self.model.refilter()
        self.list.selectionModel().blockSignals(False)
        if cur is not None and cur in self.model.rows:
            self.list.selectionModel().blockSignals(True)
            self.list.setCurrentIndex(self.model.index(self.model.rows.index(cur)))
            self.list.selectionModel().blockSignals(False)

    def _on_current(self, cur: QModelIndex, _prev) -> None:
        chat = cur.data(Qt.ItemDataRole.UserRole)
        if chat is not None:
            self.chat_selected.emit(chat)

    def refresh(self, chat: ChatItem) -> None:
        self.model.refresh(chat)

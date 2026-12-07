"""メディア一覧の「まとめて選択」。作り物のデータに実際のマウス操作を送って確かめる。"""

import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tgdl.gui.app import build_app  # noqa: E402
from tgdl.gui.media_view import MediaView, _runs  # noqa: E402
from tgdl.gui.models import ChatItem, MediaItem  # noqa: E402

L = Qt.MouseButton.LeftButton
R = Qt.MouseButton.RightButton
NOBTN = Qt.MouseButton.NoButton
SHIFT = Qt.KeyboardModifier.ShiftModifier
NOMOD = Qt.KeyboardModifier.NoModifier


@pytest.fixture(scope="module")
def app():
    return build_app([])


@pytest.fixture
def view(app):
    v = MediaView(core=None)
    v.chat = ChatItem(id=-1, title="テスト", kind="supergroup", protected=True)
    base = datetime(2026, 12, 7, 20, tzinfo=timezone.utc)
    # 38 件（最後の行が半端になる）。6 時間おきなので 1 日 4 件
    items = [
        MediaItem(chat_id=-1, msg_id=1000 - i, date=base - timedelta(hours=6 * i), kind="photo",
                  size=1000, name=None, text="")
        for i in range(38)
    ]
    v.model.append(items)
    v.stack.setCurrentWidget(v.grid)
    v.resize(900, 700)
    v.show()
    QApplication.processEvents()
    yield v
    v.close()


def _center(view, row) -> QPoint:
    return view.grid.visualRect(view.model.index(row)).center()


def _mouse(view, kind, pos, button=L, buttons=None, mods=NOMOD):
    vp = view.grid.viewport()
    if buttons is None:
        buttons = button if kind != QEvent.Type.MouseButtonRelease else NOBTN
    ev = QMouseEvent(kind, QPointF(pos), QPointF(vp.mapToGlobal(pos)), button, buttons, mods)
    QApplication.sendEvent(vp, ev)


def click(view, row, mods=NOMOD):
    p = _center(view, row)
    _mouse(view, QEvent.Type.MouseButtonPress, p, mods=mods)
    _mouse(view, QEvent.Type.MouseButtonRelease, p, mods=mods)


def drag(view, rows, *, release=True):
    _mouse(view, QEvent.Type.MouseButtonPress, _center(view, rows[0]))
    for r in rows[1:]:
        _mouse(view, QEvent.Type.MouseMove, _center(view, r), button=NOBTN, buttons=L)
    if release:
        _mouse(view, QEvent.Type.MouseButtonRelease, _center(view, rows[-1]))


def selected(view) -> list[int]:
    return sorted(view.grid.selected_rows())


def test_runs():
    assert list(_runs([])) == []
    assert list(_runs([1, 2, 3, 7, 8, 10])) == [(1, 3), (7, 8), (10, 10)]


def test_click_toggles_one(view):
    click(view, 3)
    assert selected(view) == [3]
    click(view, 5)
    assert selected(view) == [3, 5]
    click(view, 3)
    assert selected(view) == [5]


def test_shift_click_selects_range(view):
    click(view, 2)
    click(view, 7, SHIFT)
    assert selected(view) == [2, 3, 4, 5, 6, 7]
    # 逆向きでも、既存の選択は残したまま足す
    click(view, 12)
    click(view, 10, SHIFT)
    assert selected(view) == [2, 3, 4, 5, 6, 7, 10, 11, 12]


def test_drag_selects_range(view):
    drag(view, [1, 2, 3, 6])
    assert selected(view) == [1, 2, 3, 4, 5, 6]
    assert view.btn_save.text() == "6 件を保存"


def test_drag_back_shrinks_range(view):
    drag(view, [1, 5, 8, 4], release=False)
    assert selected(view) == [1, 2, 3, 4]
    _mouse(view, QEvent.Type.MouseButtonRelease, _center(view, 4))


def test_drag_from_selected_tile_deselects(view):
    drag(view, [0, 9])
    assert selected(view) == list(range(10))
    drag(view, [3, 6])
    assert selected(view) == [0, 1, 2, 7, 8, 9]


def test_drag_keeps_selection_outside_range(view):
    click(view, 20)
    drag(view, [2, 4])
    assert selected(view) == [2, 3, 4, 20]


def test_drag_into_blank_after_last_tile_reaches_the_end(view):
    view.grid.scrollToBottom()
    QApplication.processEvents()
    last = view.model.rowCount() - 1
    rect = view.grid.visualRect(view.model.index(last))
    blank = QPoint(rect.right() + 40, rect.center().y())  # 最後の行の、最後のタイルより右の空白
    assert not view.grid.indexAt(blank).isValid()
    _mouse(view, QEvent.Type.MouseButtonPress, _center(view, last - 4))
    _mouse(view, QEvent.Type.MouseMove, blank, button=NOBTN, buttons=L)
    _mouse(view, QEvent.Type.MouseButtonRelease, blank)
    assert selected(view) == list(range(last - 4, last + 1))


def test_right_click_does_not_change_selection(view):
    click(view, 4)
    p = _center(view, 6)
    _mouse(view, QEvent.Type.MouseButtonPress, p, button=R)
    _mouse(view, QEvent.Type.MouseButtonRelease, p, button=R)
    assert selected(view) == [4]


def test_double_click_opens_preview_without_changing_selection(view):
    opened = []
    view.preview_requested.connect(opened.append)
    click(view, 1)
    p = _center(view, 8)
    _mouse(view, QEvent.Type.MouseButtonPress, p)
    _mouse(view, QEvent.Type.MouseButtonRelease, p)
    _mouse(view, QEvent.Type.MouseButtonDblClick, p)
    _mouse(view, QEvent.Type.MouseButtonRelease, p)
    assert selected(view) == [1]
    assert [i.msg_id for i in opened] == [view.model.items[8].msg_id]


def test_escape_clears(view):
    drag(view, [0, 5])
    QApplication.sendEvent(view.grid, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NOMOD))
    assert selected(view) == []


def test_select_day_album_and_above_below(view):
    view._select_day(view.model.items[5].date.date())
    rows = selected(view)
    assert len(rows) == 4
    assert len({view.model.items[r].date.date() for r in rows}) == 1
    view.grid.clearSelection()
    view.grid.select_rows(range(0, 3))
    view.grid.select_rows(range(35, 38))
    assert selected(view) == [0, 1, 2, 35, 36, 37]


def test_autoscroll_while_dragging_near_bottom(view):
    bar = view.grid.verticalScrollBar()
    assert bar.maximum() > 0
    _mouse(view, QEvent.Type.MouseButtonPress, _center(view, 0))
    near_bottom = QPoint(_center(view, 0).x(), view.grid.viewport().height() - 5)
    _mouse(view, QEvent.Type.MouseMove, near_bottom, button=NOBTN, buttons=L)
    assert view.grid._autoscroll.isActive()
    before = bar.value()
    for _ in range(10):
        view.grid._autoscroll_tick()
    assert bar.value() > before
    # スクロールした分だけ選択も伸びている
    assert max(selected(view)) > 8
    _mouse(view, QEvent.Type.MouseButtonRelease, near_bottom)
    assert not view.grid._autoscroll.isActive()

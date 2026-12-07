"""表示方法の切り替え（メディア一覧・チャット一覧の開閉）と、保存状態の強調。作り物のデータで確かめる。"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tgdl.gui.app import build_app  # noqa: E402
from tgdl.gui.media_view import LIST_H, MediaView, dl_state  # noqa: E402
from tgdl.gui.models import ChatItem, MediaItem  # noqa: E402
from tgdl.gui.sidebar import RAIL_W, Sidebar  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "build" / "gui-shots"
L = Qt.MouseButton.LeftButton


@pytest.fixture(scope="module")
def app():
    return build_app([])


@pytest.fixture
def view(app):
    v = MediaView(core=None)
    v.chat = ChatItem(id=-1, title="テスト", kind="supergroup", protected=True)
    base = datetime(2026, 12, 7, 20, tzinfo=timezone.utc)
    kinds = ["photo", "video", "document", "photo", "animation", "audio"]
    items = [
        MediaItem(chat_id=-1, msg_id=500 - i, date=base - timedelta(hours=5 * i), kind=kinds[i % 6],
                  size=(i + 1) * 1_300_000, name=f"file_{i}.bin" if kinds[i % 6] == "document" else None,
                  text="", duration=12 if kinds[i % 6] == "video" else None)
        for i in range(30)
    ]
    items[1].saved_path = "C:/dl/saved.mp4"
    items[2].extra["dl"] = {"state": "failed", "reason": "接続が切れました"}
    items[3].extra["dl"] = {"state": "running", "frac": 0.42}
    items[4].extra["dl"] = {"state": "waiting", "frac": 0}
    v.model.append(items)
    v.stack.setCurrentWidget(v.grid)
    v.resize(900, 700)
    v.show()
    QApplication.processEvents()
    yield v
    v.close()


def _press_release(view, pos, mods=Qt.KeyboardModifier.NoModifier):
    vp = view.grid.viewport()
    for kind, btns in ((QEvent.Type.MouseButtonPress, L), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(vp, QMouseEvent(kind, QPointF(pos), QPointF(vp.mapToGlobal(pos)), L, btns, mods))


def test_dl_state_priority(view):
    items = view.model.items
    assert [dl_state(i) for i in items[:6]] == [None, "saved", "failed", "running", "waiting", None]


def test_switch_modes_and_layout(view):
    modes = []
    view.view_mode_changed.connect(modes.append)
    large = view.grid.gridSize().width()
    view.set_view_mode("small")
    QApplication.processEvents()
    small = view.grid.gridSize().width()
    assert small < large * 0.75
    view.grab().save(str(OUT / "v_small.png"))

    view.set_view_mode("list")
    QApplication.processEvents()
    r0 = view.grid.visualRect(view.model.index(0))
    r1 = view.grid.visualRect(view.model.index(1))
    assert r0.height() == LIST_H and r1.top() == r0.bottom() + 1
    assert r0.width() >= view.grid.viewport().width() - 2  # 1 行が横いっぱい
    view.grab().save(str(OUT / "v_list.png"))

    view.set_view_mode("large")
    QApplication.processEvents()
    view.grab().save(str(OUT / "v_large.png"))
    assert modes == ["small", "list", "large"]
    assert [b.isChecked() for b in view.view_group.buttons()] == [True, False, False]


def test_selection_works_in_list_mode(view):
    view.set_view_mode("list")
    QApplication.processEvents()
    c = lambda row: view.grid.visualRect(view.model.index(row)).center()  # noqa: E731
    _press_release(view, c(2))
    _press_release(view, c(5), Qt.KeyboardModifier.ShiftModifier)
    assert sorted(view.grid.selected_rows()) == [2, 3, 4, 5]


def test_unknown_mode_falls_back(view):
    view.set_view_mode("nope")
    assert view.grid.mode == "large"


def test_set_dl_state_updates_item(view):
    key = view.model.items[10].key
    view.set_dl_state(key, "running", frac=0.5)
    assert dl_state(view.model.items[10]) == "running"
    view.set_dl_state(key, "failed", reason="x")
    assert dl_state(view.model.items[10]) == "failed"
    view.mark_saved(key, "C:/dl/x.jpg")
    assert dl_state(view.model.items[10]) == "saved"


def test_sidebar_collapse(app):
    sb = Sidebar()
    chats = [ChatItem(id=-i, title=f"チャット{i}", kind="group", protected=i % 2 == 0) for i in range(1, 8)]
    sb.set_chats(chats)
    sb.resize(300, 700)
    sb.show()
    QApplication.processEvents()
    seen = []
    sb.collapsed_changed.connect(seen.append)
    sb.set_collapsed(True, animate=False)
    QApplication.processEvents()
    assert sb.width() == RAIL_W
    assert sb.search.isHidden() and not sb.btn_toggle.isHidden() and not sb.gear.isHidden()
    sb.grab().save(str(OUT / "v_rail.png"))
    # 閉じていてもチャットは選べる
    got = []
    sb.chat_selected.connect(got.append)
    sb.list.setCurrentIndex(sb.model.index(2))
    assert got and got[-1].id == -3
    sb.btn_toggle.click()  # 開く（表示中なので動きつき）
    for _ in range(40):
        QApplication.processEvents()
        if sb._anim.state() != sb._anim.State.Running:
            break
        import time
        time.sleep(0.01)
    sb._anim.setCurrentTime(sb._anim.duration())
    QApplication.processEvents()
    assert sb.width() == sb.open_width and not sb.search.isHidden()
    assert seen == [True, False]
    sb.close()

"""キーボードと読み上げソフトで使えるか（フォーカス枠・名前・キー操作・文字の濃さ・お知らせの位置）。作り物のデータで確かめる。"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QAccessible, QColor, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QToolButton, QWidget  # noqa: E402

from tgdl.gui import theme as T  # noqa: E402
from tgdl.gui.app import build_app  # noqa: E402
from tgdl.gui.media_view import MediaView  # noqa: E402
from tgdl.gui.models import ChatItem, MediaItem  # noqa: E402
from tgdl.gui.preview import Preview  # noqa: E402
from tgdl.gui.queue_panel import QueuePanel  # noqa: E402
from tgdl.gui.sidebar import Sidebar  # noqa: E402
from tgdl.gui.widgets import Toast  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "build" / "gui-shots"


@pytest.fixture(scope="module")
def app():
    return build_app([])


@pytest.fixture
def view(app):
    v = MediaView(core=None)
    v.chat = ChatItem(id=-1, title="テスト", kind="supergroup", protected=True)
    base = datetime(2026, 12, 7, 20, tzinfo=timezone.utc)
    items = [MediaItem(chat_id=-1, msg_id=100 - i, date=base - timedelta(hours=i), kind="photo",
                       size=(i + 1) * 1_000_000, name=None, text="") for i in range(12)]
    items[1].saved_path = "C:/dl/a.jpg"
    items[2].extra["dl"] = {"state": "failed", "reason": "接続が切れました"}
    v.model.append(items)
    v.stack.setCurrentWidget(v.grid)
    v.resize(900, 700)
    v.show()
    QApplication.processEvents()
    yield v
    v.close()


def _name(w) -> str:
    ai = QAccessible.queryAccessibleInterface(w)
    return ai.text(QAccessible.Text.Name) if ai else ""


def _icon_only_buttons(root: QWidget):
    # 検索欄の中の虫めがね・消去ボタンは Qt の部品（Tab で止まらない）なので除く
    return [b for b in root.findChildren(QToolButton) if not b.text() and not isinstance(b.parent(), QLineEdit)]


def _contrast(a: str, b: str) -> float:
    def lum(h):
        c = QColor(h)
        out = []
        for x in (c.redF(), c.greenF(), c.blueF()):
            out.append(x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4)
        return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# ---------------------------------------------------------------- 名前

def test_icon_only_buttons_have_names(app, view):
    host = QWidget()
    parts = [view, Sidebar(), QueuePanel(), Preview(host, core=None)]
    missing = []
    for root in parts:
        for b in _icon_only_buttons(root):
            if not _name(b):
                missing.append((type(root).__name__, b.toolTip()))
    assert not missing, f"名前のないアイコンボタン: {missing}"


def test_search_fields_have_names(app, view):
    assert _name(view.search) and _name(Sidebar().search)


def test_sidebar_toggle_name_follows_state(app):
    sb = Sidebar()
    sb.set_collapsed(True, animate=False)
    assert "開く" in _name(sb.btn_toggle)
    sb.set_collapsed(False, animate=False)
    assert "閉じる" in _name(sb.btn_toggle)


def test_tiles_are_read_out(app, view):
    ai = QAccessible.queryAccessibleInterface(view.grid)
    names = [ai.child(i).text(QAccessible.Text.Name) for i in range(3)]
    assert all(names), names
    assert "写真" in names[0] and "2026/12/07" in names[0]
    assert "保存済み" in names[1]
    assert "失敗" in names[2] and "接続が切れました" in names[2]


# ---------------------------------------------------------------- フォーカス枠

def test_tool_button_shows_focus_ring(app, view):
    b = view.btn_reload
    view.grid.setFocus()
    QApplication.processEvents()
    before = b.grab().toImage()
    b.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert b.hasFocus()
    assert b.grab().toImage() != before, "フォーカスが当たっても見た目が変わらない"


def test_push_buttons_do_not_take_focus_on_click(app, view):
    # 枠はキーボードで来たときだけ。クリックで枠が残らないようにする
    assert view.btn_save.focusPolicy() == Qt.FocusPolicy.TabFocus


def test_grid_shows_current_tile_only_for_keyboard(app, view):
    g = view.grid
    g.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert g.kbd_focus and g.currentIndex().isValid()
    assert not g.selected_rows(), "Tab で入っただけで選択が変わった"
    with_ring = g.viewport().grab().toImage()
    # マウスで押すと枠を消す
    vp = g.viewport()
    pos = g.visualRect(g.model().index(5)).center()
    for kind, btns in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                       (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(vp, QMouseEvent(kind, QPointF(pos), QPointF(vp.mapToGlobal(pos)),
                                               Qt.MouseButton.LeftButton, btns, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    assert not g.kbd_focus
    g.clearSelection()
    QApplication.processEvents()
    assert g.viewport().grab().toImage() != with_ring


# ---------------------------------------------------------------- キー操作

def test_keyboard_select_open_and_save(app, view):
    g = view.grid
    g.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    QTest.keyClick(g, Qt.Key.Key_Right)
    assert g.currentIndex().row() == 1
    QTest.keyClick(g, Qt.Key.Key_Space)
    assert g.selected_rows() == {1}

    opened = []
    view.preview_requested.connect(opened.append)
    QTest.keyClick(g, Qt.Key.Key_Return)
    assert opened and opened[0].msg_id == 99
    assert g.selected_rows() == {1}, "Enter で選択が変わった"

    QTest.keyClick(g, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert len(g.selected_rows()) == 12

    saved = []
    view.save_requested.connect(lambda chat, items: saved.append(items))
    QTest.keyClick(g, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert saved and len(saved[0]) == 12


def test_preview_takes_focus_and_gives_it_back(app, view):
    host = view.window()
    pv = Preview(host, core=None)
    g = view.grid
    g.setFocus()
    QApplication.processEvents()
    item = view.model.items[0]
    item.kind = "document"  # 画像の読み込みを始めない
    pv.show_item(item)
    QApplication.processEvents()
    assert pv.hasFocus()
    QTest.keyClick(pv, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert not pv.isVisible()
    assert g.hasFocus(), "閉じたあと一覧にキーボードが戻らない"


def test_preview_ctrl_s_saves(app):
    # 本物の画面と同じく、拡大表示はメディア一覧の外（ウィンドウ直下）に置く
    host = QWidget()
    host.resize(900, 700)
    pv = Preview(host, core=None)
    host.show()
    item = MediaItem(chat_id=-1, msg_id=7, date=datetime(2026, 12, 7, tzinfo=timezone.utc), kind="document",
                     size=1000, name="a.bin", text="")
    pv.show_item(item)
    QApplication.processEvents()
    saved = []
    pv.save_requested.connect(saved.append)
    QTest.keyClick(pv, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert saved == [item]
    host.close()


# ---------------------------------------------------------------- 文字の濃さ

@pytest.mark.parametrize("bg", [T.BG, T.SURFACE, T.RAISED])
def test_readable_text_colors_meet_contrast(bg):
    assert _contrast(T.MUTED, bg) >= 4.5


def test_faint_role_uses_readable_color(app):
    assert f'QLabel[role="faint"] {{ color: {T.MUTED};' in T.stylesheet()


# ---------------------------------------------------------------- お知らせの位置

def test_toast_sits_above_bottom_bar(app, view):
    host = QWidget()
    host.resize(1200, 800)
    toast = Toast(host)
    host.show()
    toast.show_text("3 件を保存しました。2 件は保存できませんでした。")
    QApplication.processEvents()
    bar_top = host.height() - view.findChild(QWidget, "SelBar").height()
    assert toast.geometry().bottom() < bar_top, "お知らせが下の操作バーに重なっている"
    host.close()

"""GUI をデモデータで動かし、例外なく各画面を描けることを確かめる。

描いた画面は build/gui-shots/ に PNG で残す（見た目の確認用）。
"""
import asyncio
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":  # 画面なしの描画でも日本語の文字が出るように
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
qasync = pytest.importorskip("qasync")
from PySide6.QtCore import QItemSelectionModel  # noqa: E402

from tgdl.gui.app import MainWindow, build_app  # noqa: E402
from tgdl.gui.demo import DemoCore  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "build" / "gui-shots"


def test_demo_screens(tmp_path):
    OUT.mkdir(parents=True, exist_ok=True)
    app = build_app([])
    loop = qasync.QEventLoop(app, already_running=False)
    asyncio.set_event_loop(loop)
    errors: list[str] = []

    async def run():
        core = DemoCore()
        core.home = tmp_path
        win = MainWindow(core)
        win.toast_error = errors.append
        win.state.data = {}
        win.resize(1440, 900)
        win.show()

        win._show_setup(need_api=True)
        await asyncio.sleep(0.3)
        win.grab().save(str(OUT / "0_setup.png"))

        await win.enter_workspace()
        win.sidebar.select(-1001)
        await asyncio.sleep(2.0)
        assert win.media.model.items, "メディアが並んでいない"
        assert win.media.sel_text.width() > 200, "選択バーの説明文が見えていない"
        win.grab().save(str(OUT / "1_grid.png"))

        sm = win.media.grid.selectionModel()
        for row in (1, 2, 5, 9):
            sm.select(win.media.model.index(row), QItemSelectionModel.SelectionFlag.Select)
        await asyncio.sleep(0.2)
        assert len(win.media.grid.selected_items()) == 4
        win.grab().save(str(OUT / "2_selected.png"))

        win.media._save()
        await asyncio.sleep(0.9)
        assert len(win.queue.rows) == 4
        win.grab().save(str(OUT / "3_saving.png"))

        win.preview.show_item(win.media.model.items[3])
        await asyncio.sleep(0.8)
        win.grab().save(str(OUT / "4_preview.png"))
        win.preview.close_preview()

        await asyncio.sleep(3.0)  # デモの保存（1 件 1.6 秒・同時 3 件）が終わるのを待つ
        assert all(r.finished for r in win.queue.rows.values())

        win.media.kind_group.buttons()[4].click()  # ファイル
        await asyncio.sleep(1.0)
        assert all(i.kind == "document" for i in win.media.model.items)
        win.grab().save(str(OUT / "5_files.png"))

        # 左を閉じ、中央を 1 行ずつ、右をコンパクトにした組み合わせ。右の幅はドラッグで変えられる
        win.media.kind_group.buttons()[0].click()
        win.sidebar.set_collapsed(True, animate=False)
        win.media.set_view_mode("list")
        win.queue.set_view("compact")
        win.split.setSizes([800, 420])
        win._remember_queue_width()
        await asyncio.sleep(1.0)
        assert 400 <= win.queue.width() <= 440
        assert win.state.get("queue_width") == win.queue.width()
        assert win.state.get("sidebar_collapsed") is True and win.state.get("media_view") == "list"
        win.grab().save(str(OUT / "9_compact.png"))
        win.sidebar.set_collapsed(False, animate=False)
        win.media.set_view_mode("large")
        win.queue.set_view("detail")
        win.media.kind_group.buttons()[4].click()
        await asyncio.sleep(1.0)

        # 最小サイズでも絞り込みの行が重ならず、ボタンの文字が省略されない
        win.resize(win.minimumSize())
        await asyncio.sleep(0.3)
        win.grab().save(str(OUT / "6_min_size.png"))
        assert win.media.btn_date.toolButtonStyle() == win.media.btn_date.toolButtonStyle().ToolButtonIconOnly
        chips = win.media.kind_group.buttons() + win.sidebar.mode_group.buttons()
        sizes = [(b.text(), b.width(), b.fontMetrics().horizontalAdvance(b.text())) for b in chips]
        assert all(w >= text_w + 16 for _, w, text_w in sizes), f"切り替えボタンの文字が収まっていない: {sizes}"
        last = win.sidebar.mode_group.buttons()[-1]
        assert last.geometry().right() <= win.sidebar.width() - 8, "左の切り替えボタンがはみ出している"
        assert win.media.search.geometry().right() < win.media.btn_date.geometry().left(), "検索欄と日付ボタンが重なっている"
        win.close()

    with loop:
        loop.run_until_complete(run())
    assert not errors, errors

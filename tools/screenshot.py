"""デモモードで GUI を動かし、いくつかの状態のスクリーンショットを撮る（見た目の確認用）。

使い方: python tools/screenshot.py <出力フォルダ> [--offscreen]
--offscreen を付けると、ウィンドウを画面に出さずに撮る。
"""
import asyncio
import os
import sys
from pathlib import Path

if "--offscreen" in sys.argv:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.argv.remove("--offscreen")

import qasync
from PySide6.QtCore import QItemSelectionModel

from tgdl.gui.app import MainWindow, build_app
from tgdl.gui.demo import DemoCore

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
OUT.mkdir(parents=True, exist_ok=True)

app = build_app(sys.argv)
loop = qasync.QEventLoop(app)
asyncio.set_event_loop(loop)


async def run():
    core = DemoCore()
    core.home = OUT / "home"
    win = MainWindow(core)
    win.state.data = {}
    win.resize(1440, 900)
    win.show()

    win._show_setup(need_api=True)
    await asyncio.sleep(0.4)
    win.grab().save(str(OUT / "0_setup.png"))

    await win.enter_workspace()
    await asyncio.sleep(0.3)
    win.sidebar.select(-1001)
    await asyncio.sleep(2.0)
    win.grab().save(str(OUT / "1_grid.png"))

    sm = win.media.grid.selectionModel()
    for row in (1, 2, 5, 9):
        sm.select(win.media.model.index(row), QItemSelectionModel.SelectionFlag.Select)
    await asyncio.sleep(0.3)
    win.grab().save(str(OUT / "2_selected.png"))

    win.media._save()
    await asyncio.sleep(0.9)
    win.grab().save(str(OUT / "3_saving.png"))

    win.preview.show_item(win.media.model.items[3])
    await asyncio.sleep(0.8)
    win.grab().save(str(OUT / "4_preview.png"))
    win.preview.close_preview()

    win.media.kind_group.buttons()[4].click()  # ファイル
    await asyncio.sleep(1.0)
    win.grab().save(str(OUT / "5_files.png"))
    app.quit()


with loop:
    loop.run_until_complete(run())

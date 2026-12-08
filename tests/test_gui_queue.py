"""保存パネル: 全体の進み具合と、失敗したファイルの再取得。すべて作り物のデータで確かめる。"""

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
qasync = pytest.importorskip("qasync")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tgdl.downloader import Result  # noqa: E402
from tgdl.gui.app import MainWindow, build_app  # noqa: E402
from tgdl.gui.demo import DemoCore, _DemoDownloader  # noqa: E402
from tgdl.gui.models import ChatItem, MediaItem  # noqa: E402
from tgdl.gui.queue_panel import QueuePanel  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "build" / "gui-shots"
CHAT = ChatItem(id=-1, title="テスト", kind="supergroup", protected=True)


@pytest.fixture(scope="module")
def app():
    return build_app([])


def item(mid: int) -> MediaItem:
    return MediaItem(chat_id=-1, msg_id=mid, date=datetime(2026, 12, 7, tzinfo=timezone.utc), kind="photo",
                     size=1000, name=None, text="")


@pytest.fixture
def panel(app):
    p = QueuePanel()
    p.resize(320, 700)
    p.show()
    QApplication.processEvents()
    yield p
    p.close()


def add(panel, *mids):
    return [panel.add((-1, m), item(m), CHAT) for m in mids]


def click(row):
    pos = QPointF(row.rect().center())
    for kind, btns in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                       (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(row, QMouseEvent(kind, pos, QPointF(row.mapToGlobal(pos.toPoint())),
                                                Qt.MouseButton.LeftButton, btns, Qt.KeyboardModifier.NoModifier))


def test_overall_progress_counts_bytes_and_files(panel):
    assert panel.overall_box.isHidden()
    a, b, c, d = add(panel, 1, 2, 3, 4)
    assert not panel.overall_box.isHidden()
    a.start(100)
    a.progress(50, 100)
    b.start(100)
    b.finish(Result(2, "done", Path("x.jpg"), size=100))
    c.finish(Result(3, "failed", reason="切断"))
    o = panel.overall
    assert (o.total, o.finished, o.done, o.failed) == (4, 2, 1, 1)
    assert o.fraction == pytest.approx((0.5 + 1 + 1 + 0) / 4)
    assert o.running and o.title_text() == "保存中  2 / 4 件"
    d.start(100)
    d.finish(Result(4, "skipped", reason="保存済み"))
    a.finish(Result(1, "done", Path("a.jpg"), size=100))
    assert not o.running and o.fraction == 1.0
    assert o.detail_text() == "2 件保存、1 件は保存済み、1 件失敗"


def test_new_batch_starts_after_everything_finished(panel):
    a, = add(panel, 1)
    a.finish(Result(1, "done", Path("a.jpg"), size=1))
    b, c = add(panel, 2, 3)
    assert panel.overall.total == 2  # 終わった 1 件目は数えない
    d, = add(panel, 4)                # 保存中に足したものは同じまとまり
    assert panel.overall.total == 3


def test_retry_button_and_row_click(panel):
    got = []
    panel.retry_requested.connect(got.append)
    a, b, c = add(panel, 1, 2, 3)
    assert panel.btn_retry.isHidden()
    a.finish(Result(1, "failed", reason="切断"))
    c.finish(Result(3, "failed", reason="切断"))
    b.finish(Result(2, "done", Path("b.jpg"), size=1))
    assert not panel.btn_retry.isHidden()
    assert panel.btn_retry.text() == "2 件を再取得"
    panel.btn_retry.click()
    assert sorted(r.item.msg_id for r in got[-1]) == [1, 3]
    click(c)
    assert [r.item.msg_id for r in got[-1]] == [3]
    click(b)  # 保存できた行は再取得しない
    assert len(got) == 2


def test_clear_keeps_failed_rows(panel):
    a, b = add(panel, 1, 2)
    a.finish(Result(1, "failed", reason="切断"))
    b.finish(Result(2, "done", Path("b.jpg"), size=1))
    panel.clear_finished()
    assert list(panel.rows) == [(-1, 1)]
    assert not panel.btn_retry.isHidden()


def test_demo_retry_end_to_end(app, tmp_path):
    """デモ（Telegram に接続しない）で、失敗 → もう一度保存 → すべて保存できる。"""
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
        await win.enter_workspace()
        win.sidebar.select(-1001)
        await asyncio.sleep(2.0)
        items = win.media.model.items
        bad = [i for i in items if _DemoDownloader.fails_first(i.msg_id)][:2]
        good = [i for i in items if not _DemoDownloader.fails_first(i.msg_id)][:3]
        assert len(bad) == 2
        win.enqueue(win.media.chat, bad + good)
        await asyncio.sleep(0.5)
        assert win.queue.overall.running
        await asyncio.sleep(3.5)
        assert len(win.queue.failed_rows) == 2
        assert not win.queue.overall.running
        OUT.mkdir(parents=True, exist_ok=True)
        win.grab().save(str(OUT / "7_failed.png"))

        win.queue.btn_retry.click()
        await asyncio.sleep(0.6)
        assert win.queue.overall.running and win.queue.overall.total == 2
        win.grab().save(str(OUT / "8_retrying.png"))
        await asyncio.sleep(2.5)
        assert not win.queue.failed_rows
        assert all(r.state == "done" for r in win.queue.rows.values())
        assert win.queue.btn_retry.isHidden()
        win.close()

    with loop:
        loop.run_until_complete(run())
    assert not errors, errors


class FakeTask:
    def __init__(self):
        self.cancelled = False

    def done(self):
        return False

    def cancel(self):
        self.cancelled = True


def test_view_modes_change_row_height(panel):
    a, = add(panel, 1)
    assert a.height() == 62
    seen = []
    panel.view_changed.connect(lambda v, f: seen.append((v, f)))
    panel.set_view("compact")
    assert a.height() == 34
    b, = add(panel, 2)  # 後から足した行も同じ表示
    assert b.height() == 34
    assert seen[-1] == ("compact", "all")
    a.start(100)
    a.progress(30, 100)
    b.finish(Result(2, "failed", reason="x"))
    panel.grab()  # コンパクト表示を描いても落ちない


def test_filter_hides_rows(panel):
    a, b, c = add(panel, 1, 2, 3)
    a.finish(Result(1, "done", Path("a.jpg"), size=1))
    b.finish(Result(2, "failed", reason="x"))
    panel.set_filter("problem")
    assert [r.isHidden() for r in (a, b, c)] == [True, False, True]
    panel.set_filter("active")
    assert [r.isHidden() for r in (a, b, c)] == [True, True, False]
    c.finish(Result(3, "done", Path("c.jpg"), size=1))
    assert c.isHidden() and not panel.empty.isHidden()  # 当てはまる行がなくなったら案内を出す
    panel.set_filter("all")
    assert not any(r.isHidden() for r in (a, b, c))


def test_cancel_row_and_cancel_all(panel):
    a, b, c = add(panel, 1, 2, 3)
    a.task, b.task = FakeTask(), FakeTask()
    a.start(100)
    assert not panel.btn_stop.isHidden()
    # 右端の × を押すと、その行だけ止める
    pos = a.action_rect().center()
    for kind, btns in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                       (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(a, QMouseEvent(kind, pos, QPointF(a.mapToGlobal(pos.toPoint())),
                                              Qt.MouseButton.LeftButton, btns, Qt.KeyboardModifier.NoModifier))
    assert a.task.cancelled and not b.task.cancelled
    # 「残りを中止」は全部。タスクがまだない行も止める印が付く
    panel.btn_stop.click()
    assert b.task.cancelled and c.cancel_requested
    a.finish(Result(1, "cancelled", reason="中止しました"))
    b.finish(Result(2, "cancelled", reason="中止しました"))
    c.finish(Result(3, "cancelled", reason="中止しました"))
    assert panel.btn_stop.isHidden()
    assert panel.overall.title_text() == "完了（中止あり）"
    assert panel.btn_retry.text() == "3 件を再取得"  # 中止したものもやり直せる


def test_demo_cancel_end_to_end(app, tmp_path):
    """デモで、保存中の 1 件と待機中の 1 件を止める。他は最後まで保存される。"""
    loop = qasync.QEventLoop(app, already_running=False)
    asyncio.set_event_loop(loop)
    errors: list[str] = []

    async def run():
        core = DemoCore()
        core.home = tmp_path
        win = MainWindow(core)
        win.toast_error = errors.append
        win.resize(1440, 900)
        win.show()
        await win.enter_workspace()
        win.sidebar.select(-1001)
        await asyncio.sleep(2.0)
        items = [i for i in win.media.model.items if not _DemoDownloader.fails_first(i.msg_id)][:5]
        win.enqueue(win.media.chat, items)
        await asyncio.sleep(0.4)
        rows = [win.queue.row(i.key) for i in items]
        running = next(r for r in rows if r.state == "running")
        waiting = next(r for r in rows if r.state == "waiting")
        assert win.media.model.find(running.item.key).extra["dl"]["state"] == "running"
        running.cancel()
        waiting.cancel()
        await asyncio.sleep(0.3)
        assert running.state == waiting.state == "cancelled"
        assert "dl" not in win.media.model.find(running.item.key).extra  # 一覧の「保存中」も消える
        await asyncio.sleep(4.0)
        others = [r for r in rows if r not in (running, waiting)]
        assert all(r.state == "done" for r in others)
        assert win.queue.overall.cancelled == 2
        win.close()

    with loop:
        loop.run_until_complete(run())
    assert not errors, errors


def test_saving_again_while_busy_is_skipped(app, tmp_path):
    """保存中・待機中のものをもう一度保存しても、2 回目は始めない（前のほうを止められなくなるのを防ぐ）。"""
    loop = qasync.QEventLoop(app, already_running=False)
    asyncio.set_event_loop(loop)
    errors: list[str] = []
    starts: dict[int, int] = {}

    class Counting(_DemoDownloader):
        async def _one(self, msg):
            starts[msg.id] = starts.get(msg.id, 0) + 1
            return await super()._one(msg)

    async def run():
        core = DemoCore()
        core.home = tmp_path
        core.downloader = lambda reporter: Counting(reporter, core.download_sem, core.attempts)
        win = MainWindow(core)
        win.toast_error = errors.append
        win.resize(1440, 900)
        win.show()
        await win.enter_workspace()
        win.sidebar.select(-1001)
        await asyncio.sleep(2.0)
        ok = [i for i in win.media.model.items if not _DemoDownloader.fails_first(i.msg_id)]
        busy, fresh = ok[0], ok[1]
        win.enqueue(win.media.chat, [busy])
        await asyncio.sleep(0.4)
        first = win.queue.row(busy.key)
        assert first.state == "running"
        win.enqueue(win.media.chat, [busy, fresh])  # 保存中のものと、まだのものを一緒に
        await asyncio.sleep(0.3)
        assert win.queue.row(busy.key) is first  # 行は置き換わらない
        assert win.queue.row(fresh.key) is not None  # まだのものは始まる
        win.queue.cancel_all()  # 「残りを中止」で両方止まる
        await asyncio.sleep(0.4)
        assert first.state == "cancelled" and win.queue.row(fresh.key).state == "cancelled"
        await asyncio.sleep(2.5)
        assert first.state == "cancelled"  # あとから「完了」に書き換わらない
        assert starts[busy.msg_id] == 1
        win.enqueue(win.media.chat, [busy])  # 終わったもの（中止）はもう一度保存できる
        await asyncio.sleep(0.4)
        assert win.queue.row(busy.key) is not first
        win.queue.cancel_all()
        await asyncio.sleep(0.3)
        win.close()

    with loop:
        loop.run_until_complete(run())
    assert not errors, errors

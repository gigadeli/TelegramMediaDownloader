"""途中で失敗したあとに、理由が出てやり直せること・記録が失われないこと。すべて作り物で確かめる。"""

import asyncio
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
qasync = pytest.importorskip("qasync")

from PySide6.QtWidgets import QPushButton  # noqa: E402

from tgdl import config  # noqa: E402
from tgdl.gui import core as core_mod  # noqa: E402
from tgdl.gui.app import MainWindow, build_app  # noqa: E402
from tgdl.gui.core import Core  # noqa: E402
from tgdl.gui.demo import DemoCore  # noqa: E402
from tgdl.gui.models import ChatItem, MediaItem  # noqa: E402
from tgdl.store import Store  # noqa: E402


def run(coro):
    app = build_app([])
    loop = qasync.QEventLoop(app, already_running=False)
    asyncio.set_event_loop(loop)
    with loop:
        return loop.run_until_complete(coro)


async def until(cond, timeout=8.0):
    end = asyncio.get_event_loop().time() + timeout
    while not cond():
        assert asyncio.get_event_loop().time() < end, "時間内に終わらなかった"
        await asyncio.sleep(0.02)


def write_config(tmp_path, text='[telegram]\napi_id = 1\napi_hash = "x"\n') -> Path:
    path = tmp_path / "app" / "config.toml"
    path.parent.mkdir()
    path.write_text(text, encoding="utf-8")
    return path


class Flaky(DemoCore):
    """最初の 1 回だけ、指定した段階で失敗する。"""

    def __init__(self, home, stage, exc):
        super().__init__()
        self.home, self.stage, self.exc = home, stage, exc

    def _fail(self, stage):
        if self.stage == stage:
            self.stage = None
            raise self.exc

    async def connect(self):
        self._fail("connect")
        return await DemoCore.connect(self)

    async def me(self):
        self._fail("me")
        return await super().me()

    async def chats(self):
        self._fail("chats")
        return await super().chats()


@pytest.mark.parametrize("stage", ["connect", "me", "chats"])
@pytest.mark.parametrize("exc, heading", [
    (sqlite3.OperationalError("database is locked"), "ファイルを開けませんでした"),
    (PermissionError(13, "in use"), "ファイルを開けませんでした"),
    (ConnectionError("lost"), "接続できませんでした"),
    (ValueError("unexpected"), "始められませんでした"),
])
def test_start_failure_shows_reason_and_retry(tmp_path, stage, exc, heading):
    async def body():
        win = MainWindow(Flaky(tmp_path, stage, exc))
        win.show()
        await win.boot()
        assert win.stack.currentWidget() is win.setup
        assert win.setup.stack.currentWidget() is win.setup.page_offline
        assert win.setup.page_offline.heading.text() == heading
        assert win.setup.error.isVisible()
        win.setup.btn_reconnect.click()
        await until(lambda: win.stack.currentWidget() is win.workspace and win.chats)
        win.close()

    run(body())


class FakeClient:
    def __init__(self, log_out_ok=True):
        self.up, self.log_out_ok, self.disconnects = False, log_out_ok, 0

    def is_connected(self):
        return self.up

    async def connect(self):
        self.up = True

    async def disconnect(self):
        self.up = False
        self.disconnects += 1

    async def is_user_authorized(self):
        return False

    async def sign_in(self, **_):
        if not self.up:
            raise ConnectionError("Cannot send requests while disconnected")

    async def log_out(self):
        if self.log_out_ok:
            self.up = False
        return self.log_out_ok


@pytest.mark.parametrize("step", ["code", "password"])
def test_sign_in_reconnects(tmp_path, monkeypatch, step):
    client = FakeClient()
    monkeypatch.setattr(core_mod, "make_client", lambda cfg: client)

    async def body():
        core = Core(write_config(tmp_path))
        await core.connect()
        client.up = False
        await getattr(core, f"sign_in_{step}")("12345")
        assert client.up

    run(body())


def test_password_page_can_go_back(tmp_path):
    async def body():
        core = DemoCore()
        core.home = tmp_path
        setup = MainWindow(core).setup
        setup._go(setup.page_password)
        next(b for b in setup.page_password.findChildren(QPushButton) if "電話番号" in b.text()).click()
        assert setup.stack.currentWidget() is setup.page_phone

    run(body())


@pytest.mark.parametrize("ok", [True, False])
def test_log_out_never_leaves_connection(tmp_path, monkeypatch, ok):
    client = FakeClient(ok)
    monkeypatch.setattr(core_mod, "make_client", lambda cfg: client)

    async def body():
        core = Core(write_config(tmp_path))
        await core.connect()
        await core.log_out()
        assert not client.up and core.client is None
        assert client.disconnects == (0 if ok else 1)

    run(body())


def test_broken_config_is_reported_on_submit(tmp_path):
    path = write_config(tmp_path, "[telegram\n")

    async def body():
        win = MainWindow(Core(path))
        win.show()
        await win.boot()
        win.setup.error.setText("")
        win.setup.api_id.setText("1")
        win.setup.api_hash.setText("a" * 32)
        win.setup.btn_api.click()
        assert win.setup.error.isVisible() and str(path) in win.setup.error.text()
        assert path.read_text(encoding="utf-8") == "[telegram\n"  # 勝手に書き換えない

    run(body())


def _lock_reads(monkeypatch, times):
    real, left = Path.read_text, [times]

    def read_text(self, *a, **k):
        if self.name == "account.json" and left[0] > 0:
            left[0] -= 1
            raise PermissionError(13, "in use")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", read_text)


def test_locked_account_mark_is_not_overwritten(tmp_path, monkeypatch):
    assert config.account_home(tmp_path, 111) == tmp_path
    _lock_reads(monkeypatch, 1)
    assert config.account_home(tmp_path, 222) == tmp_path / "accounts" / "222"
    assert config.account_home(tmp_path, 111) == tmp_path


@pytest.mark.parametrize("broken", [False, True])
def test_unreadable_account_mark_is_an_error(tmp_path, monkeypatch, broken):
    config.account_home(tmp_path, 111)
    mark = tmp_path / "account.json"
    if broken:
        mark.write_text("{", encoding="utf-8")
    else:
        _lock_reads(monkeypatch, 99)
    before = mark.read_bytes()
    with pytest.raises(config.ConfigError):
        config.account_home(tmp_path, 222)
    assert mark.read_bytes() == before


def test_failed_resave_keeps_saved_record(tmp_path):
    saved = tmp_path / "a.jpg"
    saved.write_bytes(b"x")
    with Store(tmp_path / "h.sqlite3") as store:
        store.mark_done(-1, 5, 9, saved, 1)
        store.mark_failed(-1, 5, 9, "boom")
        assert store.done_path(-1, 5) == saved
        saved.unlink()  # ファイルがもう無ければ、失敗として残す
        store.mark_failed(-1, 5, 9, "boom")
        assert store.get(-1, 5).status == "failed"


def test_retry_keeps_force(tmp_path, monkeypatch):
    chat = ChatItem(id=-1001, title="テスト", kind="supergroup", protected=True)
    items = [MediaItem(chat_id=chat.id, msg_id=n, date=datetime(2025, 1, 1, tzinfo=timezone.utc), kind="photo",
                       size=1, name=None, text="", grouped_id=None) for n in (1, 2)]

    async def body():
        core = DemoCore()
        core.home = tmp_path
        win = MainWindow(core)
        calls = []

        async def download(chat, items, rows, force):
            calls.append((force, [i.msg_id for i in items]))
            for r in rows:
                r.state = "failed"

        monkeypatch.setattr(win, "_download", download)
        win.enqueue(chat, items[:1], force=True)
        win.enqueue(chat, items[1:])
        await until(lambda: len(calls) == 2)
        calls.clear()
        win._retry(list(win.queue.rows.values()))
        await until(lambda: len(calls) == 2)
        assert sorted(calls) == [(False, [2]), (True, [1])]

    run(body())

"""ログアウト・接続のやり直し・保存先・日付・CLI の負数 ID など、操作の組み合わせ。すべて作り物で確かめる。"""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
qasync = pytest.importorskip("qasync")

from PySide6.QtCore import QDate  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402
from typer.testing import CliRunner  # noqa: E402

from tgdl import cli, config  # noqa: E402
from tgdl.browser import ChatInfo  # noqa: E402
from tgdl.gui import core as core_mod  # noqa: E402
from tgdl.gui.app import MainWindow, build_app  # noqa: E402
from tgdl.gui.core import Core  # noqa: E402
from tgdl.gui.demo import DemoCore  # noqa: E402
from tgdl.gui.media_view import MediaView  # noqa: E402
from tgdl.gui.models import ChatItem, MediaItem  # noqa: E402
from tgdl.gui.queue_panel import QueuePanel  # noqa: E402
from tgdl.gui.settings_dialog import SettingsDialog  # noqa: E402
from tgdl.gui.widgets import ElidedLabel  # noqa: E402
from tgdl.downloader import Result  # noqa: E402

BASE = datetime(2025, 1, 15, 20, tzinfo=timezone.utc)
CHAT = ChatItem(id=-1001, title="テスト", kind="supergroup", protected=True)


def run(coro):
    app = build_app([])
    loop = qasync.QEventLoop(app, already_running=False)
    asyncio.set_event_loop(loop)
    with loop:
        return loop.run_until_complete(coro)


def media(msg_id, gid=None, size=1000):
    return MediaItem(chat_id=CHAT.id, msg_id=msg_id, date=BASE, kind="photo", size=size, name=None, text="",
                     grouped_id=gid, message=SimpleNamespace(id=msg_id))


async def until(cond, timeout=8.0):
    end = asyncio.get_event_loop().time() + timeout
    while not cond():
        assert asyncio.get_event_loop().time() < end, "時間内に終わらなかった"
        await asyncio.sleep(0.02)


# ---------------------------------------------------------------- 1. ログアウト

class TwoUsers(DemoCore):
    """ログインし直すと別の人になる。"""

    connect = DemoCore.connect  # 継承しただけだと QObject.connect が先に見つかる

    def __init__(self, home):
        super().__init__()
        self.home, self.user = home, "A"

    async def me(self):
        return ChatItem(id=1 if self.user == "A" else 2, title=self.user, kind="user", protected=None)

    async def chats(self):
        return [ChatItem(id=-1001 if self.user == "A" else -2002, title=f"{self.user} のチャット",
                         kind="channel", protected=True)]

    async def log_out(self):
        await super().log_out()
        self.user = "B"


async def open_window(core):
    win = MainWindow(core)
    win.state.data = {}
    win.show()
    await win.boot()
    return win


def test_logout_clears_previous_user(tmp_path):
    async def body():
        win = await open_window(TwoUsers(tmp_path))
        win.setup.phone.setText("+819000000000")
        win.setup.password.setText("secret")
        win.sidebar.select(-1001)
        await until(lambda: win.media.model.items)
        win.media.search.setText("今日")
        win.media.grid.selectAll()
        win.enqueue(win.media.chat, win.media.model.items[:2])
        await until(lambda: win.queue.active_count == 0)
        win.preview.show_item(win.media.model.items[0])
        win.media.reload()  # 読み込みの途中でログアウトする

        await win._logout()
        assert win.stack.currentWidget() is win.setup
        assert all(not f.text() for f in (win.setup.phone, win.setup.code, win.setup.password))
        await win.core.sign_in_code("1")
        await win.enter_workspace()
        await asyncio.sleep(0.5)
        assert [c.title for c in win.sidebar.model.rows] == ["B のチャット"]
        assert win.media.chat is None and not win.media.model.items
        assert not win.media.grid.selected_rows() and not win.media.search.text()
        assert win.media.title.text() == "チャットを選んでください"
        assert not win.queue.rows and not win.queue.overall_box.isVisible()
        assert not win.preview.isVisible() and not win.toast.isVisible()
        win.close()

    run(body())


def test_logout_while_saving_asks_first(tmp_path):
    async def body():
        win = await open_window(TwoUsers(tmp_path))
        win.sidebar.select(-1001)
        await until(lambda: win.media.model.items)
        win.enqueue(win.media.chat, win.media.model.items[:4])
        await until(lambda: any(r.state == "running" for r in win.queue.rows.values()))

        def ask(label):
            win._ask_logout()
            box = win.findChildren(QMessageBox)[-1]
            assert "4 件" in box.text() and "中止" in box.text()
            next(b for b in box.buttons() if b.text() == label).click()

        ask("キャンセル")
        await asyncio.sleep(0.1)
        assert win.core.logged_in and win.queue.active_count
        ask("中止してログアウト")
        await until(lambda: win.stack.currentWidget() is win.setup)
        assert not win.core.logged_in and not win.queue.rows and not win._saving
        win.close()

    run(body())


def test_failed_logout_keeps_workspace(tmp_path):
    class Offline(TwoUsers):
        connect = DemoCore.connect

        async def log_out(self):
            raise ConnectionError("x")

    async def body():
        win = await open_window(Offline(tmp_path))
        await win._logout()
        assert win.stack.currentWidget() is win.workspace and win.chats
        assert "ログアウトできませんでした" in win.toast.text()
        win.close()

    run(body())


class FakeClient:
    """Telethon の代わり。"""

    def __init__(self, cfg=None, fail=0, authorized=False, user_id=1):
        self.cfg, self.fail, self.authorized, self.user_id = cfg, fail, authorized, user_id
        self.connected, self.sent, self.disconnects = False, [], 0

    def is_connected(self):
        return self.connected

    async def connect(self):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("つながらない")
        self.connected = True

    async def disconnect(self):
        self.connected, self.disconnects = False, self.disconnects + 1

    async def is_user_authorized(self):
        return self.authorized

    async def send_code_request(self, phone):
        assert self.connected, "つながっていないのにコードを送ろうとした"
        self.sent.append(phone)

    async def get_me(self, input_peer=False):
        if input_peer:
            return SimpleNamespace(user_id=self.user_id)
        return SimpleNamespace(id=self.user_id, first_name="x", last_name=None, username=None, photo=None)

    async def log_out(self):
        self.connected = False
        return True


@pytest.fixture
def real_core(tmp_path, monkeypatch):
    """本物の Core に偽のクライアントを渡す。"""
    made = []
    plan = {"fail": 0, "authorized": False, "user_id": 1}

    def make(cfg):
        made.append(FakeClient(cfg, **plan))
        return made[-1]

    monkeypatch.setattr(core_mod, "make_client", make)
    monkeypatch.setattr(core_mod.utils, "get_display_name", lambda me: "名前")

    async def chats(_client):
        return []

    monkeypatch.setattr(core_mod, "list_chats", chats)

    def build():
        core = Core(tmp_path / "home" / "config.toml")
        core.save_api(1, "old")
        return core

    return SimpleNamespace(build=build, made=made, plan=plan)


def test_history_and_thumbs_are_separate_per_account(tmp_path, real_core):
    async def body():
        core = real_core.build()
        item = media(50)
        real_core.plan.update(authorized=True, user_id=1)
        await core.connect()
        await core.me()
        saved = tmp_path / "a.jpg"
        saved.write_bytes(b"x")
        core.store.mark_done(777, 50, None, saved, 1)  # 個人チャット 777 の投稿 50
        thumb_a, key_a = core._thumb_path(item), core.account_key
        await core.log_out()

        real_core.plan.update(user_id=2)
        await core.connect()
        await core.me()
        assert core.store.done_path(777, 50) is None, "別の人の投稿が保存済みになった"
        assert core._thumb_path(item) != thumb_a
        assert key_a == "" and core.account_key
        await core.log_out()

        real_core.plan.update(user_id=1)
        await core.connect()
        await core.me()
        assert core.store.done_path(777, 50) == saved, "元の人の履歴が消えた"
        assert saved.exists()
        await core.close()

    run(body())


def test_existing_history_belongs_to_first_account(tmp_path):
    (tmp_path / "history.sqlite3").write_bytes(b"")
    assert config.account_home(tmp_path, 5) == tmp_path
    assert config.account_home(tmp_path, 6) != tmp_path
    assert config.account_home(tmp_path, 5) == tmp_path


# ---------------------------------------------------------------- 3. 接続のやり直し

def test_reconnect_after_failed_start(real_core):
    async def body():
        real_core.plan.update(fail=1, authorized=True)
        win = await open_window(real_core.build())
        assert win.setup.stack.currentWidget() is win.setup.page_offline
        win.setup.btn_reconnect.click()
        await until(lambda: win.stack.currentWidget() is win.workspace)
        assert len(real_core.made) == 1
        await win.core.close()
        win.close()

    run(body())


def test_send_code_reconnects_first(real_core):
    async def body():
        win = await open_window(real_core.build())
        s, client = win.setup, real_core.made[0]
        assert s.stack.currentWidget() is s.page_phone
        s.phone.setText("+81 90")
        client.connected, client.fail = False, 1
        await s._phone()
        assert not client.sent and s.stack.currentWidget() is s.page_offline
        s.btn_reconnect.click()
        await until(lambda: s.stack.currentWidget() is s.page_phone and win.stack.currentWidget() is s)
        assert s.phone.text() == "+81 90", "つなぎ直しで電話番号が消えた"
        await s._phone()
        assert client.sent == ["+8190"] and s.stack.currentWidget() is s.page_code
        await win.core.close()
        win.close()

    run(body())


def test_changed_api_makes_new_client(real_core):
    async def body():
        win = await open_window(real_core.build())
        s = win.setup
        s._edit_api()
        assert (s.api_id.text(), s.api_hash.text()) == ("1", "old")
        assert s.api_hash.echoMode() == QLineEdit.EchoMode.Password
        s.show_hash.setChecked(True)
        assert s.api_hash.echoMode() == QLineEdit.EchoMode.Normal
        s.api_hash.setText("new")
        s.btn_api.click()
        await until(lambda: len(real_core.made) == 2 and s.stack.currentWidget() is s.page_phone)
        old, new = real_core.made
        assert old.disconnects == 1 and new.cfg.api_hash == "new" and new.connected
        await win.core.close()
        win.close()

    run(body())


# ---------------------------------------------------------------- 2. 一括選択とアルバム

class Pages:
    """投稿番号の新しい順に 60 件ずつ返す。"""

    def __init__(self, items):
        self.items = items

    async def media_page(self, chat, *, kinds, until, search, offset_id, limit=60):
        found = [i for i in self.items if not offset_id or i.msg_id < offset_id]
        return [i for i in found if until is None or i.date < until][:limit]

    async def thumbnail(self, item):
        return None


def test_select_label_and_split_album():
    album = {59, 60, 61, 62}  # 59〜62 番目の 4 件が同じアルバム
    items = [media(1000 - n, gid=7 if n in album else None) for n in range(1, 131)]

    async def body():
        v = MediaView(Pages(items))
        v.resize(900, 700)
        v.show()
        v.set_chat(CHAT)
        await until(lambda: v.model.items)
        n = len(v.model.items)
        assert v.btn_all.isVisible() and v.btn_all.text() == f"読み込み済みの {n} 件を選択"
        v.btn_all.click()
        assert len(v.grid.selected_rows()) == n and v.btn_save.text() == f"{n} 件を保存"
        # アルバムは途中で切れたまま並ばない
        assert all(i.grouped_id is None for i in v.model.items)

        while v._has_more:
            v.load_more()
            await until(lambda: not v._loading)
        assert [i.msg_id for i in v.model.items] == [i.msg_id for i in items], "漏れか重複がある"
        assert v.btn_all.text() == "すべて選択"
        v.grid.clearSelection()
        v._select_album(7)
        got = v.grid.selected_items()
        assert len(got) == 4 and {i.album_count for i in got} == {4}
        sent = []
        v.save_requested.connect(lambda _c, its: sent.extend(its))
        v._save()
        assert sent == got
        v.close()

    run(body())


def test_page_made_of_one_group_still_advances():
    # ありえない大きさのグループでも読み込みが止まらない
    items = [media(1000 - n, gid=7) for n in range(70)]

    async def body():
        v = MediaView(Pages(items))
        v.set_chat(CHAT)
        await until(lambda: v.model.items)
        v.load_more()
        await until(lambda: len(v.model.items) == 70)

    run(body())


# ---------------------------------------------------------------- 4. 保存先

def test_settings_reject_bad_root(tmp_path):
    build_app([])
    path = tmp_path / "config.toml"
    config.update(path, telegram={"api_id": 1, "api_hash": "x"}, download={"root": str(tmp_path / "ok")})
    before = path.read_text(encoding="utf-8")
    a_file = tmp_path / "file.txt"
    a_file.write_text("x")
    dlg = SettingsDialog(path, "x")
    for bad in ("", "   ", "relative", str(a_file), str(a_file / "sub")):
        dlg.root.setText(bad)
        dlg._save()
        assert not dlg.root_error.isHidden() and dlg.root_error.text(), bad
        assert dlg.result() == 0 and path.read_text(encoding="utf-8") == before
    new = tmp_path / "new" / "deep"
    dlg.root.setText(str(new))
    assert dlg.root_error.isHidden()
    dlg._save()
    assert dlg.result() == 1 and config.load(path).root == new


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_root_in_file_uses_default(tmp_path, blank):
    path = tmp_path / "config.toml"
    config.update(path, telegram={"api_id": 1, "api_hash": "x"}, download={"root": blank})
    root = config.load(path).root
    assert root.parts[-2:] == ("Downloads", "tgdl") and tmp_path not in root.parents


# ---------------------------------------------------------------- 5. 日付と省略

def test_date_button_tells_condition():
    old = [media(10), media(9)]
    old[0].date = BASE + timedelta(days=3)

    async def body():
        v = MediaView(Pages(old))
        v.resize(560, 600)  # アイコンだけになる幅
        v.show()
        v.set_chat(CHAT)
        await until(lambda: v.model.items)
        assert not v.act_clear_date.isEnabled()
        v._on_date(QDate(2025, 1, 16))
        for w in (560, 1000, 560):
            v.resize(w, 600)
            await asyncio.sleep(0.05)
            assert "2025年1月16日以前" in v.btn_date.toolTip() and "この日を含む" in v.btn_date.accessibleName()
            assert v.btn_date.text() == "2025年1月16日以前"
        await until(lambda: v.model.items)
        assert [i.msg_id for i in v.model.items] == [9]
        v.act_clear_date.trigger()
        assert v.btn_date.toolTip() == "日付へ移動" and not v.btn_date.isChecked()
        await until(lambda: len(v.model.items) == 2)
        v.close()

    run(body())


def test_elided_label_keeps_full_text():
    build_app([])
    w = ElidedLabel("とても長いチャットの名前" * 10)
    w.resize(120, 20)
    w.show()
    QApplication.processEvents()
    assert w.text() == w.toolTip() == "とても長いチャットの名前" * 10
    assert w.minimumSizeHint().width() < 120
    w.resize(w.sizeHint())
    QApplication.processEvents()
    assert w.toolTip() == ""


# ---------------------------------------------------------------- 6. 再取得ボタン

def test_retry_button_survives_clear():
    build_app([])
    p = QueuePanel()
    p.show()
    a = p.add((CHAT.id, 1), media(1), CHAT)
    a.finish(Result(1, "failed", reason="x"))
    p.add((CHAT.id, 2), media(2), CHAT).finish(Result(2, "done", size=1))
    p.clear_finished()
    assert p.btn_retry.isVisible() and p.btn_retry.text() == "1 件を再取得" and not p.overall.isVisible()
    asked = []
    p.retry_requested.connect(asked.extend)
    p.btn_retry.click()
    assert asked == [a]
    p.add((CHAT.id, 1), media(1), CHAT).finish(Result(1, "done", size=1))
    assert len(p.rows) == 1 and not p.btn_retry.isVisible()
    p.clear_finished()
    assert not p.overall_box.isVisible()
    p.close()


# ---------------------------------------------------------------- 8. CLI の負数 ID

@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    seen = {}

    async def with_client(_cfg, fn):
        return await fn(None)

    async def resolve(_client, spec):
        seen["chat"] = spec
        return ChatInfo(-1001234567890, "t", "channel", True, None, None)

    async def nothing(*_a, **kw):
        seen.update(kw)
        return
        yield

    async def fetch(_client, _entity, ids, *, single=False):
        seen.update(ids=ids, single=single)
        return [], []

    async def download(*_a, **_k):
        return []

    cfg = SimpleNamespace(types=("photo",))
    monkeypatch.setattr(cli, "_load_config", lambda: cfg)
    monkeypatch.setattr(cli, "_with_client", with_client)
    monkeypatch.setattr(cli, "resolve_chat", resolve)
    monkeypatch.setattr(cli, "iter_media", nothing)
    monkeypatch.setattr(cli, "fetch_messages", fetch)
    monkeypatch.setattr(cli, "_download", download)
    return lambda *args: (CliRunner().invoke(cli.app, list(args)), seen)


@pytest.mark.parametrize("args", [
    ("list", "-1001234567890", "--type", "photo,video", "-n", "5"),
    ("list", "-n", "5", "--type", "photo,video", "--", "-1001234567890"),
])
def test_list_accepts_negative_id(fake_cli, args):
    res, seen = fake_cli(*args)
    assert res.exit_code == 0, res.output
    assert seen["chat"] == "-1001234567890" and seen["limit"] == 5 and seen["kinds"] == ("photo", "video")


def test_get_and_dump_accept_negative_id(fake_cli):
    res, seen = fake_cli("get", "-1001234567890", "1234,1240", "1300-1302", "--single")
    assert res.exit_code == 0, res.output
    assert seen["chat"] == "-1001234567890" and seen["ids"] == [1234, 1240, 1300, 1301, 1302] and seen["single"]
    res, _ = fake_cli("dump", "-1001234567890", "-y")
    assert res.exit_code == 0, res.output


def test_mistyped_option_is_still_reported(fake_cli):
    res, _ = fake_cli("list", "名前", "--lmit", "5")
    assert res.exit_code == 2 and "No such option" in res.output


def test_cli_download_uses_account_history(tmp_path, monkeypatch):
    used = []

    class Dl:
        def __init__(self, _client, store, *_a, **_k):
            used.append(store)

        async def download(self, *_a):
            used.append([r[2] for r in used[0]._db.execute("PRAGMA database_list")][0])
            return []

    monkeypatch.setattr(cli, "Downloader", Dl)
    cfg = config.Config(api_id=1, api_hash="x", root=tmp_path, home=tmp_path / "h")
    config.account_home(cfg.home, 1)
    asyncio.run(cli._download(FakeClient(user_id=2), cfg, None, [], kinds=None, root=None, force=False))
    assert os.path.join("accounts", "2") in used[1]

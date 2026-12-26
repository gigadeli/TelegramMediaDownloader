"""別の投稿に付いた同じファイル（転送など）を、ダウンロードせずに飛ばす。"""

import asyncio
import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from tgdl import config  # noqa: E402
from tgdl.browser import ChatInfo  # noqa: E402
from tgdl.downloader import Downloader  # noqa: E402
from tgdl.store import Store  # noqa: E402

CHAT = ChatInfo(id=-1001, title="元", kind="channel", protected=True, username=None, entity=object())
OTHER = replace(CHAT, id=-1002, title="転送先")


def message(mid, media_id):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from telethon.tl import types as tl

    doc = tl.Document(id=media_id, access_hash=0, file_reference=b"", date=None, mime_type="video/mp4", size=4,
                      dc_id=1, attributes=[tl.DocumentAttributeFilename("a.mp4")])
    return SimpleNamespace(id=mid, grouped_id=None, date=datetime(2026, 12, 7, tzinfo=timezone.utc),
                           media=tl.MessageMediaDocument(document=doc), message="")


class Client:
    def __init__(self, fail=0):
        self.downloads, self.fail = 0, fail

    async def download_media(self, msg, file, progress_callback=None):
        await asyncio.sleep(0.01)  # 同時に走る余地を作る
        if self.fail:
            self.fail -= 1
            raise ValueError("boom")
        self.downloads += 1
        file.write(b"data")


@pytest.fixture
def cfg(tmp_path):
    return config.Config(api_id=1, api_hash="x", root=tmp_path / "dl", concurrency=3, home=tmp_path)


@pytest.fixture
def store(cfg):
    with Store(cfg.db_path) as s:
        yield s


def save(store, cfg, client, *jobs, force=False):
    """jobs を同時に保存する。画面と同じく、チャットごとに別の Downloader を使う。"""
    async def body():
        return await asyncio.gather(*(
            Downloader(client, store, cfg, force=force).download_message(chat, m) for chat, m in jobs))
    return asyncio.run(asyncio.wait_for(body(), 10))


def test_forwarded_file_is_skipped(store, cfg):
    client = Client()
    [first] = save(store, cfg, client, (CHAT, message(1, 77)))
    [second] = save(store, cfg, client, (OTHER, message(9, 77)))
    assert (second.status, second.reason, second.path) == ("skipped", "同じファイルを保存済み", first.path)
    assert client.downloads == 1
    assert store.done_path(OTHER.id, 9) == first.path  # 一覧でも保存済みになる


def test_same_file_at_the_same_time_is_downloaded_once(store, cfg):
    client = Client()
    results = save(store, cfg, client, *((c, message(n, 77)) for c in (CHAT, OTHER) for n in range(1, 6)))
    assert sorted(r.status for r in results) == ["done"] + ["skipped"] * 9
    assert client.downloads == 1 and len(list(cfg.root.rglob("*.mp4"))) == 1


def test_next_one_is_downloaded_when_first_fails(store, cfg):
    results = save(store, cfg, Client(fail=1), (CHAT, message(1, 77)), (OTHER, message(1, 77)))
    assert [r.status for r in results] == ["failed", "done"]


def test_waiting_duplicate_can_be_cancelled(store, cfg):
    async def body():
        dl = Downloader(Client(), store, cfg)
        a = asyncio.create_task(dl.download_message(CHAT, message(1, 77)))
        b = asyncio.create_task(dl.download_message(OTHER, message(1, 77)))
        await asyncio.sleep(0)
        b.cancel()
        return await asyncio.gather(a, b, return_exceptions=True)

    a, b = asyncio.run(body())
    assert a.status == "done" and isinstance(b, asyncio.CancelledError)


@pytest.mark.parametrize("change", ["deleted", "edited"])
def test_downloads_when_original_is_gone(store, cfg, change):
    client = Client()
    [first] = save(store, cfg, client, (CHAT, message(1, 77)))
    first.path.unlink() if change == "deleted" else first.path.write_bytes(b"changed")
    [second] = save(store, cfg, client, (OTHER, message(1, 77)))
    assert second.status == "done" and second.path.read_bytes() == b"data"


def test_different_file_with_same_name_is_kept(store, cfg):
    results = save(store, cfg, Client(), (CHAT, message(1, 77)), (CHAT, message(2, 78)))
    assert [r.status for r in results] == ["done", "done"]


@pytest.mark.parametrize("force, enabled", [(True, True), (False, False)])
def test_force_or_setting_off_saves_again(store, cfg, force, enabled):
    cfg.skip_duplicates = enabled
    client = Client()
    results = save(store, cfg, client, (CHAT, message(1, 77)), (OTHER, message(1, 77)), force=force)
    assert [r.status for r in results] == ["done", "done"] and client.downloads == 2


def _write(path, extra=""):
    path.write_text(f'[telegram]\napi_id = 1\napi_hash = "x"\n[download]\n{extra}', encoding="utf-8")
    return path


def test_setting_defaults_on_and_rejects_non_bool(tmp_path):
    assert config.load(_write(tmp_path / "a.toml")).skip_duplicates is True
    with pytest.raises(config.ConfigError):
        config.load(_write(tmp_path / "b.toml", 'skip_duplicates = "no"'))


def test_settings_dialog_saves_choice(tmp_path):
    pytest.importorskip("qasync")
    from tgdl.gui.app import build_app
    from tgdl.gui.settings_dialog import SettingsDialog

    build_app([])
    path = _write(tmp_path / "c.toml")
    dlg = SettingsDialog(path, "")
    assert dlg.skip_duplicates.isChecked()
    dlg.root.setText(str(tmp_path / "dl"))
    dlg.skip_duplicates.setChecked(False)
    dlg._save()
    assert config.load(path).skip_duplicates is False

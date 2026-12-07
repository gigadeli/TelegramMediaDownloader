"""ほかのソフト（ウイルス対策ソフトなど）がファイルを使用中のとき。

Windows が返す「別のプロセスが使用中」（WinError 32）を作り物で起こし、
少し待ってやり直すこと・受け取ったデータを捨てないことを確かめる。Telegram には接続しない。
"""

import asyncio
import os
import pathlib

import pytest

from tgdl.config import Config
from tgdl.downloader import Downloader, is_locked, when_unlocked
from tgdl.store import Store

from test_downloader import CHAT, FakeClient, _msg

pytestmark = pytest.mark.skipif(os.name != "nt", reason="WinError は Windows だけ")


def locked(path="x"):
    return OSError(13, "プロセスはファイルにアクセスできません。別のプロセスが使用中です。", str(path), 32)


@pytest.fixture
def cfg(tmp_path):
    return Config(api_id=1, api_hash="x", root=tmp_path / "dl", concurrency=2, home=tmp_path)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept = []

    async def fast(d):
        slept.append(d)

    monkeypatch.setattr("tgdl.downloader.asyncio.sleep", fast)
    return slept


class Notes:
    def __init__(self):
        self.notes, self.finished = [], {}

    def start(self, *a): pass
    def progress(self, *a): pass
    def note(self, text): self.notes.append(text)
    def finish(self, key, r): self.finished[key] = r


def _run(cfg, client, messages, reporter=None):
    with Store(cfg.db_path) as store:
        res = asyncio.run(Downloader(client, store, cfg, reporter=reporter).download(CHAT, messages))
        recs = {m.id: store.get(CHAT.id, m.id) for m in messages}
    return res, recs


def _flaky(monkeypatch, name, times, real):
    """name を times 回だけ「使用中」で失敗させる。"""
    calls = {"n": 0}

    def fn(*a, **k):
        calls["n"] += 1
        if calls["n"] <= times:
            raise locked(a[0] if a else "x")
        return real(*a, **k)

    monkeypatch.setattr(name, fn)
    return calls


def test_is_locked():
    assert is_locked(locked())
    assert isinstance(locked(), PermissionError)
    assert not is_locked(OSError(2, "なし"))
    assert not is_locked(ValueError())


def test_when_unlocked_gives_up_and_raises(no_sleep):
    def always():
        raise locked()

    with pytest.raises(PermissionError):
        asyncio.run(when_unlocked(always))
    assert 10 <= sum(no_sleep) <= 20  # 合計 15 秒ほど待ってからあきらめる


def test_rename_retries_until_free(cfg, monkeypatch):
    calls = _flaky(monkeypatch, "tgdl.downloader.os.replace", 3, os.replace)
    rep = Notes()
    [r], recs = _run(cfg, FakeClient(), [_msg(1)], rep)
    assert r.status == "done" and r.path.read_bytes() == b"data"
    assert calls["n"] == 4
    assert not list(r.path.parent.glob("*.part"))
    assert recs[1].status == "done"
    assert not rep.notes  # 少し待てば空くときは知らせない


def test_rename_still_locked_keeps_the_data(cfg, monkeypatch):
    _flaky(monkeypatch, "tgdl.downloader.os.replace", 999, os.replace)
    rep = Notes()
    [r], recs = _run(cfg, FakeClient(), [_msg(1)], rep)
    assert r.status == "failed"
    assert "使用中" in r.reason and ".part" in r.reason
    parts = list((cfg.root).rglob("*.part"))
    assert len(parts) == 1 and parts[0].read_bytes() == b"data"  # 受け取ったデータは捨てない
    assert recs[1].status == "failed"
    assert any("使用中" in n for n in rep.notes)  # 長く待つときは知らせる


def test_retry_after_kept_part_uses_new_name(cfg, monkeypatch):
    real = os.replace  # os.replace そのものを差し替えるので、先に取っておく
    fn = _flaky(monkeypatch, "tgdl.downloader.os.replace", 999, real)
    _run(cfg, FakeClient(), [_msg(1)])
    monkeypatch.setattr("tgdl.downloader.os.replace", real)
    [r], _ = _run(cfg, FakeClient(), [_msg(1)])
    assert r.status == "done" and r.path.name.endswith(" (2).mp4")
    assert fn["n"] > 1


def test_reopen_locked_part_on_retry(cfg, monkeypatch):
    real_open = open
    calls = _flaky(monkeypatch, "builtins.open", 2, real_open)
    [r], _ = _run(cfg, FakeClient(), [_msg(1)])
    assert r.status == "done" and calls["n"] >= 3


def test_other_rename_error_removes_part(cfg, monkeypatch):
    def broken(*a):
        raise OSError(2, "見つかりません")

    monkeypatch.setattr("tgdl.downloader.os.replace", broken)
    [r], _ = _run(cfg, FakeClient(), [_msg(1)])
    assert r.status == "failed"
    assert not list(cfg.root.rglob("*.part"))


def test_locked_part_is_deleted_later_after_failure(cfg, monkeypatch):
    """通信エラーで失敗したとき、途中のファイルが使用中でも、空いたら消す。"""
    from telethon import errors

    real_unlink = pathlib.Path.unlink
    calls = {"n": 0}

    def unlink(self, missing_ok=False):
        if self.suffix == ".part":
            calls["n"] += 1
            if calls["n"] <= 2:
                raise locked(self)
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(pathlib.Path, "unlink", unlink)
    client = FakeClient(fail=[errors.ServerError(None, "x")] * 10)

    async def run():
        with Store(cfg.db_path) as store:
            dl = Downloader(client, store, cfg)
            [r] = await dl.download(CHAT, [_msg(1)])
            await asyncio.sleep(0)
            await asyncio.gather(*list(dl._cleanup))
            return r

    r = asyncio.run(run())
    assert r.status == "failed"
    assert calls["n"] == 3
    assert not list(cfg.root.rglob("*.part"))

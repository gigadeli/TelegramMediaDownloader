"""ほかのソフト（ウイルス対策ソフトなど）がファイルを使用中のとき。

作り物のエラーではなく、本物の Windows のファイルロック（CreateFileW で共有を限って開いたまま）を使い、
Windows が実際に返すエラーで、待ってやり直すこと・受け取ったデータを捨てないことを確かめる。
ロックは「待つ」（asyncio.sleep）の中で外すので、テストは待ち時間なしで進む。Telegram には接続しない。
"""

import asyncio
import ctypes
import os
import pathlib
from ctypes import wintypes

import pytest

from tgdl.config import Config
from tgdl.downloader import Downloader, is_locked, when_unlocked
from tgdl.store import Store

from test_downloader import CHAT, FakeClient, _msg

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows のファイルロックを使う")

GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x1  # 読み取りだけ共有（ウイルス対策ソフトに多い開き方）
OPEN_EXISTING = 3
INVALID = wintypes.HANDLE(-1).value


class RealLock:
    """ほかのソフトがファイルを開いている状態を、本物の Windows のハンドルで作る。"""

    def __init__(self):
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32.CreateFileW.restype = wintypes.HANDLE
        self.k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                         wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        self.k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = None

    def lock(self, path) -> None:
        h = self.k32.CreateFileW(str(path), GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, 0x80, None)
        assert h != INVALID, f"ロックできない: {ctypes.get_last_error()}"
        self.handle = h

    def release(self) -> None:
        if self.handle is not None:
            self.k32.CloseHandle(self.handle)
            self.handle = None


@pytest.fixture
def real_lock():
    lk = RealLock()
    yield lk
    lk.release()


@pytest.fixture
def cfg(tmp_path):
    return Config(api_id=1, api_hash="x", root=tmp_path / "dl", concurrency=2, home=tmp_path)


@pytest.fixture
def sleeps(monkeypatch):
    """asyncio.sleep の代わり。待った秒数を記録し、hooks があれば呼ぶ（ロックを外すなど）。"""

    class S:
        waited: list = []
        hooks: list = []

    S.waited, S.hooks = [], []

    async def fake(d):
        S.waited.append(d)
        for h in list(S.hooks):
            h(len(S.waited), d)

    monkeypatch.setattr("tgdl.downloader.asyncio.sleep", fake)
    return S


class Notes:
    def __init__(self):
        self.notes = []

    def start(self, *a): pass
    def progress(self, *a): pass
    def finish(self, *a): pass
    def note(self, text): self.notes.append(text)


def _run(cfg, client, messages, reporter=None):
    with Store(cfg.db_path) as store:
        res = asyncio.run(Downloader(client, store, cfg, reporter=reporter).download(CHAT, messages))
        recs = {m.id: store.get(CHAT.id, m.id) for m in messages}
    return res, recs


def _lock_on_first_replace(monkeypatch, lk):
    """1 回目の名前の変更の直前に、.part を本物のロックで押さえる。"""
    real = os.replace
    calls = {"n": 0}

    def replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            lk.lock(src)
        return real(src, dst)

    monkeypatch.setattr("tgdl.downloader.os.replace", replace)
    return calls


# ---------------------------------------------------------------- 判定


def test_real_lock_errors_are_detected(tmp_path, real_lock):
    """本物のロックで、open / os.replace / unlink のどれのエラーも「使用中」と判断できる。"""
    p = tmp_path / "a.part"
    p.write_bytes(b"x")
    real_lock.lock(p)
    seen = {}
    for name, fn in (("open", lambda: open(p, "wb")), ("replace", lambda: os.replace(p, tmp_path / "b")),
                     ("unlink", lambda: p.unlink())):
        with pytest.raises(OSError) as ei:
            fn()
        seen[name] = is_locked(ei.value)
    assert seen == {"open": True, "replace": True, "unlink": True}


def test_other_errors_are_not_locked():
    assert not is_locked(FileNotFoundError(2, "なし"))
    assert not is_locked(ValueError())
    assert not is_locked(OSError(None, "x", "f", 2))  # winerror 2（見つからない）


def test_when_unlocked_gives_up_and_raises(tmp_path, real_lock, sleeps):
    p = tmp_path / "a.part"
    p.write_bytes(b"x")
    real_lock.lock(p)
    with pytest.raises(PermissionError):
        asyncio.run(when_unlocked(os.replace, p, tmp_path / "b"))
    assert 10 <= sum(sleeps.waited) <= 20  # 合計 15 秒ほど待ってからあきらめる


# ---------------------------------------------------------------- 保存の流れ


def test_rename_waits_until_free(cfg, monkeypatch, real_lock, sleeps):
    calls = _lock_on_first_replace(monkeypatch, real_lock)
    sleeps.hooks.append(lambda n, d: n == 3 and real_lock.release())  # 3 回待ったところで空く
    rep = Notes()
    [r], recs = _run(cfg, FakeClient(), [_msg(1)], rep)
    assert r.status == "done" and r.path.read_bytes() == b"data"
    assert calls["n"] == 4
    assert not list(cfg.root.rglob("*.part"))
    assert recs[1].status == "done"
    assert not rep.notes  # 少し待てば空くときは知らせない


def test_rename_still_locked_keeps_the_data(cfg, monkeypatch, real_lock, sleeps):
    _lock_on_first_replace(monkeypatch, real_lock)  # 最後まで空かない
    rep = Notes()
    [r], recs = _run(cfg, FakeClient(), [_msg(1)], rep)
    real_lock.release()
    assert r.status == "failed"
    assert "使用中" in r.reason and ".part" in r.reason
    parts = list(cfg.root.rglob("*.part"))
    assert len(parts) == 1 and parts[0].read_bytes() == b"data"  # 受け取ったデータは捨てない
    assert recs[1].status == "failed"
    assert any("使用中" in n for n in rep.notes)  # 長く待つときは知らせる

    # もう一度保存すると、残った .part とは別の名前で保存される
    monkeypatch.undo()
    [r2], _ = _run(cfg, FakeClient(), [_msg(1)])
    assert r2.status == "done" and r2.path.name.endswith(" (2).mp4")


def test_reopen_waits_until_free(cfg, real_lock, sleeps):
    """通信エラーのやり直しで .part を開き直すとき、まだ使用中なら待つ（open は winerror が付かない場合）。"""
    from telethon import errors

    part = {}

    class Client(FakeClient):
        async def download_media(self, msg, file, progress_callback=None):
            part["path"] = file.name
            return await super().download_media(msg, file, progress_callback)

    def hook(n, d):
        if n == 1:  # 通信エラーのあとの待ち。ここで前の回の .part を押さえる
            real_lock.lock(part["path"])
        elif n == 3:  # 開き直しを 2 回断られたところで空く
            real_lock.release()

    sleeps.hooks.append(hook)
    [r], _ = _run(cfg, Client(fail=[errors.ServerError(None, "x")]), [_msg(1)])
    assert r.status == "done" and r.path.read_bytes() == b"data"
    assert sleeps.waited[0] == 2 and len(sleeps.waited) >= 3


def test_other_rename_error_removes_part(cfg, monkeypatch, sleeps):
    def broken(*a):
        raise FileNotFoundError(2, "見つかりません")

    monkeypatch.setattr("tgdl.downloader.os.replace", broken)
    [r], _ = _run(cfg, FakeClient(), [_msg(1)])
    assert r.status == "failed"
    assert not list(cfg.root.rglob("*.part"))
    assert not sleeps.waited  # 使用中ではないので待たない


def test_locked_part_is_deleted_later(cfg, monkeypatch, real_lock, sleeps):
    """失敗して途中のファイルを消すとき、使用中でも空いたら消す。"""
    real_unlink = pathlib.Path.unlink
    calls = {"n": 0}

    def unlink(self, missing_ok=False):
        if self.suffix == ".part":
            calls["n"] += 1
            if calls["n"] == 1:
                real_lock.lock(self)
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(pathlib.Path, "unlink", unlink)
    sleeps.hooks.append(lambda n, d: n == 2 and real_lock.release())

    class Broken(FakeClient):
        async def download_media(self, msg, file, progress_callback=None):
            file.write(b"half")
            raise ValueError("こわれた")

    async def run():
        with Store(cfg.db_path) as store:
            dl = Downloader(Broken(), store, cfg)
            [r] = await dl.download(CHAT, [_msg(1)])
            await asyncio.gather(*list(dl._cleanup))
            return r

    r = asyncio.run(run())
    assert r.status == "failed"
    assert calls["n"] >= 2
    assert not list(cfg.root.rglob("*.part"))

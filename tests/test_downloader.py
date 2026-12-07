import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from telethon import errors
from telethon.tl import types as tl

from tgdl.browser import ChatInfo
from tgdl.config import Config
from tgdl.downloader import Downloader
from tgdl.resolver import fetch_messages
from tgdl.store import Store

CHAT = ChatInfo(id=-1001, title="テスト", kind="supergroup", protected=True, username=None, entity=object())


def _msg(mid, *, grouped_id=None, name="a.mp4"):
    doc = tl.Document(
        id=1000 + mid, access_hash=0, file_reference=b"", date=None, mime_type="video/mp4",
        size=4, dc_id=1, attributes=[tl.DocumentAttributeVideo(duration=1, w=1, h=1), tl.DocumentAttributeFilename(name)],
    )
    return SimpleNamespace(
        id=mid, grouped_id=grouped_id, date=datetime(2026, 12, 7, tzinfo=timezone.utc),
        media=tl.MessageMediaDocument(document=doc), message="",
    )


class FakeClient:
    def __init__(self, messages=(), fail=()):
        self.messages = {m.id: m for m in messages}
        self.fail = list(fail)  # download_media で順番に投げる例外
        self.downloads = 0
        self.refetched = 0

    async def download_media(self, msg, file, progress_callback=None):
        if self.fail:
            raise self.fail.pop(0)
        file.write(b"data")
        if progress_callback:
            progress_callback(4, 4)
        self.downloads += 1
        return file

    async def get_messages(self, entity, ids):
        if isinstance(ids, int):
            self.refetched += 1
            return self.messages.get(ids)
        return [self.messages.get(i) for i in ids]


@pytest.fixture
def cfg(tmp_path):
    return Config(api_id=1, api_hash="x", root=tmp_path / "dl", concurrency=2, home=tmp_path)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def fast(_):
        return None

    monkeypatch.setattr("tgdl.downloader.asyncio.sleep", fast)


def _run(cfg, client, messages, **kw):
    with Store(cfg.db_path) as store:
        return asyncio.run(Downloader(client, store, cfg, **kw).download(CHAT, messages))


def test_download_and_skip_second_time(cfg):
    m = _msg(5)
    client = FakeClient([m])
    [r] = _run(cfg, client, [m])
    assert r.status == "done"
    assert r.path.read_bytes() == b"data"
    assert r.path.name.endswith("_5_a.mp4")
    assert not list(r.path.parent.glob("*.part"))

    [r2] = _run(cfg, client, [m])
    assert r2.status == "skipped" and r2.reason == "保存済み"
    assert client.downloads == 1

    [r3] = _run(cfg, client, [m], force=True)
    assert r3.status == "done" and r3.path.name.endswith("_5_a (2).mp4")


def test_same_name_in_parallel_gets_unique_paths(cfg):
    cfg.template = "{filename}"
    msgs = [_msg(1), _msg(2), _msg(3)]
    results = _run(cfg, FakeClient(msgs), msgs)
    names = sorted(r.path.name for r in results)
    assert names == ["a (2).mp4", "a (3).mp4", "a.mp4"]


def test_flood_wait_then_success(cfg):
    m = _msg(5)
    client = FakeClient([m], fail=[errors.FloodWaitError(None, capture=10)])
    [r] = _run(cfg, client, [m])
    assert r.status == "done"


def test_flood_wait_too_long_fails(cfg):
    m = _msg(5)
    client = FakeClient([m], fail=[errors.FloodWaitError(None, capture=9999)])
    [r] = _run(cfg, client, [m])
    assert r.status == "failed"
    assert not list((cfg.root).rglob("*.part"))
    with Store(cfg.db_path) as s:
        assert s.get(-1001, 5).status == "failed"


def test_file_reference_expired_refetches(cfg):
    m = _msg(5)
    client = FakeClient([m], fail=[errors.FileReferenceExpiredError(None)])
    [r] = _run(cfg, client, [m])
    assert r.status == "done"
    assert client.refetched == 1


def test_no_media_and_kind_filter(cfg):
    plain = SimpleNamespace(id=9, grouped_id=None, date=datetime.now(timezone.utc), media=None, message="hi")
    m = _msg(5)
    with Store(cfg.db_path) as store:
        dl = Downloader(FakeClient([m]), store, cfg)
        r1, r2 = asyncio.run(dl.download(CHAT, [plain, m], kinds=("photo",)))
    assert (r1.status, r1.reason) == ("skipped", "メディアなし")
    assert r2.status == "skipped" and "対象外" in r2.reason


def test_fetch_messages_expands_album():
    msgs = [_msg(9), _msg(10, grouped_id=77), _msg(11, grouped_id=77), _msg(12, grouped_id=77), _msg(13, grouped_id=88)]
    client = FakeClient(msgs)
    found, missing = asyncio.run(fetch_messages(client, None, [11, 500]))
    assert [m.id for m in found] == [10, 11, 12]
    assert missing == [500]

    found, _ = asyncio.run(fetch_messages(client, None, [11], single=True))
    assert [m.id for m in found] == [11]

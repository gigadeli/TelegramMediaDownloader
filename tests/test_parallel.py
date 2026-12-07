"""大きなファイルの分割ダウンロード。Telegram には接続せず、偽のクライアントで確かめる。"""

import asyncio
import random
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from telethon import errors
from telethon.tl import types as tl

import tgdl.downloader as dlmod
from tgdl.browser import ChatInfo
from tgdl.config import Config
from tgdl.downloader import CHUNK, Downloader, split_ranges
from tgdl.store import Store

_real_sleep = asyncio.sleep  # 下のフィクスチャで asyncio.sleep を差し替える前のもの

CHAT = ChatInfo(id=-1001, title="テスト", kind="supergroup", protected=True, username=None, entity=object())


class _CdnRedirect(Exception):
    """Telethon 内部の例外と同じ名前（名前で判定しているため）。"""


def _msg(mid: int, size: int):
    doc = tl.Document(
        id=5000 + mid, access_hash=0, file_reference=b"", date=None, mime_type="video/mp4",
        size=size, dc_id=1, attributes=[tl.DocumentAttributeVideo(duration=1, w=1, h=1)],
    )
    return SimpleNamespace(id=mid, grouped_id=None, date=datetime(2026, 12, 7, tzinfo=timezone.utc),
                           media=tl.MessageMediaDocument(document=doc), message="")


class FakeClient:
    """iter_download / download_media の動きをまねる。"""

    def __init__(self, messages, contents, *, fail_ranges=(), truncate_once=False, cdn=False):
        self.messages = {m.id: m for m in messages}
        self.contents = contents  # document.id -> bytes
        self.fail_ranges = list(fail_ranges)  # iter_download で 1 回ずつ投げる例外
        self.truncate_once = truncate_once
        self.cdn = cdn
        self.active = 0
        self.max_active = 0
        self.iter_calls = 0
        self.plain_downloads = 0

    async def iter_download(self, doc, *, offset, limit, request_size, file_size):
        self.iter_calls += 1
        if self.cdn:
            raise _CdnRedirect()
        if self.fail_ranges:
            raise self.fail_ranges.pop(0)
        data = self.contents[doc.id]
        assert offset % request_size == 0, "範囲の先頭が chunk 単位でない"
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            for i in range(limit):
                start = offset + i * request_size
                chunk = data[start:start + request_size]
                if self.truncate_once and i == 1:
                    self.truncate_once = False
                    return  # 途中で途切れる
                await _real_sleep(0)  # 他の範囲と交互に進むように
                yield chunk
                if len(chunk) < request_size:
                    return
        finally:
            self.active -= 1

    async def download_media(self, msg, file, progress_callback=None):
        self.plain_downloads += 1
        data = self.contents[msg.media.document.id]
        file.write(data)
        if progress_callback:
            progress_callback(len(data), len(data))
        return file

    async def get_messages(self, entity, ids):
        return self.messages.get(ids)


@pytest.fixture(autouse=True)
def small_threshold(monkeypatch):
    monkeypatch.setattr(dlmod, "PARALLEL_MIN_SIZE", 1 * 1024 * 1024)

    async def fast(_):
        return None

    monkeypatch.setattr("tgdl.downloader.asyncio.sleep", fast)


def _content(size: int, seed: int = 1) -> bytes:
    return random.Random(seed).randbytes(size)


def _run(tmp_path, client, messages, parallel=4):
    cfg = Config(api_id=1, api_hash="x", root=tmp_path / "dl", parallel=parallel, home=tmp_path)
    progress = []

    class Rep:
        def start(self, *a): pass
        def progress(self, key, cur, total): progress.append((cur, total))
        def finish(self, *a): pass
        def note(self, *a): pass

    with Store(tmp_path / "h.sqlite3") as store:
        results = asyncio.run(Downloader(client, store, cfg, reporter=Rep()).download(CHAT, messages))
    return results, progress


@pytest.mark.parametrize(
    "size, parts, expected",
    [
        (CHUNK * 8, 4, [(0, 2), (2, 2), (4, 2), (6, 2)]),
        (CHUNK * 10 + 1, 4, [(0, 3), (3, 3), (6, 3), (9, 2)]),
        (CHUNK * 2, 4, [(0, 1), (1, 1)]),
        (100, 4, [(0, 1)]),
        (CHUNK * 5, 1, [(0, 5)]),
    ],
)
def test_split_ranges(size, parts, expected):
    ranges = split_ranges(size, parts)
    assert ranges == expected
    assert sum(c for _, c in ranges) == -(-size // CHUNK)


@pytest.mark.parametrize("size", [CHUNK * 10 + 123, CHUNK * 8, 1 * 1024 * 1024 + 1])
def test_parallel_download_is_byte_identical(tmp_path, size):
    m = _msg(1, size)
    data = _content(size)
    client = FakeClient([m], {m.media.document.id: data})
    [r], progress = _run(tmp_path, client, [m])
    assert r.status == "done", r.reason
    assert r.path.read_bytes() == data
    assert client.plain_downloads == 0
    assert client.max_active > 1, "範囲が同時に進んでいない"
    assert progress[-1] == (size, size)
    assert all(a <= b for (a, _), (b, _) in zip(progress, progress[1:])), "進み具合が戻った"


def test_small_file_uses_normal_download(tmp_path):
    m = _msg(1, 500_000)
    client = FakeClient([m], {m.media.document.id: _content(500_000)})
    [r], _ = _run(tmp_path, client, [m])
    assert r.status == "done"
    assert client.iter_calls == 0 and client.plain_downloads == 1


def test_parallel_disabled_with_1(tmp_path):
    size = CHUNK * 6
    m = _msg(1, size)
    client = FakeClient([m], {m.media.document.id: _content(size)})
    [r], _ = _run(tmp_path, client, [m], parallel=1)
    assert r.status == "done"
    assert client.iter_calls == 0 and client.plain_downloads == 1


def test_file_reference_expired_in_one_range_retries(tmp_path):
    size = CHUNK * 9
    m = _msg(1, size)
    data = _content(size)
    client = FakeClient([m], {m.media.document.id: data}, fail_ranges=[errors.FileReferenceExpiredError(None)])
    [r], _ = _run(tmp_path, client, [m])
    assert r.status == "done", r.reason
    assert r.path.read_bytes() == data


def test_flood_wait_in_one_range_waits_and_retries(tmp_path):
    size = CHUNK * 9
    m = _msg(1, size)
    data = _content(size)
    client = FakeClient([m], {m.media.document.id: data}, fail_ranges=[errors.FloodWaitError(None, capture=5)])
    [r], _ = _run(tmp_path, client, [m])
    assert r.status == "done", r.reason
    assert r.path.read_bytes() == data


def test_truncated_range_is_detected_and_retried(tmp_path):
    size = CHUNK * 9
    m = _msg(1, size)
    data = _content(size)
    client = FakeClient([m], {m.media.document.id: data}, truncate_once=True)
    [r], _ = _run(tmp_path, client, [m])
    assert r.status == "done", r.reason
    assert r.path.read_bytes() == data


def test_cdn_redirect_falls_back_to_normal_download(tmp_path):
    size = CHUNK * 9
    m = _msg(1, size)
    data = _content(size)
    client = FakeClient([m], {m.media.document.id: data}, cdn=True)
    [r], _ = _run(tmp_path, client, [m])
    assert r.status == "done", r.reason
    assert r.path.read_bytes() == data
    assert client.plain_downloads == 1


def test_persistent_failure_leaves_no_partial_file(tmp_path):
    size = CHUNK * 9
    m = _msg(1, size)
    client = FakeClient([m], {m.media.document.id: _content(size)},
                        fail_ranges=[ConnectionError("x")] * 10)
    [r], _ = _run(tmp_path, client, [m])
    assert r.status == "failed"
    assert not list((tmp_path / "dl").rglob("*.part"))
    assert not [p for p in (tmp_path / "dl").rglob("*") if p.is_file()]

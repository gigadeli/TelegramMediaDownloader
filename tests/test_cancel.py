"""保存の中止。偽のクライアントで、途中のファイルが残らないこと・「中止」が知らされることを確かめる。"""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from telethon.tl import types as tl

from tgdl.browser import ChatInfo
from tgdl.config import Config
from tgdl.downloader import Downloader
from tgdl.store import Store

CHAT = ChatInfo(id=-1001, title="テスト", kind="supergroup", protected=True, username=None, entity=object())


def _msg(mid):
    doc = tl.Document(
        id=1000 + mid, access_hash=0, file_reference=b"", date=None, mime_type="video/mp4",
        size=8, dc_id=1, attributes=[tl.DocumentAttributeVideo(duration=1, w=1, h=1), tl.DocumentAttributeFilename("a.mp4")],
    )
    return SimpleNamespace(id=mid, grouped_id=None, date=datetime(2026, 12, 7, tzinfo=timezone.utc),
                           media=tl.MessageMediaDocument(document=doc), message="")


class HangingClient:
    """少し書いたところで止まり続ける（中止されるまで終わらない）。"""

    def __init__(self):
        self.started = asyncio.Event()

    async def download_media(self, msg, file, progress_callback=None):
        file.write(b"half")
        file.flush()
        if progress_callback:
            progress_callback(4, 8)
        self.started.set()
        await asyncio.Event().wait()


class Rec:
    def __init__(self):
        self.finished = {}

    def start(self, key, label, total): pass
    def progress(self, key, current, total): pass
    def note(self, text): pass

    def finish(self, key, result):
        self.finished[key] = result


def test_cancel_running_and_waiting(tmp_path):
    cfg = Config(api_id=1, api_hash="x", root=tmp_path / "dl", concurrency=1, home=tmp_path)
    rec = Rec()

    async def run():
        client = HangingClient()
        with Store(cfg.db_path) as store:
            dl = Downloader(client, store, cfg, reporter=rec)
            running = asyncio.ensure_future(dl.download_message(CHAT, _msg(1)))
            waiting = asyncio.ensure_future(dl.download_message(CHAT, _msg(2)))  # 並列数 1 なので待っている
            await asyncio.wait_for(client.started.wait(), 5)
            assert list((tmp_path / "dl").rglob("*.part")), "途中のファイルができていない"
            waiting.cancel()
            running.cancel()
            outcomes = await asyncio.gather(running, waiting, return_exceptions=True)
            assert all(isinstance(o, asyncio.CancelledError) for o in outcomes)
            assert store.get(CHAT.id, 1) is None  # 失敗として記録しない
        return

    asyncio.run(run())
    assert {k: r.status for k, r in rec.finished.items()} == {1: "cancelled", 2: "cancelled"}
    assert not [p for p in (tmp_path / "dl").rglob("*") if p.is_file()], "途中のファイルが残っている"

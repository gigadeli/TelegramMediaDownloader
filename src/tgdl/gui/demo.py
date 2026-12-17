"""見た目の確認用のデモ（`tgdl-gui --demo`）。Telegram には接続しない。

チャットやメディアは作り物で、サムネイルは図形を描いて作る。
"""

from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap

from ..config import Config
from ..downloader import Result
from .core import Core
from .models import ChatItem, MediaItem

_CHATS = [
    ("写真部 2026", "supergroup", True, None),
    ("旅の記録", "channel", True, "tabi_kiroku"),
    ("デザイン資料室", "supergroup", True, None),
    ("家族", "group", False, None),
    ("猫の写真を貼るだけのチャンネル", "channel", False, "neko_only"),
    ("佐藤 美咲", "user", None, None),
    ("週末の山歩き", "supergroup", True, None),
    ("レシピ帳", "channel", False, "recipe_book"),
    ("ゼミ 2026 後期", "group", False, None),
    ("映像制作メモ", "forum", True, None),
]

_PALETTES = [
    ["#2E4A62", "#5B8DB8", "#E8D7A9", "#C4703B"],
    ["#1F3B2D", "#4F7A5A", "#A7C59B", "#E5E0C8"],
    ["#3D2B3D", "#8E5572", "#E3B5A4", "#F4E4D4"],
    ["#22313F", "#3E5C76", "#748CAB", "#F0EBD8"],
    ["#4A3222", "#9C6644", "#DDB892", "#EDE0D4"],
    ["#1B2A41", "#324A5F", "#CCC9DC", "#F2A541"],
]


def _image(seed: int, w: int, h: int) -> QPixmap:
    rnd = random.Random(seed)
    pal = [QColor(c) for c in rnd.choice(_PALETTES)]
    pm = QPixmap(w, h)
    pm.fill(pal[0])
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    # 地平線と丸と山で「風景写真っぽい」絵にする
    horizon = h * rnd.uniform(0.45, 0.7)
    p.setBrush(pal[1])
    p.drawRect(QRectF(0, horizon, w, h - horizon))
    p.setBrush(pal[3])
    r = min(w, h) * rnd.uniform(0.08, 0.16)
    p.drawEllipse(QPointF(w * rnd.uniform(0.2, 0.8), horizon - h * rnd.uniform(0.12, 0.3)), r, r)
    p.setBrush(pal[2])
    for _ in range(rnd.randint(2, 4)):
        x = w * rnd.uniform(-0.2, 1.0)
        bw = w * rnd.uniform(0.3, 0.6)
        top = horizon - h * rnd.uniform(0.08, 0.25)
        from PySide6.QtGui import QPolygonF
        p.drawPolygon(QPolygonF([QPointF(x, horizon), QPointF(x + bw / 2, top), QPointF(x + bw, horizon)]))
    p.end()
    return pm


class DemoCore(QObject):
    toast = Signal(str)
    account_key = ""

    def __init__(self):
        super().__init__()
        self.home = Path.home() / ".tgdl-demo"
        self.config_path = self.home / "config.toml"
        self.cfg = Config(api_id=1, api_hash="demo", root=self.home / "downloads", home=self.home)
        self.download_sem = asyncio.Semaphore(3)
        self.logged_in = True
        self.attempts: dict[int, int] = {}  # 投稿番号 → 保存を試した回数（再取得の見本用）

    def has_api(self):
        return True

    def reload_config(self):
        return self.cfg

    async def connect(self):
        await asyncio.sleep(0.2)
        return self.logged_in

    def api_values(self):
        return "1", "demo"

    def save_api(self, api_id, api_hash):
        pass

    async def send_code(self, phone):
        pass

    async def sign_in_code(self, code):
        self.logged_in = True

    async def close(self):
        pass

    async def me(self):
        return ChatItem(id=7, title="あなた", kind="user", protected=None)

    async def chats(self):
        return [ChatItem(id=-1000 - i, title=t, kind=k, protected=p, username=u)
                for i, (t, k, p, u) in enumerate(_CHATS)]

    async def avatar(self, chat):
        if abs(chat.id) % 3 == 0:
            return _image(abs(chat.id), 96, 96)
        return None

    async def media_page(self, chat, *, kinds, until, search, offset_id, limit=60):
        await asyncio.sleep(0.15)
        rnd = random.Random(chat.id * 1000 + offset_id)
        start = offset_id or 4800
        now = datetime.now().astimezone()
        items = []
        mid = start
        gid = None
        album_left = 0
        while len(items) < limit and mid > 4000:
            mid -= 1
            if album_left == 0 and rnd.random() < 0.12:
                gid, album_left = rnd.randint(1, 10**9), rnd.randint(2, 4)
            kind = rnd.choices(["photo", "video", "document", "animation", "audio", "voice"], [10, 4, 2, 1, 1, 1])[0]
            if album_left:
                kind = rnd.choice(["photo", "photo", "video"])
            if kinds and kind not in kinds:
                album_left = max(0, album_left - 1)
                continue
            date = now - timedelta(hours=(4800 - mid) * 2.3)
            name = None
            ext = {"photo": ".jpg", "video": ".mp4", "document": ".pdf", "animation": ".mp4", "audio": ".mp3", "voice": ".ogg"}[kind]
            if kind == "document":
                name, ext = rnd.choice([("撮影スケジュール.pdf", ".pdf"), ("raw_0412.zip", ".zip"), ("LUT_film.cube", ".cube")])
            if kind == "audio":
                name = "field_recording_03.mp3"
            it = MediaItem(
                chat_id=chat.id, msg_id=mid, date=date, kind=kind,
                size=rnd.randint(200_000, 90_000_000) if kind != "photo" else rnd.randint(150_000, 4_000_000),
                name=name, text=rnd.choice(["", "", "今日の一枚", "現像してみました。感想ください", "朝焼けがきれいだった"]),
                grouped_id=gid if album_left else None,
                duration=rnd.randint(4, 600) if kind in ("video", "audio", "voice", "animation") else None,
                width=1920, height=1280, ext=ext,
                message=SimpleNamespace(id=mid),
            )
            if album_left:
                album_left -= 1
            if kind in ("photo", "video", "animation"):
                it.extra["blur"] = _image(mid, 12, 12)
                it.extra["seed"] = mid
            if rnd.random() < 0.08:
                it.saved_path = str(self.cfg.root / f"{mid}{ext}")
            items.append(it)
        return items

    async def thumbnail(self, item):
        if "seed" not in item.extra:
            return None
        await asyncio.sleep(random.uniform(0.05, 0.6))
        return _image(item.extra["seed"], 320, 320)

    async def full_image(self, item):
        await asyncio.sleep(0.4)
        return _image(item.extra.get("seed", 1), 1600, 1066)

    def downloader(self, reporter):
        return _DemoDownloader(reporter, self.download_sem, self.attempts)

    @staticmethod
    def chat_info(chat):
        return chat

    async def log_out(self):
        self.logged_in = False


class _DemoDownloader:
    def __init__(self, reporter, sem, attempts):
        self.reporter, self.sem, self.force = reporter, sem, False
        self.attempts = attempts

    @staticmethod
    def fails_first(msg_id: int) -> bool:
        """見本として、一部の投稿は 1 回目だけ途中で失敗させる。"""
        return msg_id % 5 == 0

    async def download(self, chat, messages, kinds=None):
        return list(await asyncio.gather(*(self.download_message(chat, m) for m in messages)))

    async def download_message(self, chat, msg, kinds=None):
        try:
            return await self._one(msg)
        except asyncio.CancelledError:
            self.reporter.finish(msg.id, Result(msg.id, "cancelled", reason="中止しました"))
            raise

    async def _one(self, msg):
        async with self.sem:
            total = random.randint(2, 40) * 1_000_000
            self.reporter.start(msg.id, str(msg.id), total)
            self.attempts[msg.id] = tries = self.attempts.get(msg.id, 0) + 1
            for i in range(1, 21):
                await asyncio.sleep(0.08)
                self.reporter.progress(msg.id, total * i // 20, total)
                if i == 9 and tries == 1 and self.fails_first(msg.id):
                    r = Result(msg.id, "failed", reason="接続が切れました（見本）")
                    self.reporter.finish(msg.id, r)
                    return r
            r = Result(msg.id, "done", Path.home() / ".tgdl-demo" / f"{msg.id}.jpg", size=total)
            self.reporter.finish(msg.id, r)
            return r

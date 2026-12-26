"""画面と Telegram（Telethon）の間をつなぐ。すべて qasync の同じイベントループで動く。"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QPixmap
from telethon import errors, utils
from telethon.tl import types as tl

from .. import config as config_mod
from ..browser import ChatInfo, iter_media, list_chats
from ..config import Config, ConfigError
from ..downloader import Downloader, Result
from ..media import media_info
from ..store import Store
from ..tg_client import make_client
from .models import ChatItem, MediaItem

THUMB_TARGET = 320  # この幅に近いサムネイルを選ぶ
FULL_PREVIEW_MAX = 40 * 1024 * 1024


class LoginError(Exception):
    pass


API_INVALID = "api_id か api_hash が正しくありません。my.telegram.org の値と同じか確かめてください。"


class PasswordNeeded(Exception):
    pass


def _pixmap(data: bytes | None) -> QPixmap | None:
    if not data:
        return None
    pm = QPixmap()
    return pm if pm.loadFromData(data) else None


def _sizes_of(msg) -> list:
    media = msg.media
    if isinstance(media, tl.MessageMediaPhoto) and isinstance(media.photo, tl.Photo):
        return list(media.photo.sizes)
    if isinstance(media, tl.MessageMediaDocument) and isinstance(media.document, tl.Document):
        return list(media.document.thumbs or [])
    return []


def pick_thumb(msg):
    """一覧用のサムネイル（幅 320 前後）を選ぶ。"""
    cands = []
    for s in _sizes_of(msg):
        if isinstance(s, (tl.PhotoSize, tl.PhotoCachedSize, tl.PhotoSizeProgressive)):
            cands.append((s.w, s))
    if not cands:
        return None
    bigger = [c for c in cands if c[0] >= THUMB_TARGET]
    return min(bigger, key=lambda c: c[0])[1] if bigger else max(cands, key=lambda c: c[0])[1]


def stripped_thumb(msg) -> QPixmap | None:
    """メッセージに埋め込まれた小さなぼかし画像。通信なしですぐ出せる。"""
    for s in _sizes_of(msg):
        if isinstance(s, tl.PhotoStrippedSize):
            return _pixmap(utils.stripped_photo_to_jpg(s.bytes))
    return None


def _dims(msg) -> tuple[int | None, int | None, int | None]:
    media = msg.media
    if isinstance(media, tl.MessageMediaDocument) and isinstance(media.document, tl.Document):
        for a in media.document.attributes:
            if isinstance(a, tl.DocumentAttributeVideo):
                return int(a.duration), a.w, a.h
            if isinstance(a, tl.DocumentAttributeAudio):
                return a.duration, None, None
    if isinstance(media, tl.MessageMediaPhoto) and isinstance(media.photo, tl.Photo):
        ws = [(getattr(s, "w", 0), getattr(s, "h", 0)) for s in media.photo.sizes]
        if ws:
            w, h = max(ws)
            return None, w, h
    return None, None, None


class Core(QObject):
    toast = Signal(str)

    def __init__(self, config_path: Path | None = None):
        super().__init__()
        self.config_path = config_path or config_mod.default_config_path()
        self.cfg: Config | None = None
        self.client = None
        self.store: Store | None = None
        self._client_api: tuple[int, str] | None = None  # 今の client を作ったときの API 情報
        self._account_home: Path | None = None           # 履歴とサムネイルの置き場所（アカウントごと）
        self._phone: str | None = None
        self._thumb_sem = asyncio.Semaphore(4)
        self._avatar_sem = asyncio.Semaphore(3)
        self.download_sem: asyncio.Semaphore | None = None

    # ---------------------------------------------------------- 設定・接続

    @property
    def home(self) -> Path:
        return self.config_path.parent

    @property
    def cache_dir(self) -> Path:
        d = (self._account_home or self.home) / "cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def has_api(self) -> bool:
        tg = config_mod.read_raw(self.config_path).get("telegram", {})
        return isinstance(tg.get("api_id"), int) and tg.get("api_id", 0) > 0 and bool(tg.get("api_hash"))

    def api_values(self) -> tuple[str, str]:
        """設定済みの api_id と api_hash（入力し直すときの初期値）。"""
        tg = config_mod.read_raw(self.config_path).get("telegram", {})
        return str(tg.get("api_id") or ""), str(tg.get("api_hash") or "")

    def save_api(self, api_id: int, api_hash: str) -> None:
        if not self.config_path.exists():
            config_mod.write_example(self.config_path)
        config_mod.update(self.config_path, telegram={"api_id": api_id, "api_hash": api_hash})

    def reload_config(self) -> Config:
        self.cfg = config_mod.load(self.config_path)
        self.download_sem = asyncio.Semaphore(self.cfg.concurrency)
        return self.cfg

    async def connect(self) -> bool:
        """接続してログイン済みかを返す。"""
        cfg = self.reload_config()
        api = (cfg.api_id, cfg.api_hash)
        if self.client is not None and self._client_api != api:  # API 情報が変わったら作り直す
            old, self.client = self.client, None
            await old.disconnect()
        if self.client is None:
            self.client = make_client(cfg)
            self._client_api = api
        try:
            if not self.client.is_connected():
                await self.client.connect()
            return await self.client.is_user_authorized()
        except errors.ApiIdInvalidError:
            raise ConfigError(API_INVALID)

    def open_account(self, account_id: int) -> None:
        """履歴とサムネイルの置き場所を、ログイン中のアカウントのものにする。"""
        home = config_mod.account_home(self.home, account_id)
        if self.store is not None and home == self._account_home:
            return
        if self.store is not None:
            self.store.close()
        self._account_home = home
        self.store = Store(home / self.cfg.db_path.name)

    @property
    def account_key(self) -> str:
        """画面の設定をアカウントごとに分けるための印。最初に使ったアカウントは空。"""
        return "" if self._account_home in (None, self.home) else f":{self._account_home.name}"

    async def close(self) -> None:
        if self.client is not None:
            await self.client.disconnect()
        if self.store is not None:
            self.store.close()

    # ---------------------------------------------------------- ログイン

    async def send_code(self, phone: str) -> None:
        phone = phone.replace(" ", "").replace("-", "")
        try:
            await self.client.send_code_request(phone)
        except errors.PhoneNumberInvalidError:
            raise LoginError("電話番号が正しくありません。国番号から入力してください（例: +819012345678）。")
        except errors.ApiIdInvalidError:
            raise LoginError(API_INVALID)
        except errors.FloodWaitError as e:
            raise LoginError(f"試行回数が多すぎます。{e.seconds} 秒後にもう一度試してください。")
        self._phone = phone

    async def _ensure_connected(self) -> None:
        """入力している間に通信が切れていたら、つなぎ直す。"""
        if not self.client.is_connected():
            await self.client.connect()

    async def sign_in_code(self, code: str) -> None:
        await self._ensure_connected()
        try:
            await self.client.sign_in(phone=self._phone, code=code.strip())
        except errors.SessionPasswordNeededError:
            raise PasswordNeeded()
        except errors.PhoneCodeInvalidError:
            raise LoginError("コードが違います。Telegram に届いた数字を確認してください。")
        except errors.PhoneCodeExpiredError:
            raise LoginError("コードの期限が切れました。電話番号からやり直してください。")

    async def sign_in_password(self, password: str) -> None:
        await self._ensure_connected()
        try:
            await self.client.sign_in(password=password)
        except errors.PasswordHashInvalidError:
            raise LoginError("パスワードが違います。")

    async def log_out(self) -> None:
        if not await self.client.log_out():  # 断られると Telethon は接続を閉じない
            await self.client.disconnect()
        self.client = None
        self._phone = None
        if self.store is not None:
            self.store.close()
        self.store = self._account_home = None

    # ---------------------------------------------------------- アカウント・チャット

    async def me(self) -> ChatItem:
        me = await self.client.get_me()
        self.open_account(me.id)
        item = ChatItem(id=me.id, title=utils.get_display_name(me) or "自分", kind="user", protected=None,
                        username=me.username, entity=me)
        item.avatar = await self.avatar(item)
        return item

    async def chats(self) -> list[ChatItem]:
        out = []
        for c in await list_chats(self.client):
            out.append(ChatItem(c.id, c.title, c.kind, c.protected, c.username, c.entity))
        return out

    async def avatar(self, chat: ChatItem) -> QPixmap | None:
        photo = getattr(chat.entity, "photo", None)
        photo_id = getattr(photo, "photo_id", None)
        if not photo_id:
            return None
        path = self.cache_dir / "avatars" / f"{chat.id}_{photo_id}.jpg"
        if path.exists():
            return _pixmap(path.read_bytes())
        async with self._avatar_sem:
            try:
                data = await self.client.download_profile_photo(chat.entity, file=bytes)
            except Exception:
                return None
        if data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return _pixmap(data)

    # ---------------------------------------------------------- メディア

    async def media_page(
        self,
        chat: ChatItem,
        *,
        kinds: tuple[str, ...] | None,
        until: datetime | None,
        search: str | None,
        offset_id: int,
        limit: int = 60,
    ) -> list[MediaItem]:
        items: list[MediaItem] = []
        async for msg, info in iter_media(
            self.client, chat.entity, kinds=kinds, until=until, search=search, offset_id=offset_id, limit=limit
        ):
            duration, w, h = _dims(msg)
            item = MediaItem(
                chat_id=chat.id, msg_id=msg.id, date=msg.date.astimezone(), kind=info.kind, size=info.size,
                name=info.original_name, text=(msg.message or ""), grouped_id=msg.grouped_id,
                duration=duration, width=w, height=h, ext=info.ext, message=msg,
            )
            item.extra["blur"] = stripped_thumb(msg)
            cached = self._thumb_path(item)
            if cached.exists():
                item.thumb = _pixmap(cached.read_bytes())
                item.thumb_sharp = item.thumb is not None
            done = self.store.done_path(chat.id, msg.id) if self.store else None
            item.saved_path = str(done) if done else None
            if not done and self.store:
                rec = self.store.get(chat.id, msg.id)
                if rec and rec.status == "failed":  # 前回失敗したものは一覧でも目立たせる
                    item.extra["dl"] = {"state": "failed", "reason": rec.error}
            items.append(item)
        return items

    def _thumb_path(self, item: MediaItem) -> Path:
        return self.cache_dir / "thumbs" / f"{item.chat_id}_{item.msg_id}.jpg"

    async def thumbnail(self, item: MediaItem) -> QPixmap | None:
        size = pick_thumb(item.message)
        if size is None:
            return None
        async with self._thumb_sem:
            try:
                data = await self.client.download_media(item.message, file=bytes, thumb=size)
            except Exception:
                return None
        if isinstance(data, bytes) and data:
            path = self._thumb_path(item)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return _pixmap(data)
        return None

    async def full_image(self, item: MediaItem) -> QPixmap | None:
        if item.kind != "photo" or (item.size or 0) > FULL_PREVIEW_MAX:
            return None
        data = await self.client.download_media(item.message, file=bytes)
        return _pixmap(data) if isinstance(data, bytes) else None

    def downloader(self, reporter) -> Downloader:
        return Downloader(self.client, self.store, self.cfg, reporter=reporter, semaphore=self.download_sem)

    @staticmethod
    def chat_info(chat: ChatItem) -> ChatInfo:
        return ChatInfo(chat.id, chat.title, chat.kind, chat.protected, chat.username, chat.entity)


__all__ = ["Core", "LoginError", "PasswordNeeded", "Result"]

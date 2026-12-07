"""Telethon クライアントの作成とログイン。"""

from __future__ import annotations

from getpass import getpass

from telethon import TelegramClient

from . import __version__
from .config import Config


class NotLoggedInError(Exception):
    pass


def make_client(cfg: Config) -> TelegramClient:
    cfg.home.mkdir(parents=True, exist_ok=True)
    return TelegramClient(
        str(cfg.session_path),
        cfg.api_id,
        cfg.api_hash,
        device_model="tgdl",
        system_version="Windows",
        app_version=__version__,
        # 60 秒以下の FloodWait は Telethon が自動で待つ
        flood_sleep_threshold=60,
    )


async def ensure_authorized(client: TelegramClient) -> None:
    await client.connect()
    if not await client.is_user_authorized():
        raise NotLoggedInError("ログインしていません。`tgdl login` を実行してください。")


async def login(client: TelegramClient) -> str:
    """対話形式でログインし、ログインしたアカウント名を返す。"""
    await client.start(
        phone=lambda: input("電話番号（国番号から。例: +819012345678）: "),
        code_callback=lambda: input("Telegram に届いたログインコード: "),
        password=lambda: getpass("2段階認証のパスワード（入力は表示されません）: "),
    )
    me = await client.get_me()
    name = " ".join(p for p in (me.first_name, me.last_name) if p)
    return f"{name} (@{me.username})" if me.username else name

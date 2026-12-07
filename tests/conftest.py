"""すべてのテストに共通の安全策。

テストが本物の設定・ログイン情報（%APPDATA%\\tgdl）に触れたり、
Telegram に接続したりしないようにする。動作確認はモックデータだけで行う。
"""

import pytest
from telethon import TelegramClient


@pytest.fixture(autouse=True)
def _isolate_from_real_account(tmp_path, monkeypatch):
    home = tmp_path / "tgdl-home"
    monkeypatch.setenv("TGDL_HOME", str(home))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))

    async def _refuse(*_a, **_k):
        raise RuntimeError("テストでは Telegram に接続しません。モックを使ってください。")

    monkeypatch.setattr(TelegramClient, "connect", _refuse)
    yield

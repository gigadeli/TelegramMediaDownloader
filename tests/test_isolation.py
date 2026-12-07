"""conftest の安全策が効いていることを確かめる。"""

import asyncio

import pytest

from tgdl.config import Config, app_dir, default_config_path
from tgdl.tg_client import make_client


def test_settings_point_to_temp_folder():
    assert "tgdl-home" in str(app_dir())
    assert "tgdl-home" in str(default_config_path())


def test_connecting_to_telegram_is_refused(tmp_path):
    client = make_client(Config(api_id=1, api_hash="fake", root=tmp_path, home=tmp_path))
    with pytest.raises(RuntimeError, match="接続しません"):
        asyncio.run(client.connect())

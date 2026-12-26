"""設定ファイルの読み込み。

設定・セッション・履歴DBはすべて「アプリフォルダ」に置く。
既定は %APPDATA%\\tgdl。環境変数 TGDL_HOME で変更できる。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .media import ALL_KINDS
from .naming import TemplateError, validate_template

DEFAULT_TEMPLATE = "{chat_title}_{chat_id}/{date:%Y%m%d_%H%M%S}_{msg_id}_{filename}"
DEFAULT_ROOT = "~/Downloads/tgdl"
DEFAULT_TYPES = ("photo", "video", "document", "audio", "voice", "animation")


class ConfigError(Exception):
    pass


def app_dir() -> Path:
    env = os.environ.get("TGDL_HOME")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "tgdl"


def default_config_path() -> Path:
    return app_dir() / "config.toml"


@dataclass
class Config:
    api_id: int
    api_hash: str
    root: Path
    template: str = DEFAULT_TEMPLATE
    concurrency: int = 3
    types: tuple[str, ...] = DEFAULT_TYPES
    max_flood_wait: int = 300
    parallel: int = 4  # 大きなファイルを何本に分けて同時に取るか（1 で分割しない）
    skip_duplicates: bool = True  # 別の投稿から保存した同じファイルを飛ばす
    home: Path = field(default_factory=app_dir)

    @property
    def session_path(self) -> Path:
        # Telethon は拡張子 .session を自動で付ける
        return self.home / "tgdl"

    @property
    def db_path(self) -> Path:
        return self.home / "history.sqlite3"


def account_home(home: Path, account_id: int) -> Path:
    """履歴とサムネイルの置き場所をアカウントごとに分ける。

    個人チャットの投稿番号はアカウントごとに振られるので、共有すると別の投稿を「保存済み」と取り違える。
    最初に使ったアカウントは、これまでどおりアプリフォルダの直下を使う（既存の履歴を引き継ぐ）。
    """
    first = _first_account(home / "account.json", account_id)
    return home if first == account_id else home / "accounts" / str(account_id)


def _first_account(mark: Path, account_id: int) -> int:
    """最初に使ったアカウントの番号。記録がまだ無いときだけ、今のアカウントを書き込む。

    読めないだけのとき（ほかのソフトが使用中など）に書き直すと、別のアカウントが履歴を引き継いでしまう。
    """
    for delay in (0.1, 0.2, 0.4, None):
        try:
            try:
                text = mark.read_text(encoding="utf-8")
            except FileNotFoundError:
                mark.parent.mkdir(parents=True, exist_ok=True)
                tmp = mark.with_name(mark.name + ".tmp")
                tmp.write_text(json.dumps({"first": account_id}), encoding="utf-8")
                os.replace(tmp, mark)  # 書きかけの状態を残さない
                return account_id
            return int(json.loads(text)["first"])
        except OSError as e:
            if delay is None:
                raise ConfigError(f"アカウントの記録を読み書きできません。少し待ってからやり直してください: {mark}\n{e}") from e
            time.sleep(delay)
        except (ValueError, KeyError, TypeError) as e:
            raise ConfigError(
                f"アカウントの記録が壊れています: {mark}\n"
                "このファイルを消してやり直してください（次に使うアカウントが、これまでの保存履歴を引き継ぎます）。"
            ) from e


def check_root(text: str) -> Path:
    """画面で入力された保存先を確かめる。使えなければ ConfigError（無いフォルダは作る）。"""
    text = text.strip()
    if not text:
        raise ConfigError("保存先を入力してください。「選ぶ」からフォルダを選べます。")
    root = Path(os.path.expandvars(text)).expanduser()
    if not root.is_absolute():
        raise ConfigError("保存先はドライブ名から入力してください（例: D:\\Telegram）。")
    if root.exists() and not root.is_dir():
        raise ConfigError("保存先と同じ名前のファイルがあります。別のフォルダを指定してください。")
    try:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=root):
            pass
    except OSError as e:
        raise ConfigError(f"この保存先には書き込めません。別のフォルダを指定してください。（{e.strerror or e}）") from e
    return root


def write_example(path: Path) -> bool:
    """設定ファイルのひな形を書き出す。既にあれば何もしない。"""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    text = resources.files("tgdl").joinpath("config.example.toml").read_text(encoding="utf-8")
    path.write_text(text, encoding="utf-8")
    return True


def read_raw(path: Path | None = None) -> dict:
    """設定ファイルを辞書のまま読む。無ければ空の辞書。"""
    path = path or default_config_path()
    if not path.exists():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"設定ファイルの書式が正しくありません: {path}\n{e}") from e


def update(path: Path | None = None, **sections: dict) -> None:
    """設定ファイルの一部を書き換える（例: update(telegram={"api_id": 1})）。

    GUI から保存したときに使う。ファイル内のコメントは残らない。
    """
    import tomli_w

    path = path or default_config_path()
    data = read_raw(path)
    for name, values in sections.items():
        data.setdefault(name, {}).update(values)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = "# tgdl の設定ファイル（項目の説明は config.example.toml を参照）\n\n"
    path.write_text(header + tomli_w.dumps(data), encoding="utf-8")


def load(path: Path | None = None) -> Config:
    path = path or default_config_path()
    if not path.exists():
        raise ConfigError(f"設定ファイルがありません: {path}\n`tgdl init` で作成してください。")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"設定ファイルの書式が正しくありません: {path}\n{e}") from e

    tg = data.get("telegram", {})
    dl = data.get("download", {})

    api_id = tg.get("api_id")
    api_hash = tg.get("api_hash")
    if not isinstance(api_id, int) or api_id <= 0 or not isinstance(api_hash, str) or not api_hash:
        raise ConfigError(
            f"api_id / api_hash が設定されていません: {path}\n"
            "https://my.telegram.org で取得して [telegram] に書いてください。"
        )

    # 空欄のままだと設定フォルダ自身が保存先になってしまうので、既定の場所に戻す
    root_raw = str(dl.get("root", "")).strip() or DEFAULT_ROOT
    root = Path(os.path.expandvars(root_raw)).expanduser()
    if not root.is_absolute():
        root = (path.parent / root).resolve()

    types = tuple(dl.get("types", DEFAULT_TYPES))
    unknown = [t for t in types if t not in ALL_KINDS]
    if unknown:
        raise ConfigError(f"types に不明な種類があります: {unknown}（使えるもの: {', '.join(ALL_KINDS)}）")

    template = str(dl.get("template", DEFAULT_TEMPLATE))
    try:
        validate_template(template)
    except TemplateError as e:
        raise ConfigError(str(e)) from e

    concurrency = int(dl.get("concurrency", 3))
    if not 1 <= concurrency <= 10:
        raise ConfigError("concurrency は 1〜10 にしてください。")

    parallel = int(dl.get("parallel", 4))
    if not 1 <= parallel <= 8:
        raise ConfigError("parallel は 1〜8 にしてください。")

    skip_duplicates = dl.get("skip_duplicates", True)
    if not isinstance(skip_duplicates, bool):
        raise ConfigError("skip_duplicates は true か false にしてください。")

    return Config(
        api_id=api_id,
        api_hash=api_hash,
        root=root,
        template=template,
        concurrency=concurrency,
        types=types,
        max_flood_wait=int(dl.get("max_flood_wait", 300)),
        parallel=parallel,
        skip_duplicates=skip_duplicates,
        home=path.parent,
    )

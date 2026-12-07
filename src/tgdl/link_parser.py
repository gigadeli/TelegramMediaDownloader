"""Telegram のメッセージリンクを解析する。

対応形式:
  https://t.me/c/<id>/<msg>              非公開グループ/チャンネル
  https://t.me/c/<id>/<topic>/<msg>      フォーラムのトピック
  https://t.me/<username>/<msg>          公開
  https://t.me/<username>/<topic>/<msg>
  ...?single                             アルバムでも1件だけ
  ...?comment=<n>                        チャンネル投稿へのコメント
  tg://privatepost?channel=<id>&post=<msg>
  tg://resolve?domain=<username>&post=<msg>
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

_HOSTS = {"t.me", "telegram.me", "telegram.dog", "www.t.me"}
_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


class LinkError(ValueError):
    pass


@dataclass(frozen=True)
class MessageRef:
    chat: int | str  # 数値なら -100 付きの chat_id、文字列ならユーザー名
    msg_id: int
    topic_id: int | None = None
    comment_id: int | None = None
    single: bool = False


def is_link(text: str) -> bool:
    t = text.strip().lower()
    return t.startswith(("http://", "https://", "tg://")) or any(
        t.startswith(h + "/") for h in _HOSTS
    )


def _channel_id(raw: str) -> int:
    if not raw.isdigit():
        raise LinkError(f"チャンネルIDが数字ではありません: {raw}")
    return int("-100" + raw)


def _positive(raw: str, what: str) -> int:
    if not raw.isdigit() or int(raw) <= 0:
        raise LinkError(f"{what}が正しくありません: {raw}")
    return int(raw)


def parse(url: str) -> MessageRef:
    url = url.strip()
    if not url.lower().startswith(("http://", "https://", "tg://")):
        url = "https://" + url
    parts = urlsplit(url)
    query = parse_qs(parts.query, keep_blank_values=True)
    single = "single" in query
    comment = _positive(query["comment"][0], "コメント番号") if "comment" in query else None

    if parts.scheme == "tg":
        if parts.netloc == "privatepost":
            chat: int | str = _channel_id(query.get("channel", [""])[0])
        elif parts.netloc == "resolve":
            chat = query.get("domain", [""])[0]
            if not _USERNAME.match(chat):
                raise LinkError(f"ユーザー名が正しくありません: {chat}")
        else:
            raise LinkError(f"対応していないリンクです: {url}")
        msg = _positive(query.get("post", [""])[0], "メッセージ番号")
        topic = _positive(query["thread"][0], "トピック番号") if "thread" in query else None
        return MessageRef(chat, msg, topic, comment, single)

    if parts.netloc.lower() not in _HOSTS:
        raise LinkError(f"Telegram のリンクではありません: {url}")

    segs = [s for s in parts.path.split("/") if s]
    if segs and segs[0] == "s":  # t.me/s/<username>/<msg> （Web プレビュー）
        segs = segs[1:]

    if segs and segs[0] == "c":
        if len(segs) == 3:
            return MessageRef(_channel_id(segs[1]), _positive(segs[2], "メッセージ番号"), None, comment, single)
        if len(segs) == 4:
            return MessageRef(
                _channel_id(segs[1]),
                _positive(segs[3], "メッセージ番号"),
                _positive(segs[2], "トピック番号"),
                comment,
                single,
            )
        raise LinkError(f"メッセージ番号を含まないリンクです: {url}")

    if len(segs) in (2, 3) and _USERNAME.match(segs[0]):
        msg = _positive(segs[-1], "メッセージ番号")
        topic = _positive(segs[1], "トピック番号") if len(segs) == 3 else None
        return MessageRef(segs[0], msg, topic, comment, single)

    raise LinkError(f"メッセージへのリンクではありません: {url}")

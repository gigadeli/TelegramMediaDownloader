"""チャットの一覧・指定、メディア付き投稿の一覧。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import AsyncIterator

from telethon import TelegramClient, utils
from telethon.tl import types as tl

from .media import MediaInfo, media_info


class ChatNotFoundError(Exception):
    pass


@dataclass
class ChatInfo:
    id: int
    title: str
    kind: str              # user / bot / group / supergroup / channel / forum
    protected: bool | None  # 保存制限。個人チャットはチャット単位で判定できないので None
    username: str | None
    entity: object


def _chat_info(entity) -> ChatInfo:
    if isinstance(entity, tl.User):
        kind = "bot" if entity.bot else "user"
        protected = None
    elif isinstance(entity, tl.Channel):
        kind = "forum" if entity.forum else ("supergroup" if entity.megagroup else "channel")
        protected = bool(entity.noforwards)
    else:  # tl.Chat（通常グループ）
        kind = "group"
        protected = bool(getattr(entity, "noforwards", False))
    return ChatInfo(
        id=utils.get_peer_id(entity),
        title=utils.get_display_name(entity) or str(utils.get_peer_id(entity)),
        kind=kind,
        protected=protected,
        username=getattr(entity, "username", None),
        entity=entity,
    )


async def list_chats(
    client: TelegramClient,
    *,
    search: str | None = None,
    protected_only: bool = False,
    include_users: bool = True,
) -> list[ChatInfo]:
    chats: list[ChatInfo] = []
    needle = search.casefold() if search else None
    async for dialog in client.iter_dialogs():
        info = _chat_info(dialog.entity)
        if protected_only and not info.protected:
            continue
        if not include_users and info.kind in ("user", "bot"):
            continue
        if needle and needle not in info.title.casefold() and needle != (info.username or "").casefold():
            continue
        chats.append(info)
    return chats


async def resolve_chat(client: TelegramClient, spec: str) -> ChatInfo:
    """ID・@ユーザー名・チャット名（部分一致）からチャットを特定する。"""
    spec = spec.strip()

    if re.fullmatch(r"-?\d+", spec):
        n = int(spec)
        # t.me/c/ のリンクにある ID（-100 なし）でも指定できるようにする
        candidates = [n] if n < 0 else [n, int(f"-100{n}")]
        for cid in candidates:
            try:
                return _chat_info(await client.get_entity(cid))
            except (ValueError, TypeError):
                pass
        # キャッシュに無い場合は会話一覧を読み込んでから探す
        for chat in await list_chats(client):
            if chat.id in candidates:
                return chat
        raise ChatNotFoundError(f"ID {spec} のチャットが見つかりません（参加していますか？）")

    username = spec.lstrip("@")
    if spec.startswith("@") or re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", spec):
        try:
            return _chat_info(await client.get_entity(username))
        except (ValueError, TypeError):
            if spec.startswith("@"):
                raise ChatNotFoundError(f"ユーザー名 {spec} が見つかりません")

    matches = await list_chats(client, search=spec)
    exact = [c for c in matches if c.title.casefold() == spec.casefold()]
    if len(exact) == 1:
        return exact[0]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ChatNotFoundError(f"「{spec}」に一致するチャットがありません。`tgdl chats` で確認してください。")
    lines = "\n".join(f"  {c.id}  {c.title}" for c in matches[:15])
    more = f"\n  …ほか {len(matches) - 15} 件" if len(matches) > 15 else ""
    raise ChatNotFoundError(f"「{spec}」に一致するチャットが複数あります。ID で指定してください:\n{lines}{more}")


async def iter_media(
    client: TelegramClient,
    entity,
    *,
    kinds: tuple[str, ...] | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    search: str | None = None,
    topic_id: int | None = None,
    limit: int | None = None,
    offset_id: int = 0,
) -> AsyncIterator[tuple[object, MediaInfo]]:
    """メディア付きの投稿を新しい順に返す。

    since 以降・until より前の投稿が対象。limit はメディア付き投稿の件数。
    """
    count = 0
    async for msg in client.iter_messages(
        entity,
        offset_date=until,
        offset_id=offset_id,
        search=search or None,
        reply_to=topic_id,
    ):
        if since and msg.date < since:
            break
        info = media_info(msg)
        if info is None or (kinds and info.kind not in kinds):
            continue
        yield msg, info
        count += 1
        if limit and count >= limit:
            break

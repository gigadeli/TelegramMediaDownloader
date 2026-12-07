"""リンクや投稿番号から、保存対象のメッセージを取り出す。"""

from __future__ import annotations

from telethon import TelegramClient
from telethon.tl import types as tl
from telethon.tl.functions.channels import GetFullChannelRequest

from .browser import ChatInfo, ChatNotFoundError, _chat_info, resolve_chat
from .link_parser import MessageRef

ALBUM_MAX = 10  # 1 つのアルバムに入る最大件数


async def chat_for_ref(client: TelegramClient, ref: MessageRef) -> ChatInfo:
    chat = await resolve_chat(client, str(ref.chat))
    if ref.comment_id is None:
        return chat
    # コメントはチャンネルに紐づいた議論グループにある
    if not isinstance(chat.entity, tl.Channel):
        raise ChatNotFoundError("コメントのリンクですが、チャンネルではありません。")
    full = await client(GetFullChannelRequest(chat.entity))
    linked = full.full_chat.linked_chat_id
    for c in full.chats:
        if c.id == linked:
            return _chat_info(c)
    raise ChatNotFoundError("このチャンネルにはコメント用のグループがありません。")


async def fetch_messages(
    client: TelegramClient,
    entity,
    msg_ids: list[int],
    *,
    single: bool = False,
) -> tuple[list, list[int]]:
    """投稿を取得する。アルバムの一部を指定した場合は、アルバム全体に広げる。

    戻り値: (メッセージ一覧（番号順）, 見つからなかった番号)
    """
    found: dict[int, object] = {}
    missing: list[int] = []

    msgs = await client.get_messages(entity, ids=msg_ids)
    for mid, msg in zip(msg_ids, msgs):
        if msg is None or isinstance(msg, tl.MessageEmpty):
            missing.append(mid)
            continue
        found[msg.id] = msg

    if not single:
        for msg in list(found.values()):
            gid = getattr(msg, "grouped_id", None)
            if not gid:
                continue
            near = list(range(max(1, msg.id - ALBUM_MAX + 1), msg.id + ALBUM_MAX))
            near = [i for i in near if i not in found]
            if not near:
                continue
            for m in await client.get_messages(entity, ids=near):
                if m is not None and getattr(m, "grouped_id", None) == gid:
                    found[m.id] = m

    return [found[k] for k in sorted(found)], missing


async def resolve_ref(client: TelegramClient, ref: MessageRef) -> tuple[ChatInfo, list, list[int]]:
    chat = await chat_for_ref(client, ref)
    msg_id = ref.comment_id if ref.comment_id is not None else ref.msg_id
    messages, missing = await fetch_messages(client, chat.entity, [msg_id], single=ref.single)
    return chat, messages, missing

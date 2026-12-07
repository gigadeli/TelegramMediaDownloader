"""画面で使うデータ。Telethon に依存しない形にして、画面単体でも試せるようにする。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from PySide6.QtGui import QPixmap

KIND_LABEL = {
    "photo": "写真",
    "video": "動画",
    "document": "ファイル",
    "audio": "音声",
    "voice": "ボイス",
    "animation": "GIF",
    "sticker": "ステッカー",
    "video_note": "丸動画",
}

CHAT_KIND_LABEL = {
    "user": "個人",
    "bot": "ボット",
    "group": "グループ",
    "supergroup": "グループ",
    "channel": "チャンネル",
    "forum": "フォーラム",
}

# フィルタのチップ → 対象の種類
FILTERS: list[tuple[str, tuple[str, ...] | None]] = [
    ("すべて", None),
    ("写真", ("photo",)),
    ("動画", ("video", "video_note")),
    ("GIF", ("animation",)),
    ("ファイル", ("document",)),
    ("音声", ("audio", "voice")),
]


@dataclass
class ChatItem:
    id: int
    title: str
    kind: str
    protected: bool | None
    username: str | None = None
    entity: object = None
    avatar: QPixmap | None = None
    favorite: bool = False

    @property
    def initials(self) -> str:
        t = self.title.strip()
        return t[:1].upper() if t else "?"


@dataclass
class MediaItem:
    chat_id: int
    msg_id: int
    date: datetime
    kind: str
    size: int | None
    name: str | None
    text: str
    grouped_id: int | None = None
    album_index: int = 0     # アルバム内の順番（1 始まり）。アルバムでなければ 0
    album_count: int = 0
    duration: int | None = None
    width: int | None = None
    height: int | None = None
    ext: str = ""
    message: object = None   # Telethon の Message（保存に使う）
    thumb: QPixmap | None = None
    thumb_sharp: bool = False  # True ならぼかしではなく本来のサムネイル
    saved_path: str | None = None
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> tuple[int, int]:
        return (self.chat_id, self.msg_id)


def fmt_duration(sec: int | None) -> str:
    if not sec:
        return ""
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


_WEEK = "月火水木金土日"


def fmt_day(d: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now(d.tzinfo)
    if d.date() == now.date():
        return "今日"
    if (now.date() - d.date()).days == 1:
        return "昨日"
    w = _WEEK[d.weekday()]
    if d.year == now.year:
        return f"{d.month}月{d.day}日（{w}）"
    return f"{d.year}年{d.month}月{d.day}日（{w}）"

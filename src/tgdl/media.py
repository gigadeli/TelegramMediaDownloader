"""メッセージに付いているメディアの種類・ファイル名・サイズを判定する。"""

from __future__ import annotations

import mimetypes
from dataclasses import dataclass

from telethon.tl import types as tl

ALL_KINDS = (
    "photo",
    "video",
    "document",
    "audio",
    "voice",
    "animation",
    "sticker",
    "video_note",
)

# mimetypes が返す拡張子の言い換え
_EXT_FIX = {".jpe": ".jpg", ".jpeg": ".jpg", ".oga": ".ogg", ".mp4v": ".mp4", ".qt": ".mov"}

# Windows の mimetypes に入っていないことがある型
_MIME_EXT = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "image/webp": ".webp",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "application/x-tgsticker": ".tgs",
}


@dataclass(frozen=True)
class MediaInfo:
    kind: str
    media_id: int
    original_name: str | None
    ext: str
    size: int | None

    @property
    def filename(self) -> str:
        """保存に使うファイル名。元の名前が無ければ種類名から作る。"""
        if self.original_name:
            return self.original_name
        return f"{self.kind}{self.ext}"


def ext_from_mime(mime: str | None) -> str:
    if not mime:
        return ".bin"
    if mime in _MIME_EXT:
        return _MIME_EXT[mime]
    ext = mimetypes.guess_extension(mime) or ".bin"
    return _EXT_FIX.get(ext, ext)


def _photo_size(photo: tl.Photo) -> int | None:
    best = 0
    for s in photo.sizes:
        if isinstance(s, tl.PhotoSize):
            best = max(best, s.size)
        elif isinstance(s, tl.PhotoSizeProgressive) and s.sizes:
            best = max(best, max(s.sizes))
    return best or None


def _document_info(doc: tl.Document) -> MediaInfo:
    name: str | None = None
    kind = "document"
    for attr in doc.attributes:
        if isinstance(attr, tl.DocumentAttributeFilename):
            name = attr.file_name
    # 種類は「ステッカー > GIF > 丸動画 > 動画 > 音声」の優先順で決める
    attrs = {type(a): a for a in doc.attributes}
    if tl.DocumentAttributeSticker in attrs:
        kind = "sticker"
    elif tl.DocumentAttributeAnimated in attrs:
        kind = "animation"
    elif tl.DocumentAttributeVideo in attrs:
        kind = "video_note" if attrs[tl.DocumentAttributeVideo].round_message else "video"
    elif tl.DocumentAttributeAudio in attrs:
        kind = "voice" if attrs[tl.DocumentAttributeAudio].voice else "audio"

    if name and "." in name:
        ext = "." + name.rsplit(".", 1)[1].lower()
    else:
        ext = ext_from_mime(doc.mime_type)
    return MediaInfo(kind=kind, media_id=doc.id, original_name=name, ext=ext, size=doc.size)


def media_info(message) -> MediaInfo | None:
    """メッセージのメディア情報を返す。保存できるメディアが無ければ None。"""
    media = getattr(message, "media", None)
    if isinstance(media, tl.MessageMediaPhoto) and isinstance(media.photo, tl.Photo):
        return MediaInfo("photo", media.photo.id, None, ".jpg", _photo_size(media.photo))
    if isinstance(media, tl.MessageMediaDocument) and isinstance(media.document, tl.Document):
        return _document_info(media.document)
    return None


def format_size(n: int | None) -> str:
    if n is None:
        return "?"
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{n}B"

from types import SimpleNamespace

import pytest
from telethon.tl import types as tl

from tgdl.media import format_size, media_info


def _doc(attrs, mime="application/octet-stream", size=1000):
    d = tl.Document(
        id=42, access_hash=0, file_reference=b"", date=None, mime_type=mime,
        size=size, dc_id=1, attributes=attrs,
    )
    return SimpleNamespace(media=tl.MessageMediaDocument(document=d))


def test_photo():
    photo = tl.Photo(
        id=7, access_hash=0, file_reference=b"", date=None, dc_id=1,
        sizes=[tl.PhotoSize(type="m", w=1, h=1, size=100), tl.PhotoSizeProgressive(type="y", w=2, h=2, sizes=[10, 500])],
    )
    info = media_info(SimpleNamespace(media=tl.MessageMediaPhoto(photo=photo)))
    assert (info.kind, info.media_id, info.ext, info.size, info.filename) == ("photo", 7, ".jpg", 500, "photo.jpg")


@pytest.mark.parametrize(
    "attrs, mime, kind, filename",
    [
        ([tl.DocumentAttributeFilename("報告書.PDF")], "application/pdf", "document", "報告書.PDF"),
        ([tl.DocumentAttributeVideo(duration=1, w=1, h=1)], "video/mp4", "video", "video.mp4"),
        ([tl.DocumentAttributeVideo(duration=1, w=1, h=1, round_message=True)], "video/mp4", "video_note", "video_note.mp4"),
        ([tl.DocumentAttributeAudio(duration=1, voice=True)], "audio/ogg", "voice", "voice.ogg"),
        ([tl.DocumentAttributeAudio(duration=1), tl.DocumentAttributeFilename("a.mp3")], "audio/mpeg", "audio", "a.mp3"),
        ([tl.DocumentAttributeAnimated(), tl.DocumentAttributeVideo(duration=1, w=1, h=1)], "video/mp4", "animation", "animation.mp4"),
        ([tl.DocumentAttributeSticker(alt="", stickerset=tl.InputStickerSetEmpty())], "image/webp", "sticker", "sticker.webp"),
    ],
)
def test_document_kinds(attrs, mime, kind, filename):
    info = media_info(_doc(attrs, mime))
    assert info.kind == kind
    assert info.filename == filename


def test_no_media():
    assert media_info(SimpleNamespace(media=None)) is None
    assert media_info(SimpleNamespace(media=tl.MessageMediaGeo(geo=tl.GeoPointEmpty()))) is None


def test_format_size():
    assert format_size(None) == "?"
    assert format_size(500) == "500B"
    assert format_size(1536) == "1.5KB"
    assert format_size(5 * 1024**3) == "5.0GB"

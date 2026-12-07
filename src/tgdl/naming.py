"""保存先パスを作る。Windows で使えない文字やパス長に対応する。"""

from __future__ import annotations

import re
import string
from datetime import datetime
from pathlib import Path

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
SEGMENT_MAX = 120   # フォルダ名・ファイル名1つあたりの最大文字数
PATH_MAX = 250      # 全体の最大文字数（MAX_PATH=260 の手前）

FIELDS = ("chat_title", "chat_id", "date", "msg_id", "filename", "kind", "ext", "grouped_id")


class TemplateError(ValueError):
    pass


def sanitize(name: str, max_len: int = SEGMENT_MAX) -> str:
    """ファイル名・フォルダ名1つ分を Windows で使える形にする。"""
    name = _FORBIDDEN.sub("_", name)
    name = name.strip().rstrip(". ")
    if not name:
        name = "_"
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or len(ext) > 10:
        stem, ext = name, ""
    if stem.upper() in _RESERVED or stem.split(".")[0].upper() in _RESERVED:
        stem = "_" + stem
    if len(name) > max_len:
        keep = max_len - (len(ext) + 1 if ext else 0)
        stem = stem[: max(keep, 1)].rstrip(". ")
    return f"{stem}.{ext}" if ext else stem


def validate_template(template: str) -> None:
    for _, field, _, _ in string.Formatter().parse(template):
        if field is not None and field not in FIELDS:
            raise TemplateError(f"テンプレートに不明な項目があります: {{{field}}}（使えるもの: {', '.join(FIELDS)}）")
    if "{filename}" not in template and "{ext}" not in template:
        raise TemplateError("テンプレートには {filename} か {ext} が必要です。")


def build_path(
    root: Path,
    template: str,
    *,
    chat_title: str,
    chat_id: int,
    date: datetime,
    msg_id: int,
    filename: str,
    kind: str,
    ext: str,
    grouped_id: int | None,
) -> Path:
    """テンプレートを埋めて保存先パスを返す。

    "/" ごとに区切ってから埋めるので、チャット名に "/" があっても余計なフォルダはできない。
    """
    validate_template(template)
    values = {
        "chat_title": chat_title,
        "chat_id": chat_id,
        "date": date,
        "msg_id": msg_id,
        "filename": filename,
        "kind": kind,
        "ext": ext.lstrip("."),
        "grouped_id": grouped_id or "",
    }
    segments = [s for s in template.replace("\\", "/").split("/") if s]
    parts = [sanitize(seg.format(**values)) for seg in segments]

    path = root.joinpath(*parts)
    overflow = len(str(path)) - PATH_MAX
    if overflow > 0:
        # 長すぎる場合はファイル名を削る（拡張子は残す）
        last = parts[-1]
        parts[-1] = sanitize(last, max(len(last) - overflow, 20))
        path = root.joinpath(*parts)
    return path


def unique_path(path: Path) -> Path:
    """同名のファイルがあれば " (2)" などを付けた別名を返す。"""
    if not path.exists():
        return path
    for i in range(2, 10_000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    raise FileExistsError(f"空いているファイル名が見つかりません: {path}")

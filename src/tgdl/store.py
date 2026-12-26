"""ダウンロード履歴（SQLite）。同じ投稿を二度ダウンロードしないために使う。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
  chat_id     INTEGER NOT NULL,
  msg_id      INTEGER NOT NULL,
  media_id    INTEGER,
  path        TEXT,
  size        INTEGER,
  status      TEXT NOT NULL,
  error       TEXT,
  created_at  TEXT NOT NULL,
  PRIMARY KEY (chat_id, msg_id)
);
CREATE INDEX IF NOT EXISTS idx_downloads_media ON downloads(media_id);
"""


@dataclass(frozen=True)
class Record:
    chat_id: int
    msg_id: int
    media_id: int | None
    path: str | None
    size: int | None
    status: str
    error: str | None


class Store:
    def __init__(self, path: Path | str):
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path))
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def get(self, chat_id: int, msg_id: int) -> Record | None:
        row = self._db.execute(
            "SELECT chat_id, msg_id, media_id, path, size, status, error FROM downloads "
            "WHERE chat_id = ? AND msg_id = ?",
            (chat_id, msg_id),
        ).fetchone()
        return Record(*row) if row else None

    def done_path(self, chat_id: int, msg_id: int) -> Path | None:
        """ダウンロード済みで、ファイルが今も残っていればそのパスを返す。"""
        rec = self.get(chat_id, msg_id)
        if rec and rec.status == "done" and rec.path and Path(rec.path).exists():
            return Path(rec.path)
        return None

    def mark_done(self, chat_id: int, msg_id: int, media_id: int | None, path: Path, size: int | None) -> None:
        self._upsert(chat_id, msg_id, media_id, str(path), size, "done", None)

    def mark_failed(self, chat_id: int, msg_id: int, media_id: int | None, error: str) -> None:
        if self.done_path(chat_id, msg_id):  # もう一度保存するのに失敗しても、前に保存したものは残っている
            return
        self._upsert(chat_id, msg_id, media_id, None, None, "failed", error)

    def _upsert(self, chat_id, msg_id, media_id, path, size, status, error) -> None:
        self._db.execute(
            "INSERT INTO downloads (chat_id, msg_id, media_id, path, size, status, error, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(chat_id, msg_id) DO UPDATE SET media_id=excluded.media_id, path=excluded.path, "
            "size=excluded.size, status=excluded.status, error=excluded.error, created_at=excluded.created_at",
            (chat_id, msg_id, media_id, path, size, status, error, datetime.now(timezone.utc).isoformat()),
        )
        self._db.commit()

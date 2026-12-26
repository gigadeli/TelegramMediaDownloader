"""メディアのダウンロード。並列数の制御・再試行・履歴の記録を行う。"""

from __future__ import annotations

import asyncio
import errno
import os
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from telethon import TelegramClient, errors
from telethon.tl import types as tl

from .browser import ChatInfo
from .config import Config
from .media import MediaInfo, media_info
from .naming import build_path
from .store import Store

MAX_RETRIES = 4

# 大きなファイルは範囲を分けて同時に取りに行く（1 本の接続でも要求を重ねられるので速くなる）
PARALLEL_MIN_SIZE = 10 * 1024 * 1024  # これ以上のファイルを分割する
CHUNK = 512 * 1024                    # Telethon が 1 回に要求できる最大の大きさ


# ウイルス対策ソフト・検索の索引・エクスプローラーのサムネイル作成などが、書き終えたばかりのファイルを
# 少しの間開いていることがある。そのとき Windows は名前の変更・削除・開き直しを
# 「別のプロセスが使用中」（WinError 32）などで断るので、少し待ってやり直す（合計およそ 15 秒）。
LOCK_WINERRORS = (5, 32, 33)  # アクセス拒否 / 共有違反 / ロック違反
LOCK_DELAYS = (0.1, 0.25, 0.5, 1, 1, 2, 2, 3, 5)


def is_locked(e: BaseException) -> bool:
    """ほかのソフトがファイルを使用中のときのエラーか。

    os.replace や unlink は Windows のエラー番号（winerror）が付くので、それで分かる。
    open() は C ランタイムを通るため「使用中」でも winerror が付かず、ただのアクセス拒否（errno 13）になる。
    Windows ではこれも使用中の見込みが高いので、待ってやり直す対象にする（本当に権限がないときは、待ったあとで失敗する）。
    """
    if not isinstance(e, OSError):
        return False
    winerror = getattr(e, "winerror", None)
    if winerror is not None:
        return winerror in LOCK_WINERRORS
    return os.name == "nt" and isinstance(e, PermissionError) and e.errno == errno.EACCES


LOCK_NOTE_AFTER = 1.5  # これ以上待つときだけ知らせる（ふつうは一瞬で空くので、毎回は知らせない）


async def when_unlocked(fn, *args, on_wait=None):
    """fn(*args) を実行する。ほかのソフトが使用中で断られたら、少し待ってやり直す。"""
    waited = 0.0
    for delay in (*LOCK_DELAYS, None):
        try:
            return fn(*args)
        except OSError as e:
            if delay is None or not is_locked(e):
                raise
            if on_wait is not None and waited >= LOCK_NOTE_AFTER:
                on_wait()
                on_wait = None  # 知らせるのは 1 回だけ
            await asyncio.sleep(delay)
            waited += delay


class FileLockedError(RuntimeError):
    """受け取りは終わったが、ほかのソフトが使用中で本来の名前にできなかった。"""


def parallel_document(msg) -> tl.Document | None:
    """分割ダウンロードの対象ならその Document を返す。"""
    media = getattr(msg, "media", None)
    if isinstance(media, tl.MessageMediaDocument) and isinstance(media.document, tl.Document):
        if (media.document.size or 0) >= PARALLEL_MIN_SIZE:
            return media.document
    return None


def split_ranges(size: int, parts: int, chunk: int = CHUNK) -> list[tuple[int, int]]:
    """ファイルを chunk 単位で parts 個の連続した範囲に分ける。戻り値は (先頭の chunk 番号, chunk 数)。"""
    total = -(-size // chunk)
    parts = max(1, min(parts, total))
    per = -(-total // parts)
    return [(first, min(per, total - first)) for first in range(0, total, per)]


@dataclass(frozen=True)
class Result:
    msg_id: int
    status: str  # done / skipped / failed / cancelled
    path: Path | None = None
    reason: str | None = None
    size: int | None = None


class Reporter(Protocol):
    def start(self, key: int, label: str, total: int | None) -> None: ...
    def progress(self, key: int, current: int, total: int) -> None: ...
    def finish(self, key: int, result: Result) -> None: ...
    def note(self, text: str) -> None: ...


class NullReporter:
    def start(self, key, label, total): pass
    def progress(self, key, current, total): pass
    def finish(self, key, result): pass
    def note(self, text): pass


class Downloader:
    def __init__(
        self,
        client: TelegramClient,
        store: Store,
        cfg: Config,
        *,
        reporter: Reporter | None = None,
        root: Path | None = None,
        force: bool = False,
        semaphore: asyncio.Semaphore | None = None,
    ):
        self.client = client
        self.store = store
        self.cfg = cfg
        self.reporter = reporter or NullReporter()
        self.root = root or cfg.root
        self.force = force
        self._sem = semaphore or asyncio.Semaphore(cfg.concurrency)
        self._reserved: set[Path] = set()
        self._cleanup: set[asyncio.Task] = set()  # 使用中で消せなかった途中のファイルを、あとで消すタスク

    async def download(self, chat: ChatInfo, messages: list, kinds: tuple[str, ...] | None = None) -> list[Result]:
        tasks = [self.download_message(chat, m, kinds) for m in messages]
        return list(await asyncio.gather(*tasks))

    async def download_message(self, chat: ChatInfo, msg, kinds: tuple[str, ...] | None = None) -> Result:
        """1 件を保存する。このタスクを cancel() すると、途中のファイルを消して「中止」を知らせる。"""
        try:
            # 同じファイルは 1 件ずつ。先のものが終わってから、重複かどうかを確かめる（待つ間は同時保存の枠を使わない）
            async with self._media_turn(msg), self._sem:
                try:
                    result = await self._download_one(chat, msg, kinds)
                except Exception as e:  # 1 件の失敗で全体を止めない
                    result = Result(msg.id, "failed", reason=f"{type(e).__name__}: {e}")
                    info = media_info(msg)
                    self.store.mark_failed(chat.id, msg.id, info.media_id if info else None, result.reason)
        except asyncio.CancelledError:
            self.reporter.finish(msg.id, Result(msg.id, "cancelled", reason="中止しました"))
            raise
        self.reporter.finish(msg.id, result)
        return result

    @property
    def _skip_duplicates(self) -> bool:
        return self.cfg.skip_duplicates and not self.force

    def _media_turn(self, msg):
        info = media_info(msg) if self._skip_duplicates else None
        return self.store.media_lock(info.media_id) if info else nullcontext()

    def _reserve(self, path: Path) -> Path:
        """同時に走る他のダウンロードとも重ならないファイル名を確保する。"""
        cand, i = path, 2
        while cand.exists() or cand in self._reserved or cand.with_name(cand.name + ".part").exists():
            cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
            i += 1
        self._reserved.add(cand)
        return cand

    async def _download_one(self, chat: ChatInfo, msg, kinds) -> Result:
        info: MediaInfo | None = media_info(msg)
        if info is None:
            return Result(msg.id, "skipped", reason="メディアなし")
        if kinds and info.kind not in kinds:
            return Result(msg.id, "skipped", reason=f"対象外の種類（{info.kind}）")
        if not self.force:
            done = self.store.done_path(chat.id, msg.id)
            if done:
                return Result(msg.id, "skipped", path=done, reason="保存済み")
        if self._skip_duplicates:
            same = self.store.find_media(info.media_id)
            if same:
                # この投稿も保存済みとして記録する（一覧に「保存済み」と出し、場所も開けるように）
                self.store.mark_done(chat.id, msg.id, info.media_id, same, same.stat().st_size)
                return Result(msg.id, "skipped", path=same, reason="同じファイルを保存済み")

        target = build_path(
            self.root,
            self.cfg.template,
            chat_title=chat.title,
            chat_id=chat.id,
            date=msg.date.astimezone(),
            msg_id=msg.id,
            filename=info.filename,
            kind=info.kind,
            ext=info.ext,
            grouped_id=getattr(msg, "grouped_id", None),
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target = self._reserve(target)
        part = target.with_name(target.name + ".part")

        self.reporter.start(msg.id, target.name, info.size)

        def on_progress(current: int, total: int) -> None:
            self.reporter.progress(msg.id, current, total)

        try:
            try:
                msg = await self._fetch_with_retry(chat, msg, part, on_progress)
            except BaseException:
                self._discard_part(part)
                raise
            try:
                await when_unlocked(os.replace, part, target, on_wait=lambda: self._note_locked(target))
            except asyncio.CancelledError:
                self._discard_part(part)
                raise
            except OSError as e:
                if not is_locked(e):
                    self._discard_part(part)
                    raise
                # 受け取ったデータは捨てずに残す（もう一度ダウンロードしなくて済むように）
                raise FileLockedError(
                    f"ほかのソフト（ウイルス対策ソフトなど）が使用中のため、名前を変えられませんでした。"
                    f"受け取ったデータは {part} に残しています。名前の最後の .part を消せば使えます"
                ) from e
        finally:
            self._reserved.discard(target)

        size = target.stat().st_size
        self.store.mark_done(chat.id, msg.id, info.media_id, target, size)
        return Result(msg.id, "done", path=target, size=size)

    def _note_locked(self, path: Path) -> None:
        self.reporter.note(f"{path.name} をほかのソフトが使用中です。空くのを待っています…")

    def _discard_part(self, part: Path) -> None:
        """途中のファイルを消す。ほかのソフトが使用中なら、空いたときに消す。"""
        try:
            part.unlink(missing_ok=True)
        except OSError as e:
            if not is_locked(e):
                return
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            task = loop.create_task(self._unlink_later(part))
            self._cleanup.add(task)
            task.add_done_callback(self._cleanup.discard)

    @staticmethod
    async def _unlink_later(part: Path) -> None:
        try:
            await when_unlocked(part.unlink, True)  # missing_ok=True
        except OSError:
            pass  # 消せなければ残す（次の保存は別の名前になる）

    async def _fetch_with_retry(self, chat: ChatInfo, msg, part: Path, on_progress):
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                # やり直しのとき、前の回のファイルをほかのソフトがまだ開いていることがある
                f = await when_unlocked(open, part, "wb", on_wait=lambda: self._note_locked(part))
                with f:
                    await self._fetch(msg, f, on_progress)
                return msg
            except errors.FloodWaitError as e:
                if e.seconds > self.cfg.max_flood_wait or attempt == MAX_RETRIES:
                    raise
                self.reporter.note(f"Telegram から {e.seconds} 秒待つよう指示されました。待機します…")
                await asyncio.sleep(e.seconds + 1)
            except (errors.FileReferenceExpiredError, errors.FileReferenceInvalidError):
                # ファイル参照の期限切れ。メッセージを取り直すと新しい参照が付く
                if attempt == MAX_RETRIES:
                    raise
                fresh = await self.client.get_messages(chat.entity, ids=msg.id)
                if fresh is None:
                    raise RuntimeError("メッセージが削除されました")
                msg = fresh
            except (ConnectionError, asyncio.TimeoutError, errors.ServerError) as e:
                if attempt == MAX_RETRIES:
                    raise
                wait = 2 ** attempt
                self.reporter.note(f"通信エラー（{type(e).__name__}）。{wait} 秒後に再試行します…")
                await asyncio.sleep(wait)
        raise RuntimeError("再試行の上限に達しました")

    async def _fetch(self, msg, f, on_progress) -> None:
        doc = parallel_document(msg)
        if doc is not None and self.cfg.parallel > 1:
            try:
                await self._fetch_parallel(doc, f, on_progress)
                return
            except Exception as e:
                # CDN 経由で配信されるファイルは分割で取れないので、ふつうの方法に切り替える
                if type(e).__name__ != "_CdnRedirect":
                    raise
                f.seek(0)
                f.truncate()
        await self.client.download_media(msg, file=f, progress_callback=on_progress)

    async def _fetch_parallel(self, doc: tl.Document, f, on_progress) -> None:
        size = doc.size
        f.truncate(size)
        received = 0

        async def worker(first: int, count: int) -> None:
            nonlocal received
            pos = first * CHUNK
            end = min((first + count) * CHUNK, size)
            async for chunk in self.client.iter_download(
                doc, offset=pos, limit=count, request_size=CHUNK, file_size=size
            ):
                # 同じスレッドで動くので、seek と write の間に他の書き込みは入らない
                f.seek(pos)
                f.write(chunk)
                pos += len(chunk)
                received += len(chunk)
                on_progress(received, size)
            if pos != end:
                raise ConnectionError(f"一部しか受信できませんでした（{pos - first * CHUNK}/{end - first * CHUNK} バイト）")

        # 1 つでも失敗したら残りを止める。再試行の判定が効くように、元の例外を投げ直す
        try:
            async with asyncio.TaskGroup() as tg:
                for first, count in split_ranges(size, self.cfg.parallel):
                    tg.create_task(worker(first, count))
        except ExceptionGroup as eg:
            first_error = eg.exceptions[0]
            while isinstance(first_error, ExceptionGroup):
                first_error = first_error.exceptions[0]
            raise first_error from None

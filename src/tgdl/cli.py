"""コマンドライン操作 (`tgdl ...`)。"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable, Optional, TypeVar

import typer
from rich.console import Console
from rich.markup import escape as esc
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.table import Table
from typer.core import TyperCommand

from . import config as config_mod
from .browser import ChatInfo, ChatNotFoundError, iter_media, list_chats, resolve_chat
from .config import Config, ConfigError
from .downloader import Downloader, Result
from .link_parser import LinkError, is_link, parse
from .media import ALL_KINDS, format_size
from .naming import TemplateError
from .resolver import fetch_messages, resolve_ref
from .store import Store
from .tg_client import NotLoggedInError, ensure_authorized, login, make_client

app = typer.Typer(
    help="Telegram メディアダウンロード補助ツール",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)
console = Console()
T = TypeVar("T")

_state: dict[str, Optional[Path]] = {"config": None}
_USER_ERRORS = (ConfigError, NotLoggedInError, ChatNotFoundError, LinkError, TemplateError)


@app.callback()
def _root(
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="設定ファイルの場所（既定: %APPDATA%\\tgdl\\config.toml）"),
) -> None:
    _state["config"] = config


class ChatCommand(TyperCommand):
    """チャットの ID（-1001234567890 のような負の数）を、オプションと間違えずに受け取る。"""

    def parse_args(self, ctx, args):
        # 負の数があるときだけ緩める（ふだんは打ち間違えたオプションをきちんと知らせる）
        if any(re.fullmatch(r"-\d+", a) for a in args):
            ctx.ignore_unknown_options = True
        return super().parse_args(ctx, args)


# ---------------------------------------------------------------- 共通処理

def _load_config() -> Config:
    return config_mod.load(_state["config"])


def _run(fn: Callable[[Config], Awaitable[T]]) -> T:
    try:
        cfg = _load_config()
        return asyncio.run(fn(cfg))
    except _USER_ERRORS as e:
        console.print(f"[red]エラー:[/] {esc(str(e))}")
        raise typer.Exit(1)
    except KeyboardInterrupt:
        console.print("[yellow]中断しました。[/]")
        raise typer.Exit(130)


async def _with_client(cfg: Config, fn):
    client = make_client(cfg)
    try:
        await ensure_authorized(client)
        return await fn(client)
    finally:
        await client.disconnect()


def _parse_date(text: Optional[str], *, end: bool = False) -> Optional[datetime]:
    """YYYY-MM-DD（ローカル時刻）を日時にする。end=True ならその日の終わり（翌日 0 時）。"""
    if not text:
        return None
    try:
        d = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise typer.BadParameter(f"日付は YYYY-MM-DD で指定してください: {text}")
    if end:
        d += timedelta(days=1)
    return d.astimezone()


def _parse_kinds(text: Optional[str], default: tuple[str, ...]) -> tuple[str, ...]:
    if not text:
        return default
    if text == "all":
        return ALL_KINDS
    kinds = tuple(k.strip() for k in text.split(",") if k.strip())
    bad = [k for k in kinds if k not in ALL_KINDS]
    if bad:
        raise typer.BadParameter(f"不明な種類: {', '.join(bad)}（使えるもの: {', '.join(ALL_KINDS)}, all）")
    return kinds


def _parse_ids(items: list[str]) -> list[int]:
    """「55」「55,56」「50-60」を投稿番号の一覧にする。"""
    ids: list[int] = []
    for item in items:
        for part in item.split(","):
            part = part.strip()
            if not part:
                continue
            m = re.fullmatch(r"(\d+)-(\d+)", part)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a > b:
                    a, b = b, a
                if b - a > 5000:
                    raise typer.BadParameter(f"範囲が広すぎます（5000 件まで）: {part}")
                ids.extend(range(a, b + 1))
            elif part.isdigit():
                ids.append(int(part))
            else:
                raise typer.BadParameter(f"投稿番号が正しくありません: {part}")
    return list(dict.fromkeys(ids))


def _protected_label(chat: ChatInfo) -> str:
    if chat.protected is None:
        return "-"
    return "[red]制限あり[/]" if chat.protected else ""


class RichReporter:
    def __init__(self, progress: Progress):
        self.p = progress
        self.tasks: dict[int, int] = {}

    def start(self, key, label, total):
        self.tasks[key] = self.p.add_task(esc(label), total=total)

    def progress(self, key, current, total):
        if key in self.tasks:
            self.p.update(self.tasks[key], completed=current, total=total)

    def finish(self, key, result: Result):
        task = self.tasks.pop(key, None)
        if task is not None:
            self.p.remove_task(task)
        if result.status == "done":
            self.p.console.print(f"[green]保存[/] #{result.msg_id}  {esc(str(result.path))}  ({format_size(result.size)})")
        elif result.status == "skipped":
            where = f"  {esc(str(result.path))}" if result.path else ""
            self.p.console.print(f"[dim]スキップ #{result.msg_id}  {esc(result.reason or '')}{where}[/]")
        elif result.status == "cancelled":
            self.p.console.print(f"[yellow]中止[/] #{result.msg_id}")
        else:
            self.p.console.print(f"[red]失敗[/] #{result.msg_id}  {esc(result.reason or '')}")

    def note(self, text):
        self.p.console.print(f"[yellow]{esc(text)}[/]")


async def _download(client, cfg: Config, chat: ChatInfo, messages: list, *, kinds, root, force) -> list[Result]:
    progress = Progress(
        TextColumn("[bold]{task.description}", justify="left"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=True,
    )
    me = await client.get_me(input_peer=True)
    home = config_mod.account_home(cfg.home, me.user_id)
    with Store(home / cfg.db_path.name) as store, progress:
        dl = Downloader(client, store, cfg, reporter=RichReporter(progress), root=root, force=force)
        return await dl.download(chat, messages, kinds)


def _summary(results: list[Result]) -> None:
    done = sum(r.status == "done" for r in results)
    skipped = sum(r.status == "skipped" for r in results)
    failed = sum(r.status == "failed" for r in results)
    color = "red" if failed else "green"
    console.print(f"[{color}]完了: 保存 {done} 件 / スキップ {skipped} 件 / 失敗 {failed} 件[/]")
    if failed:
        raise typer.Exit(1)


# ---------------------------------------------------------------- コマンド

@app.command()
def init() -> None:
    """設定ファイルのひな形を作る。"""
    path = _state["config"] or config_mod.default_config_path()
    if config_mod.write_example(path):
        console.print(f"設定ファイルを作りました: [bold]{esc(str(path))}[/]")
    else:
        console.print(f"設定ファイルは既にあります: [bold]{esc(str(path))}[/]")
    console.print(
        "\n次の手順:\n"
        "  1. https://my.telegram.org にログイン → API development tools で api_id と api_hash を取得\n"
        f"  2. 設定ファイルの \\[telegram] に書き込む（例: notepad \"{esc(str(path))}\"）\n"
        "  3. `tgdl login` でログイン"
    )


@app.command("login")
def login_cmd() -> None:
    """Telegram にログインする（初回のみ）。"""

    async def main(cfg: Config):
        client = make_client(cfg)
        try:
            name = await login(client)
        finally:
            await client.disconnect()
        console.print(f"[green]ログインしました:[/] {esc(name)}")
        console.print(f"[dim]セッション: {esc(str(cfg.session_path))}.session（他人に渡さないでください）[/]")

    _run(main)


@app.command()
def logout() -> None:
    """ログアウトしてセッションを削除する。"""
    if not typer.confirm("ログアウトしてセッションを削除しますか？"):
        raise typer.Exit()

    async def main(cfg: Config):
        async def body(client):
            await client.log_out()

        await _with_client(cfg, body)
        console.print("ログアウトしました。")

    _run(main)


@app.command()
def chats(
    protected: bool = typer.Option(False, "--protected", "-p", help="保存制限のあるチャットだけ"),
    groups: bool = typer.Option(False, "--groups", "-g", help="グループ・チャンネルだけ（個人チャットを除く）"),
    search: Optional[str] = typer.Option(None, "--search", "-s", help="名前で絞り込む"),
) -> None:
    """参加しているチャットの一覧。"""

    async def main(cfg: Config):
        found = await _with_client(
            cfg, lambda c: list_chats(c, search=search, protected_only=protected, include_users=not groups)
        )
        table = Table(show_lines=False)
        table.add_column("ID", justify="right", no_wrap=True)
        table.add_column("種類", no_wrap=True)
        table.add_column("保存制限", no_wrap=True)
        table.add_column("名前")
        table.add_column("ユーザー名", no_wrap=True)
        for ch in found:
            table.add_row(str(ch.id), ch.kind, _protected_label(ch), esc(ch.title), f"@{ch.username}" if ch.username else "")
        console.print(table)
        console.print(f"[dim]{len(found)} 件[/]")

    _run(main)


@app.command("list", cls=ChatCommand)
def list_cmd(
    chat: str = typer.Argument(..., help="チャットの ID・@ユーザー名・名前"),
    limit: int = typer.Option(30, "--limit", "-n", help="表示する件数"),
    since: Optional[str] = typer.Option(None, "--since", help="この日以降（YYYY-MM-DD）"),
    until: Optional[str] = typer.Option(None, "--until", help="この日まで（YYYY-MM-DD）"),
    types: Optional[str] = typer.Option(None, "--type", "-t", help="種類（カンマ区切り。all ですべて）"),
    search: Optional[str] = typer.Option(None, "--search", "-s", help="本文で検索"),
    topic: Optional[int] = typer.Option(None, "--topic", help="フォーラムのトピック番号"),
) -> None:
    """チャット内のメディア付き投稿を新しい順に一覧する。"""

    async def main(cfg: Config):
        kinds = _parse_kinds(types, ALL_KINDS)

        async def body(client):
            ch = await resolve_chat(client, chat)
            rows = []
            async for msg, info in iter_media(
                client, ch.entity, kinds=kinds, since=_parse_date(since), until=_parse_date(until, end=True),
                search=search, topic_id=topic, limit=limit,
            ):
                rows.append((msg, info))
            return ch, rows

        ch, rows = await _with_client(cfg, body)
        console.print(f"[bold]{esc(ch.title)}[/]  ID {ch.id}  {_protected_label(ch)}")

        albums: dict[int, str] = {}
        table = Table()
        table.add_column("投稿番号", justify="right", no_wrap=True)
        table.add_column("日時", no_wrap=True)
        table.add_column("種類", no_wrap=True)
        table.add_column("サイズ", justify="right", no_wrap=True)
        table.add_column("アルバム", no_wrap=True)
        table.add_column("ファイル名 / 本文")
        for msg, info in rows:
            gid = getattr(msg, "grouped_id", None)
            album = ""
            if gid:
                album = albums.setdefault(gid, chr(ord("A") + len(albums) % 26))
            text = (msg.message or "").replace("\n", " ")
            desc = info.original_name or ""
            if text:
                desc = f"{desc}  {text[:50]}" if desc else text[:50]
            table.add_row(
                str(msg.id), msg.date.astimezone().strftime("%Y-%m-%d %H:%M"),
                info.kind, format_size(info.size), album, esc(desc),
            )
        console.print(table)
        console.print(f"[dim]{len(rows)} 件。保存するには: tgdl get {ch.id} <投稿番号>[/]")

    _run(main)


@app.command(cls=ChatCommand)
def get(
    target: str = typer.Argument(..., help="チャット（ID・@ユーザー名・名前）またはメッセージのリンク"),
    ids: list[str] = typer.Argument(None, help="投稿番号（55 / 55,56 / 50-60）。リンクを指定したときは追加のリンク"),
    single: bool = typer.Option(False, "--single", help="アルバムでも指定した投稿だけ保存する"),
    force: bool = typer.Option(False, "--force", "-f", help="保存済みでももう一度保存する"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="保存先（設定より優先）"),
) -> None:
    """投稿を指定してメディアを保存する。アルバムは自動で全件保存する。"""
    ids = ids or []

    async def main(cfg: Config):
        async def body(client):
            results: list[Result] = []
            if is_link(target):
                for link in [target, *ids]:
                    ref = parse(link)
                    ref = type(ref)(ref.chat, ref.msg_id, ref.topic_id, ref.comment_id, ref.single or single)
                    ch, messages, missing = await resolve_ref(client, ref)
                    for m in missing:
                        console.print(f"[red]見つかりません[/] #{m}（削除されたか、閲覧できません）")
                    console.print(f"[bold]{esc(ch.title)}[/]: {len(messages)} 件")
                    results += await _download(client, cfg, ch, messages, kinds=None, root=out, force=force)
            else:
                msg_ids = _parse_ids(ids)
                if not msg_ids:
                    raise typer.BadParameter("投稿番号を指定してください（`tgdl list <チャット>` で確認できます）")
                ch = await resolve_chat(client, target)
                messages, missing = await fetch_messages(client, ch.entity, msg_ids, single=single)
                for m in missing:
                    console.print(f"[red]見つかりません[/] #{m}（削除されたか、閲覧できません）")
                console.print(f"[bold]{esc(ch.title)}[/]: {len(messages)} 件")
                results += await _download(client, cfg, ch, messages, kinds=None, root=out, force=force)
            return results

        _summary(await _with_client(cfg, body))

    _run(main)


@app.command(cls=ChatCommand)
def dump(
    chat: str = typer.Argument(..., help="チャットの ID・@ユーザー名・名前"),
    types: Optional[str] = typer.Option(None, "--type", "-t", help="種類（カンマ区切り。既定は設定の types）"),
    since: Optional[str] = typer.Option(None, "--since", help="この日以降（YYYY-MM-DD）"),
    until: Optional[str] = typer.Option(None, "--until", help="この日まで（YYYY-MM-DD）"),
    limit: Optional[int] = typer.Option(None, "--limit", "-n", help="最大件数（新しい順）"),
    search: Optional[str] = typer.Option(None, "--search", "-s", help="本文で検索"),
    topic: Optional[int] = typer.Option(None, "--topic", help="フォーラムのトピック番号"),
    force: bool = typer.Option(False, "--force", "-f", help="保存済みでももう一度保存する"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="保存先（設定より優先）"),
    yes: bool = typer.Option(False, "--yes", "-y", help="確認せずに始める"),
) -> None:
    """チャットのメディアをまとめて保存する。"""

    async def main(cfg: Config):
        kinds = _parse_kinds(types, cfg.types)

        async def body(client):
            ch = await resolve_chat(client, chat)
            messages = []
            total = 0
            with console.status("投稿を集めています…") as status:
                async for msg, info in iter_media(
                    client, ch.entity, kinds=kinds, since=_parse_date(since), until=_parse_date(until, end=True),
                    search=search, topic_id=topic, limit=limit,
                ):
                    messages.append(msg)
                    total += info.size or 0
                    status.update(f"投稿を集めています… {len(messages)} 件")
            if not messages:
                console.print("対象の投稿はありません。")
                return []
            messages.reverse()  # 古い順に保存する
            console.print(f"[bold]{esc(ch.title)}[/]: {len(messages)} 件（合計 約 {format_size(total)}、保存済みは飛ばします）")
            if not yes and not typer.confirm("保存を始めますか？", default=True):
                raise typer.Exit()
            return await _download(client, cfg, ch, messages, kinds=kinds, root=out, force=force)

        _summary(await _with_client(cfg, body))

    _run(main)


def main() -> None:
    app()

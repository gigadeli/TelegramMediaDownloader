"""GUI の起動とメインウィンドウ。"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPalette, QPixmap, QPainter, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMainWindow, QMessageBox, QSplitter, QStackedWidget, QWidget

from ..downloader import Result
from ..config import ConfigError
from . import theme as T
from .core import Core
from .media_view import MediaView
from .models import ChatItem, MediaItem
from .preview import Preview
from .queue_panel import QueuePanel
from .settings_dialog import SettingsDialog
from .setup_view import SetupView
from .sidebar import Sidebar
from .widgets import Mark, Toast, paint_mark, spawn


class GuiState:
    """お気に入り・最後に開いたチャット・ウィンドウの大きさを覚えておく。"""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value) -> None:
        self.data[key] = value
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


class Reporter:
    """Downloader からの通知を保存パネルに伝える。"""

    def __init__(self, win: "MainWindow", chat_id: int):
        self.win, self.chat_id = win, chat_id

    def _row(self, key):
        return self.win.queue.row((self.chat_id, key))

    def start(self, key, label, total):
        if row := self._row(key):
            row.start(total)
        self.win.media.set_dl_state((self.chat_id, key), "running")

    def progress(self, key, current, total):
        if row := self._row(key):
            row.progress(current, total)
        self.win.media.set_dl_state((self.chat_id, key), "running", frac=current / total if total else 0.0)

    def finish(self, key, result: Result):
        if row := self._row(key):
            row.finish(result)
        mkey = (self.chat_id, key)
        if result.path:
            self.win.media.mark_saved(mkey, str(result.path))
            self.win.preview.refresh_saved()
        elif result.status == "failed":
            self.win.media.set_dl_state(mkey, "failed", reason=result.reason)
        else:
            self.win.media.set_dl_state(mkey, None)
        self.win.queue.refresh_summary()

    def note(self, text):
        self.win.toast.show_text(text)


class MainWindow(QMainWindow):
    def __init__(self, core: Core):
        super().__init__()
        self.core = core
        self.state = GuiState(core.home / "gui.json")
        self.chats: list[ChatItem] = []
        self.me: ChatItem | None = None
        self._session = 0                          # ログインし直すたびに増やす（前の利用者の読み込みを捨てる）
        self._saving: set[asyncio.Task] = set()    # 保存の処理（ログアウトの前に終わるのを待つ）
        self.setWindowTitle("tgdl")
        self.setMinimumSize(1080, 680)
        geo = self.state.get("geometry")
        if geo:
            self.restoreGeometry(QByteArray.fromHex(geo.encode()))
        else:
            self.resize(1440, 900)

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        self.setup = SetupView(core)
        self.setup.logged_in.connect(lambda: spawn(self.enter_workspace(), self.toast_error))
        self.setup.reconnect.connect(lambda: spawn(self.boot(), self.toast_error))

        self.workspace = QWidget()
        self.workspace.setObjectName("Root")
        h = QHBoxLayout(self.workspace)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.sidebar = Sidebar()
        self.media = MediaView(core)
        self.queue = QueuePanel()
        # 中央と右の境目はドラッグで動かせる（右の幅は覚えておく）
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(5)
        self.split.addWidget(self.media)
        self.split.addWidget(self.queue)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.splitterMoved.connect(lambda *_: self._remember_queue_width())
        h.addWidget(self.sidebar)
        h.addWidget(self.split, 1)
        self._queue_width = int(self.state.get("queue_width", 0) or 0)

        self.splash = QWidget()
        self.splash.setObjectName("Root")
        sl = QHBoxLayout(self.splash)
        sl.addStretch(1)
        sl.addWidget(Mark(52))
        sl.addStretch(1)

        for w in (self.splash, self.setup, self.workspace):
            self.stack.addWidget(w)

        self.preview = Preview(self, core)
        self.toast = Toast(self)
        core.toast.connect(self.toast.show_text)

        self.sidebar.chat_selected.connect(self._open_chat)
        self.sidebar.favorite_toggled.connect(self._toggle_favorite)
        self.sidebar.settings_clicked.connect(self._open_settings)
        self.media.save_requested.connect(self.enqueue)
        self.media.preview_requested.connect(self.preview.show_item)
        self.media.error.connect(self.toast_error)
        self.preview.save_requested.connect(lambda it: self.enqueue(self.media.chat, [it], force=bool(it.saved_path)))
        self.preview.step.connect(self._preview_step)
        self.queue.open_root.connect(self._open_root)
        self.queue.retry_requested.connect(self._retry)

        # 表示方法などを覚えておく
        self.sidebar.set_collapsed(bool(self.state.get("sidebar_collapsed", False)), animate=False)
        self.sidebar.collapsed_changed.connect(lambda v: self.state.set("sidebar_collapsed", v))
        self.media.set_view_mode(self.state.get("media_view", "large"))
        self.media.view_mode_changed.connect(lambda m: self.state.set("media_view", m))
        self.queue.set_view(self.state.get("queue_view", "detail"))
        self.queue.set_filter(self.state.get("queue_filter", "all"))
        self.queue.view_changed.connect(self._remember_queue_view)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=lambda: self.sidebar.set_collapsed(not self.sidebar.collapsed))

    # ---------------------------------------------------------- 起動

    async def boot(self) -> None:
        self.stack.setCurrentWidget(self.splash)
        try:
            if not self.core.has_api():
                return self._show_setup(need_api=True)
            authorized = await self.core.connect()
        except ConfigError as e:
            self._show_setup(need_api=True)
            self.setup._fail(str(e))
            return
        except Exception as e:  # ロゴの画面のまま止まらないように、どんな失敗でも理由とやり直すボタンを出す
            return self._show_failure(e)
        if authorized:
            await self.enter_workspace()
        else:
            self._show_setup(need_api=False)

    def _show_setup(self, need_api: bool) -> None:
        self.stack.setCurrentWidget(self.setup)
        self.setup.start(need_api)

    def _show_failure(self, e: Exception) -> None:
        if not isinstance(e, OSError):
            traceback.print_exception(e)
        self.stack.setCurrentWidget(self.setup)
        self.setup.show_offline(e)

    async def enter_workspace(self) -> None:
        self.stack.setCurrentWidget(self.workspace)
        self.workspace.setFocus()  # ログイン画面から移ったフォーカスが、関係のないボタンに残らないように
        self.sidebar.set_loading("チャットを読み込んでいます…")
        session = self._session
        try:
            me = await self.core.me()
            chats = await self.core.chats()
        except Exception as e:
            if session == self._session:
                self._show_failure(e)
            return
        if session != self._session:  # 読み込んでいる間にログアウトした
            return
        self.me, self.chats = me, chats
        self.sidebar.set_me(me)
        favs = set(self.state.get(self._fav_key, []))
        for c in self.chats:
            c.favorite = c.id in favs
        self.sidebar.set_chats(self.chats)
        last = self.state.get("last_chat")
        if last:
            self.sidebar.select(last)
        spawn(self._load_avatars())

    @property
    def _fav_key(self) -> str:
        return "favorites" + self.core.account_key

    async def _load_avatars(self) -> None:
        async def one(chat: ChatItem):
            chat.avatar = await self.core.avatar(chat)
            if chat.avatar is not None:
                self.sidebar.refresh(chat)

        await asyncio.gather(*(one(c) for c in self.chats), return_exceptions=True)

    # ---------------------------------------------------------- 操作

    def _open_chat(self, chat: ChatItem) -> None:
        self.state.set("last_chat", chat.id)
        self.preview.close_preview()
        self.media.set_chat(chat)

    def _toggle_favorite(self, chat: ChatItem) -> None:
        chat.favorite = not chat.favorite
        self.state.set(self._fav_key, [c.id for c in self.chats if c.favorite])
        self.sidebar._refilter_keep()

    def _preview_step(self, delta: int) -> None:
        if self.preview.item is None:
            return
        nxt = self.media.neighbors(self.preview.item, delta)
        if nxt is not None:
            self.preview.show_item(nxt)
        elif delta > 0:
            self.media.load_more()

    def enqueue(self, chat: ChatItem | None, items: list[MediaItem], force: bool = False) -> None:
        if chat is None or not items:
            return
        # もう保存中・待機中のものは飛ばす（同じ投稿を 2 回同時に保存すると、前のほうが止められなくなり、
        # ファイルも「○○ (2)」と 2 つできてしまう）
        busy = [it for it in items if (row := self.queue.row((chat.id, it.msg_id))) is not None and row.active]
        if busy:
            items = [it for it in items if it not in busy]
            self.toast.show_text(f"{len(busy)} 件はすでに保存中・待機中のため飛ばしました。")
        if not items:
            return
        rows = []
        for it in items:
            row = self.queue.add((chat.id, it.msg_id), it, chat)
            row.force = force  # 再取得のときも同じ条件で保存する
            rows.append(row)
            self.media.set_dl_state(it.key, "waiting")
        task = spawn(self._download(chat, items, rows, force), self.toast_error)
        self._saving.add(task)
        task.add_done_callback(self._saving.discard)

    def _retry(self, rows) -> None:
        """失敗・中止した行をもう一度保存する。チャットごとにまとめて渡す。"""
        groups: dict[tuple[int, bool], tuple[ChatItem, list[MediaItem]]] = {}
        for r in rows:
            if not r.retryable:
                continue
            groups.setdefault((r.chat.id, r.force), (r.chat, []))[1].append(r.item)
        for (_, force), (chat, items) in groups.items():
            self.enqueue(chat, items, force=force)

    async def _download(self, chat: ChatItem, items: list[MediaItem], rows, force: bool) -> None:
        reporter = Reporter(self, chat.id)
        dl = self.core.downloader(reporter)
        dl.force = force
        info = self.core.chat_info(chat)
        # 1 件ずつタスクにして、行の × で個別に止められるようにする
        tasks = []
        for it, row in zip(items, rows):
            if row.cancel_requested:  # 始まる前に止められた
                reporter.finish(it.msg_id, Result(it.msg_id, "cancelled", reason="中止しました"))
                continue
            row.task = asyncio.ensure_future(dl.download_message(info, it.message))
            tasks.append(row.task)
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        results = [r for r in outcomes if isinstance(r, Result)]
        cancelled = len(items) - len(results)
        done = sum(r.status == "done" for r in results)
        failed = sum(r.status == "failed" for r in results)
        skipped = len(results) - done - failed
        parts = []
        if done:
            parts.append(f"{done} 件を保存しました")
        if skipped:
            parts.append(f"{skipped} 件は保存済みのため飛ばしました")
        if failed:
            parts.append(f"{failed} 件は保存できませんでした")
        if cancelled:
            parts.append(f"{cancelled} 件を中止しました")
        if parts:
            self.toast.show_text("。".join(parts) + "。")
        errors = [o for o in outcomes if isinstance(o, Exception) and not isinstance(o, asyncio.CancelledError)]
        if errors:
            raise errors[0]

    def _open_root(self) -> None:
        root = self.core.cfg.root if self.core.cfg else None
        if root:
            root.mkdir(parents=True, exist_ok=True)
            os.startfile(root) if os.name == "nt" else None

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.core.config_path, self.me.title if self.me else "", self)
        apply_dark_titlebar(dlg)

        def done(code: int) -> None:
            if code == SettingsDialog.LOGOUT:
                self._ask_logout()
            elif code:
                self.core.reload_config()
                self.toast.show_text("設定を保存しました。")

        dlg.finished.connect(done)
        dlg.open()

    def _ask_logout(self) -> None:
        """保存が残っていれば、中止してよいか確かめてからログアウトする。"""
        n = self.queue.active_count
        if not n:
            spawn(self._logout(), self.toast_error)
            return
        box = QMessageBox(self)
        box.setWindowTitle("ログアウト")
        box.setText(f"{n} 件を保存しています。ログアウトすると中止します。")
        yes = box.addButton("中止してログアウト", QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        apply_dark_titlebar(box)
        yes.clicked.connect(lambda: spawn(self._logout(), self.toast_error))
        box.finished.connect(box.deleteLater)
        box.open()

    async def _logout(self) -> None:
        self.preview.close_preview()
        self.stack.setCurrentWidget(self.splash)  # 処理中に新しく保存などをされないように
        self.queue.cancel_all()
        if self._saving:
            await asyncio.gather(*self._saving, return_exceptions=True)
        try:
            await self.core.log_out()
        except Exception as e:
            self.stack.setCurrentWidget(self.workspace)
            if not isinstance(e, OSError):
                raise
            self.toast_error("Telegram に接続できないため、ログアウトできませんでした。")
            return
        self._reset_workspace()
        await self.boot()
        if self.stack.currentWidget() is self.workspace:
            self.toast_error("ログアウトできませんでした。もう一度試してください。")

    def _reset_workspace(self) -> None:
        """前の利用者の内容を画面から消す。保存したファイルと履歴は残す。"""
        self._session += 1
        self.me, self.chats = None, []
        self.state.set("last_chat", None)
        self.sidebar.reset()
        self.media.reset()
        self.queue.reset()
        self.setup.reset()
        self.toast.hide()

    def toast_error(self, text: str) -> None:
        self.toast.show_text(text, 6000)

    # ---------------------------------------------------------- ウィンドウ

    def _remember_queue_width(self) -> None:
        self._queue_width = self.queue.width()
        self.state.set("queue_width", self._queue_width)

    def _remember_queue_view(self, view: str, flt: str) -> None:
        self.state.set("queue_view", view)
        self.state.set("queue_filter", flt)

    def _apply_queue_width(self) -> None:
        narrow = self.width() < 1300
        want = self._queue_width or (236 if narrow else 320)
        total = self.split.width()
        if total > 0:
            self.split.setSizes([max(1, total - want - self.split.handleWidth()), want])

    def showEvent(self, e):
        super().showEvent(e)
        self._apply_queue_width()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # 小さいウィンドウでは左の欄を細くして、中央のメディア一覧を広く残す
        narrow = self.width() < 1300
        self.sidebar.set_open_width(260 if narrow else 300)
        if not self._queue_width:  # まだ幅を動かしていなければ、ウィンドウに合わせる
            self._apply_queue_width()
        if self.preview.isVisible():
            self.preview.setGeometry(self.rect())

    def closeEvent(self, e):
        self.state.set("geometry", bytes(self.saveGeometry().toHex()).decode())
        super().closeEvent(e)


# ====================================================================== 起動

def apply_dark_titlebar(widget: QWidget) -> None:
    """Windows のタイトルバーを暗い色にする（Windows 11 では地の色に合わせる）。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        on = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
        col = QColor(T.BG)
        colorref = ctypes.c_uint(col.red() | (col.green() << 8) | (col.blue() << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(colorref), ctypes.sizeof(colorref))
    except Exception:
        pass


def _app_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint_mark(p, QRectF(0, 0, 64, 64))
    p.end()
    return QIcon(pm)


def _palette() -> QPalette:
    pal = QPalette()
    role = QPalette.ColorRole
    pal.setColor(role.Window, QColor(T.BG))
    pal.setColor(role.WindowText, QColor(T.TEXT))
    pal.setColor(role.Base, QColor(T.RAISED))
    pal.setColor(role.AlternateBase, QColor(T.SURFACE))
    pal.setColor(role.Text, QColor(T.TEXT))
    pal.setColor(role.Button, QColor(T.RAISED))
    pal.setColor(role.ButtonText, QColor(T.TEXT))
    pal.setColor(role.Highlight, QColor(T.ACCENT))
    pal.setColor(role.HighlightedText, QColor(T.ON_ACCENT))
    pal.setColor(role.PlaceholderText, QColor(T.MUTED))
    pal.setColor(role.ToolTipBase, QColor(T.RAISED))
    pal.setColor(role.ToolTipText, QColor(T.TEXT))
    pal.setColor(role.Link, QColor(T.ACCENT))
    return pal


def build_app(argv: list[str]) -> QApplication:
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("tgdl.gui")
        except Exception:
            pass
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("tgdl")
    app.setStyle("Fusion")
    T.init_fonts()
    app.setPalette(_palette())
    app.setFont(T.font(13))
    app.setStyleSheet(T.stylesheet())
    app.setWindowIcon(_app_icon())
    return app


def _log_to_file_if_windowless() -> None:
    """pythonw で起動すると出力先が無いので、エラーを %APPDATA%\\tgdl\\gui.log に残す。"""
    if sys.stderr is not None and sys.stdout is not None:
        return
    from ..config import app_dir

    path = app_dir() / "gui.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    log = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log


async def _demo_shot(win: MainWindow, app: QApplication, path: Path) -> None:
    """exe の動作確認用（デモ時のみ）: チャットを開いて画面を保存し、終了する。"""
    await asyncio.sleep(1.0)
    win.sidebar.select(-1001)
    await asyncio.sleep(2.5)
    win.grab().save(str(path))
    app.quit()


def main() -> None:
    _log_to_file_if_windowless()
    import qasync

    demo = "--demo" in sys.argv
    app = build_app(sys.argv)
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    if demo:
        from .demo import DemoCore
        core = DemoCore()
    else:
        core = Core()

    closing = asyncio.Event()
    app.aboutToQuit.connect(closing.set)
    with loop:
        win = MainWindow(core)
        win.show()
        apply_dark_titlebar(win)
        loop.create_task(win.boot())
        shot = os.environ.get("TGDL_DEMO_SHOT")
        if demo and shot:
            loop.create_task(_demo_shot(win, app, Path(shot)))
        loop.run_until_complete(closing.wait())
        loop.run_until_complete(core.close())


if __name__ == "__main__":
    main()

"""初回設定とログインの画面。"""

from __future__ import annotations

import sqlite3

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from ..config import ConfigError
from ..downloader import is_locked
from .core import Core, LoginError, PasswordNeeded
from .widgets import Mark, button, label, spawn

API_URL = "https://my.telegram.org"
OFFLINE = "Telegram に接続できません。インターネットにつながっているか確かめてから、もう一度試してください。"
LOCKED = "ログイン情報などのファイルが使用中です。tgdl をほかにも開いていれば閉じてから、もう一度試してください。"
FAILED = "始める途中で問題が起きました。もう一度試しても直らないときは、tgdl を開き直してください。"


def _field(placeholder: str, *, password: bool = False) -> QLineEdit:
    f = QLineEdit()
    f.setPlaceholderText(placeholder)
    f.setProperty("size", "large")
    if password:
        f.setEchoMode(QLineEdit.EchoMode.Password)
    return f


class _Page(QWidget):
    def __init__(self, heading: str, body: str, step: str = ""):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(10)
        if step:
            self.lay.addWidget(label(step, "faint"))
        self.heading = label(heading, "heading")
        self.lay.addWidget(self.heading)
        b = self.body = label(body, "muted", wrap=True)
        b.setOpenExternalLinks(True)
        b.setTextFormat(Qt.TextFormat.RichText)
        self.lay.addWidget(b)
        self.lay.addSpacing(6)


class SetupView(QWidget):
    logged_in = Signal()
    reconnect = Signal()

    def __init__(self, core: Core):
        super().__init__()
        self.core = core
        self.setObjectName("Root")

        col = QWidget()
        col.setFixedWidth(400)
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(Mark(44))
        v.addSpacing(22)
        v.addWidget(label("制限のあるグループでも、メディアを手元に保存できます", "title", wrap=True))
        v.addSpacing(8)
        v.addWidget(label("自分のアカウントでログインして、参加しているチャットの写真・動画・ファイルを元の画質のまま保存します。", "muted", wrap=True))
        v.addSpacing(32)

        self.stack = QStackedWidget()
        v.addWidget(self.stack)
        self.error = label("", "error", wrap=True)
        self.error.hide()

        # API
        p = _Page("API の情報",
                  f'1. <a href="{API_URL}">my.telegram.org</a> を開き、電話番号と Telegram に届くコードでログイン<br>'
                  "2.「API development tools」を開く<br>"
                  "3. App title と Short name に好きな英数字を入れて作成<br>"
                  "4. 表示された api_id と api_hash を下に入力<br><br>"
                  "この情報はこのパソコンの中だけに保存されます。", "手順 1 / 3")
        self.api_id = _field("数字")
        self.api_id.setAccessibleName("api_id")
        self.api_id.setValidator(QIntValidator(1, 2_000_000_000))
        self.api_hash = _field("32 文字の英数字", password=True)
        self.api_hash.setAccessibleName("api_hash")
        self.show_hash = QCheckBox("api_hash を表示")
        self.show_hash.toggled.connect(lambda on: self.api_hash.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        self.btn_api = button("次へ", "primary")
        p.lay.addWidget(label("api_id", "muted"))
        p.lay.addWidget(self.api_id)
        p.lay.addWidget(label("api_hash", "muted"))
        p.lay.addWidget(self.api_hash)
        p.lay.addWidget(self.show_hash)
        p.lay.addSpacing(8)
        p.lay.addWidget(self.btn_api)
        self.page_api = p

        # 電話番号
        p = _Page("電話番号", "Telegram に登録している電話番号を、国番号から入力してください。ログイン用のコードが Telegram に届きます。", "手順 2 / 3")
        self.phone = _field("+81 90 1234 5678")
        self.btn_phone = button("コードを送信", "primary")
        p.lay.addWidget(self.phone)
        p.lay.addSpacing(8)
        p.lay.addWidget(self.btn_phone)
        fix = button("API の情報を修正", "ghost")
        fix.clicked.connect(self._edit_api)
        p.lay.addWidget(fix, alignment=Qt.AlignmentFlag.AlignLeft)
        self.page_phone = p

        # コード
        p = _Page("ログインコード", "Telegram アプリに届いた 5 桁のコードを入力してください。2 段階認証を設定しているときは、続けてパスワードも入力します。", "手順 3 / 3")
        self.code = _field("12345")
        self.btn_code = button("ログイン", "primary")
        back = button("電話番号を入力し直す", "ghost")
        back.clicked.connect(lambda: self._go(self.page_phone))
        p.lay.addWidget(self.code)
        p.lay.addSpacing(8)
        p.lay.addWidget(self.btn_code)
        p.lay.addWidget(back, alignment=Qt.AlignmentFlag.AlignLeft)
        self.page_code = p

        # 2 段階認証
        p = _Page("2段階認証のパスワード", "このアカウントには 2 段階認証が設定されています。Telegram で決めたパスワードを入力すると、ログインが終わります。", "手順 3 / 3 の続き")
        self.password = _field("パスワード", password=True)
        self.btn_password = button("ログイン", "primary")
        p.lay.addWidget(self.password)
        p.lay.addSpacing(8)
        p.lay.addWidget(self.btn_password)
        back = button("電話番号からやり直す", "ghost")
        back.clicked.connect(lambda: self._go(self.page_phone))
        p.lay.addWidget(back, alignment=Qt.AlignmentFlag.AlignLeft)
        self.page_password = p

        # 接続できないとき
        p = _Page("接続できませんでした", OFFLINE)
        self.btn_reconnect = button("再接続", "primary")
        self.btn_reconnect.clicked.connect(self.reconnect)
        fix = button("API の情報を修正", "ghost")
        fix.clicked.connect(self._edit_api)
        p.lay.addWidget(self.btn_reconnect)
        p.lay.addWidget(fix, alignment=Qt.AlignmentFlag.AlignLeft)
        self.page_offline = p

        for page in (self.page_api, self.page_phone, self.page_code, self.page_password, self.page_offline):
            page.lay.addStretch(1)
            self.stack.addWidget(page)

        self.btn_api.clicked.connect(self._submit_api)
        self.api_hash.returnPressed.connect(self._submit_api)
        self.btn_phone.clicked.connect(self._submit_phone)
        self.phone.returnPressed.connect(self._submit_phone)
        self.btn_code.clicked.connect(self._submit_code)
        self.code.returnPressed.connect(self._submit_code)
        self.btn_password.clicked.connect(self._submit_password)
        self.password.returnPressed.connect(self._submit_password)

        outer = QHBoxLayout(self)
        outer.addStretch(1)
        wrap = QVBoxLayout()
        wrap.addStretch(2)
        wrap.addWidget(col)
        wrap.addStretch(3)
        outer.addLayout(wrap)
        outer.addStretch(1)

    # ---------------------------------------------------------- 表示

    def start(self, need_api: bool) -> None:
        if need_api:
            self._edit_api()
        else:
            self._go(self.page_phone)

    def reset(self) -> None:
        """入力した内容を消す（ログアウトしたとき）。"""
        for f in (self.phone, self.code, self.password, self.api_id, self.api_hash):
            f.clear()
        self.show_hash.setChecked(False)

    def show_offline(self, e: Exception) -> None:
        """始められなかった理由と、やり直すボタンを出す。"""
        if isinstance(e, sqlite3.OperationalError) or is_locked(e):
            heading, body, retry = "ファイルを開けませんでした", LOCKED, "もう一度試す"
        elif isinstance(e, OSError):
            heading, body, retry = "接続できませんでした", OFFLINE, "再接続"
        else:
            heading, body, retry = "始められませんでした", FAILED, "もう一度試す"
        self.page_offline.heading.setText(heading)
        self.page_offline.body.setText(body)
        self.btn_reconnect.setText(retry)
        self._go(self.page_offline)
        self.btn_reconnect.setFocus()
        if str(e):
            self._fail(f"詳細: {e}")

    def _edit_api(self) -> None:
        try:
            api_id, api_hash = self.core.api_values()
        except ConfigError:  # 設定ファイルが読めないときは空欄から
            api_id = api_hash = ""
        self.api_id.setText(api_id)
        self.api_hash.setText(api_hash)
        self.show_hash.setChecked(False)
        self._go(self.page_api)

    def _go(self, page: QWidget) -> None:
        self.error.hide()
        # エラー文は今のページのボタンのすぐ下に出す（最後の余白の手前に入れる）
        page.lay.insertWidget(page.lay.count() - 1, self.error)
        self.stack.setCurrentWidget(page)
        for f in page.findChildren(QLineEdit):
            f.setFocus()
            break

    def _fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _busy(self, btn, busy: bool, text: str) -> None:
        btn.setEnabled(not busy)
        btn.setText(text)

    # ---------------------------------------------------------- 送信

    def _submit_api(self) -> None:
        if not self.api_id.text() or not self.api_hash.text().strip():
            return self._fail("api_id と api_hash の両方を入力してください。")
        try:
            self.core.save_api(int(self.api_id.text()), self.api_hash.text().strip())
        except ConfigError as e:
            return self._fail(f"{e}\n\nこのファイルを直すか、別の名前に変えてから「次へ」を押してください。")
        except OSError as e:
            return self._fail(f"設定を保存できませんでした。もう一度試してください。（{e.strerror or e}）")
        spawn(self._connect_then_phone(), self._fail)

    async def _connect_then_phone(self):
        self._busy(self.btn_api, True, "接続しています…")
        try:
            if await self.core.connect():
                self.logged_in.emit()
            else:
                self._go(self.page_phone)
        except ConfigError as e:
            self._fail(str(e))
        except OSError as e:
            self.show_offline(e)
        finally:
            self._busy(self.btn_api, False, "次へ")

    def _submit_phone(self) -> None:
        if not self.phone.text().strip():
            return self._fail("電話番号を入力してください。")
        spawn(self._phone(), self._fail)

    async def _phone(self):
        self._busy(self.btn_phone, True, "送信しています…")
        try:
            if await self.core.connect():  # 切れていればつなぎ直す。もうログイン済みならそのまま進む
                self.logged_in.emit()
                return
            await self.core.send_code(self.phone.text())
            self.code.clear()
            self._go(self.page_code)
        except (LoginError, ConfigError) as e:
            self._fail(str(e))
        except OSError as e:
            self.show_offline(e)
        finally:
            self._busy(self.btn_phone, False, "コードを送信")

    def _submit_code(self) -> None:
        if not self.code.text().strip():
            return self._fail("コードを入力してください。")
        spawn(self._code(), self._fail)

    async def _code(self):
        self._busy(self.btn_code, True, "確認しています…")
        try:
            await self.core.sign_in_code(self.code.text())
            self.logged_in.emit()
        except PasswordNeeded:
            self._go(self.page_password)
        except LoginError as e:
            self._fail(str(e))
        except OSError:
            self._fail(OFFLINE)
        finally:
            self._busy(self.btn_code, False, "ログイン")

    def _submit_password(self) -> None:
        spawn(self._password(), self._fail)

    async def _password(self):
        self._busy(self.btn_password, True, "確認しています…")
        try:
            await self.core.sign_in_password(self.password.text())
            self.password.clear()
            self.logged_in.emit()
        except LoginError as e:
            self._fail(str(e))
        except OSError:
            self._fail(OFFLINE)
        finally:
            self._busy(self.btn_password, False, "ログイン")

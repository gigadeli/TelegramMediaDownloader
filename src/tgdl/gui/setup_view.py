"""初回設定とログインの画面。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from .core import Core, LoginError, PasswordNeeded
from .widgets import Mark, button, label, spawn

API_URL = "https://my.telegram.org"


def _field(placeholder: str, *, password: bool = False) -> QLineEdit:
    f = QLineEdit()
    f.setPlaceholderText(placeholder)
    f.setProperty("size", "large")
    if password:
        f.setEchoMode(QLineEdit.EchoMode.Password)
    return f


class _Page(QWidget):
    def __init__(self, heading: str, body: str):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(10)
        self.lay.addWidget(label(heading, "heading"))
        b = label(body, "muted", wrap=True)
        b.setOpenExternalLinks(True)
        b.setTextFormat(Qt.TextFormat.RichText)
        self.lay.addWidget(b)
        self.lay.addSpacing(6)


class SetupView(QWidget):
    logged_in = Signal()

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
        v.addSpacing(14)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        v.addWidget(self.error)

        # API
        p = _Page("API の情報",
                  f'<a href="{API_URL}">my.telegram.org</a> にログインし、API development tools で作成した '
                  "api_id と api_hash を入力してください。この情報はこのパソコンの中だけに保存されます。")
        self.api_id = _field("api_id（数字）")
        self.api_id.setValidator(QIntValidator(1, 2_000_000_000))
        self.api_hash = _field("api_hash")
        self.btn_api = button("次へ", "primary")
        p.lay.addWidget(self.api_id)
        p.lay.addWidget(self.api_hash)
        p.lay.addSpacing(8)
        p.lay.addWidget(self.btn_api)
        self.page_api = p

        # 電話番号
        p = _Page("電話番号", "Telegram に登録している電話番号を、国番号から入力してください。ログイン用のコードが Telegram に届きます。")
        self.phone = _field("+81 90 1234 5678")
        self.btn_phone = button("コードを送信", "primary")
        p.lay.addWidget(self.phone)
        p.lay.addSpacing(8)
        p.lay.addWidget(self.btn_phone)
        self.page_phone = p

        # コード
        p = _Page("ログインコード", "Telegram アプリに届いた 5 桁のコードを入力してください。")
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
        p = _Page("2段階認証のパスワード", "このアカウントには 2 段階認証が設定されています。")
        self.password = _field("パスワード", password=True)
        self.btn_password = button("ログイン", "primary")
        p.lay.addWidget(self.password)
        p.lay.addSpacing(8)
        p.lay.addWidget(self.btn_password)
        self.page_password = p

        for page in (self.page_api, self.page_phone, self.page_code, self.page_password):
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
        self._go(self.page_api if need_api else self.page_phone)

    def _go(self, page: QWidget) -> None:
        self.error.hide()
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
        self.core.save_api(int(self.api_id.text()), self.api_hash.text().strip())
        spawn(self._connect_then_phone(), self._fail)

    async def _connect_then_phone(self):
        self._busy(self.btn_api, True, "接続しています…")
        try:
            if await self.core.connect():
                self.logged_in.emit()
            else:
                self._go(self.page_phone)
        finally:
            self._busy(self.btn_api, False, "次へ")

    def _submit_phone(self) -> None:
        if not self.phone.text().strip():
            return self._fail("電話番号を入力してください。")
        spawn(self._phone(), self._fail)

    async def _phone(self):
        self._busy(self.btn_phone, True, "送信しています…")
        try:
            await self.core.send_code(self.phone.text())
            self.code.clear()
            self._go(self.page_code)
        except LoginError as e:
            self._fail(str(e))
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
        finally:
            self._busy(self.btn_password, False, "ログイン")

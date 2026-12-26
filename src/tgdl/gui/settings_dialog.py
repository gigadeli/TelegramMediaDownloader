"""設定ダイアログ。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import config as config_mod
from ..naming import TemplateError, validate_template
from .widgets import button, label


class SettingsDialog(QDialog):
    LOGOUT = 2

    def __init__(self, config_path: Path, account: str, parent=None):
        super().__init__(parent)
        self.config_path = config_path
        self.setWindowTitle("設定")
        self.setMinimumWidth(560)

        cfg = config_mod.load(config_path)

        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 24)
        v.setSpacing(18)
        v.addWidget(label("設定", "title"))

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(14)

        self.root = QLineEdit(str(cfg.root))
        pick = button("選ぶ")
        pick.clicked.connect(self._pick_root)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.root, 1)
        row.addWidget(pick)
        self.root_error = label("", "error", wrap=True)
        self.root_error.hide()
        self.root.textChanged.connect(self.root_error.hide)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        col.addLayout(row)
        col.addWidget(self.root_error)
        holder = QWidget()
        holder.setLayout(col)
        form.addRow(label("保存先", "muted"), holder)

        self.template = QLineEdit(cfg.template)
        tpl = QVBoxLayout()
        tpl.setContentsMargins(0, 0, 0, 0)
        tpl.setSpacing(6)
        tpl.addWidget(self.template)
        tpl.addWidget(label("{chat_title} {chat_id} {date} {msg_id} {filename} {kind} {ext} を使えます。/ でフォルダを分けます。", "faint", wrap=True))
        holder2 = QWidget()
        holder2.setLayout(tpl)
        form.addRow(label("ファイル名", "muted"), holder2)

        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, 10)
        self.concurrency.setValue(cfg.concurrency)
        self.concurrency.setFixedWidth(80)
        form.addRow(label("同時に保存する数", "muted"), self.concurrency)

        self.parallel = QSpinBox()
        self.parallel.setRange(1, 8)
        self.parallel.setValue(cfg.parallel)
        self.parallel.setFixedWidth(80)
        par = QHBoxLayout()
        par.setContentsMargins(0, 0, 0, 0)
        par.setSpacing(12)
        par.addWidget(self.parallel)
        par.addWidget(label("10MB 以上のファイルを分けて同時に取ります。1 で分けません。", "faint", wrap=True), 1)
        holder3 = QWidget()
        holder3.setLayout(par)
        form.addRow(label("大きなファイルの分割数", "muted"), holder3)

        self.skip_duplicates = QCheckBox("同じファイルを保存済みなら飛ばす")
        self.skip_duplicates.setChecked(cfg.skip_duplicates)
        dup = QVBoxLayout()
        dup.setContentsMargins(0, 0, 0, 0)
        dup.setSpacing(6)
        dup.addWidget(self.skip_duplicates)
        dup.addWidget(label("転送された投稿など、別のチャットで保存したファイルも対象です。", "faint", wrap=True))
        holder4 = QWidget()
        holder4.setLayout(dup)
        form.addRow(label("重複", "muted"), holder4)
        v.addLayout(form)

        self.error = label("", "error", wrap=True)
        self.error.hide()
        v.addWidget(self.error)

        acc = QHBoxLayout()
        acc.addWidget(label(f"ログイン中: {account}", "muted"))
        acc.addStretch(1)
        out = button("ログアウト", "danger")
        out.clicked.connect(lambda: self.done(self.LOGOUT))
        acc.addWidget(out)
        v.addSpacing(6)
        v.addLayout(acc)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = button("キャンセル", "ghost")
        cancel.clicked.connect(self.reject)
        save = button("保存", "primary")
        save.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(save)
        v.addLayout(btns)

    def _pick_root(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "保存先を選ぶ", self.root.text())
        if d:
            self.root.setText(d)

    def _save(self) -> None:
        try:
            validate_template(self.template.text())
        except TemplateError as e:
            self.error.setText(str(e))
            self.error.show()
            return
        self.error.hide()
        try:
            config_mod.check_root(self.root.text())
        except config_mod.ConfigError as e:
            self.root_error.setText(str(e))
            self.root_error.show()
            self.root.setFocus()
            return
        config_mod.update(
            self.config_path,
            download={
                "root": self.root.text().strip(),
                "template": self.template.text().strip(),
                "concurrency": self.concurrency.value(),
                "parallel": self.parallel.value(),
                "skip_duplicates": self.skip_duplicates.isChecked(),
            },
        )
        self.accept()

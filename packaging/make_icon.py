"""アプリのロゴ（gui.widgets.paint_mark）から Windows 用のアイコン tgdl.ico を作る。

使い方: python packaging/make_icon.py <出力先 .ico>
いくつもの大きさの PNG を 1 つの .ico にまとめる（Windows Vista 以降は PNG 入りの .ico を読める）。
"""

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from tgdl.gui.widgets import paint_mark  # noqa: E402

SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def render_png(size: int) -> bytes:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    # 小さいサイズでも輪郭がにじまないよう、少しだけ内側に描く
    pad = max(0.5, size * 0.02)
    paint_mark(p, QRectF(pad, pad, size - 2 * pad, size - 2 * pad))
    p.end()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def build_ico(path: Path) -> None:
    images = [(s, render_png(s)) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size  # 256 は 0 と書く決まり
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        blobs += png
        offset += len(png)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + entries + blobs)


if __name__ == "__main__":
    app = QGuiApplication(sys.argv[:1])
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/tgdl.ico")
    build_ico(out)
    print(f"icon: {out}")

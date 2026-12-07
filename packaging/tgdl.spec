# PyInstaller の設定。build_exe.bat から使う（プロジェクトのルートで実行する前提）。
# 出力: dist\tgdl\tgdl.exe（フォルダごと配布する。1 ファイル版より起動が速く、ウイルス対策ソフトに誤検知されにくい）

from pathlib import Path

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"

# 使っていない大きな Qt の部品は入れない（サイズを抑える）
EXCLUDES = [
    "tkinter",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQuick3D",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors",
    "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets", "PySide6.QtNetwork",
    "pytest",
]

a = Analysis(
    [str(ROOT / "packaging" / "tgdl_gui.py")],
    pathex=[str(SRC)],
    datas=[(str(SRC / "tgdl" / "config.example.toml"), "tgdl")],
    hiddenimports=["cryptg", "qasync"],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="tgdl",
    console=False,  # 黒い画面を出さない
    icon=str(ROOT / "build" / "tgdl.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
    upx=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="tgdl",
    upx=False,
)

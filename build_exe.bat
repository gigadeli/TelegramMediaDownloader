@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem tgdl.exe を作る。出来上がりは dist\tgdl\ フォルダ（中の tgdl.exe をダブルクリックで起動）。
rem 配布・移動するときは dist\tgdl フォルダごと扱う。

set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo Python の環境を作っています…
    python -m venv .venv
    if errorlevel 1 (
        echo Python が見つかりません。https://www.python.org から Python 3.11 以降を入れてください。
        pause
        exit /b 1
    )
)

echo [1/3] 必要なライブラリを入れています…
"%PY%" -m pip install --disable-pip-version-check -q -e ".[fast,build]"
if errorlevel 1 goto :fail

echo [2/3] アイコンを作っています…
"%PY%" packaging\make_icon.py build\tgdl.ico
if errorlevel 1 goto :fail

echo [3/3] exe を作っています。数分かかります…
"%PY%" -m PyInstaller packaging\tgdl.spec --noconfirm --clean --log-level WARN --distpath dist --workpath build\pyinstaller
if errorlevel 1 goto :fail

echo.
echo できました: %CD%\dist\tgdl\tgdl.exe
if /i not "%~1"=="--no-pause" pause
exit /b 0

:fail
echo.
echo 失敗しました。上のメッセージを確認してください。
if /i not "%~1"=="--no-pause" pause
exit /b 1

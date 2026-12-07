@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem tgdl を画面（GUI）で起動する。初回は Python の仮想環境と必要なライブラリを用意する。
rem   tgdl-gui.bat          … 起動
rem   tgdl-gui.bat --demo   … Telegram に接続せず、見た目だけ確かめる

set "PY=.venv\Scripts\python.exe"
set "PYW=.venv\Scripts\pythonw.exe"

if not exist "%PY%" (
    echo 初回のセットアップをしています。数分かかります…
    python -m venv .venv
    if errorlevel 1 (
        echo.
        echo Python が見つかりません。https://www.python.org から Python 3.11 以降を入れてください。
        pause
        exit /b 1
    )
)

"%PY%" -c "import tgdl.gui.app, qasync, tomli_w" 2>nul
if errorlevel 1 (
    echo 必要なライブラリを入れています…
    "%PY%" -m pip install --disable-pip-version-check -q -e ".[fast]"
    if errorlevel 1 (
        echo.
        echo インストールに失敗しました。上のメッセージを確認してください。
        pause
        exit /b 1
    )
)

rem pythonw で起動するので、黒い画面は残らない
start "" "%PYW%" -m tgdl.gui.app %*

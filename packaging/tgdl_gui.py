"""exe の入口。PyInstaller はこのファイルから tgdl.exe を作る。"""

from tgdl.gui.app import main

if __name__ == "__main__":
    main()

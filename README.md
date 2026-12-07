# tgdl — Telegram メディアダウンロード補助ツール

自分が参加しているチャットのメディアを、**コピー・転送が制限されたグループでも**元のファイルのまま保存するツールです。
自分のアカウントでログインして Telegram の API から直接ダウンロードします。設計は [DESIGN.md](DESIGN.md) を参照してください。

> 個人の保存用に使ってください。保存したメディアの再配布はしないでください。
> 短時間に大量に取得すると、アカウントが制限されることがあります。

## セットアップ

```powershell
cd F:\Document\Python\telegram_download
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[fast]"
```

1. `tgdl init` で設定ファイルを作る（`%APPDATA%\tgdl\config.toml`）
2. https://my.telegram.org → **API development tools** で `api_id` と `api_hash` を取得し、設定ファイルの `[telegram]` に書く
3. `tgdl login` で電話番号・ログインコード（・2段階認証のパスワード）を入力

ログイン情報は `%APPDATA%\tgdl\tgdl.session` に保存されます。**このファイルがあればアカウントを操作できるので、他人に渡さないでください。**

## exe を作る

`build_exe.bat` をダブルクリックすると、`dist\tgdl\tgdl.exe` ができます（数分かかります）。
`dist\tgdl` フォルダの中身がそろって動くので、移動するときは **フォルダごと** 移してください。

## 画面で使う（GUI）

`dist\tgdl\tgdl.exe`、または `tgdl-gui.bat` をダブルクリックします。

10MB 以上のファイルは、分けて同時にダウンロードするので速く保存できます。分割数は ⚙ の設定「大きなファイルの分割数」で変えられます（1〜8、既定 4）。

初回は画面の案内に沿って api_id / api_hash を入力し、電話番号とコードでログインします。

- 左: 参加しているチャット。鍵の印は保存制限あり。★ でお気に入りを上に固定
- 中央: メディアのサムネイル一覧。ダブルクリックで拡大（← → で前後へ、Esc で閉じる）
  - 選び方: クリックで 1 件ずつ／**ドラッグでまとめて**（選んだタイルから始めると外せる。上下の端に寄せると自動でスクロール）／**Shift+クリック**で前にクリックした所からここまで／Ctrl+A ですべて／Esc で解除
  - 右クリック →「○月○日の投稿をすべて選択」「アルバムをすべて選択」「ここから上（下）をすべて選択」「これだけ保存」
  - 種類（写真・動画・GIF・ファイル・音声）、本文の検索、日付で絞り込めます
- 右: 保存の進み具合。保存が終わった行をクリックすると、エクスプローラーでファイルが開きます
- 左下の歯車: 保存先・ファイル名・同時に保存する数の設定、ログアウト

Telegram に接続せずに見た目だけ確かめるには `tgdl-gui --demo`。

## コマンドで使う

```powershell
# 保存制限のあるグループ・チャンネルを一覧
tgdl chats --protected

# チャット内のメディア付き投稿を一覧（新しい順）
tgdl list "グループ名" -n 50
tgdl list -1001234567890 --since 2026-12-01 --type photo,video
tgdl list "グループ名" --search キーワード

# 投稿番号を指定して保存（アルバムは自動で全件）
tgdl get "グループ名" 1234
tgdl get -1001234567890 1234,1240 1300-1310
tgdl get "グループ名" 1234 --single      # アルバムでも1件だけ

# リンクがある場合はリンクでも指定できる
tgdl get https://t.me/c/1234567890/1234

# まとめて保存（保存済みは飛ばす）
tgdl dump "グループ名" --type photo,video --since 2026-01-01
```

チャットは **ID・@ユーザー名・名前（部分一致）** のどれでも指定できます。名前が複数のチャットに一致したときは候補が表示されるので、ID で指定し直してください。

| オプション | 意味 |
|---|---|
| `--type` | photo / video / document / audio / voice / animation / sticker / video_note / all |
| `--since` / `--until` | 日付（YYYY-MM-DD、両端を含む） |
| `--force` | 保存済みでももう一度保存する |
| `--out` | 保存先フォルダ（設定より優先） |
| `--config` | 別の設定ファイルを使う（`tgdl --config path\to\config.toml list ...`） |

保存先とファイル名は設定ファイルの `root` と `template` で変えられます。

## 開発

```powershell
pip install -e ".[dev,fast]"
pytest
```

# NightyGo

[English](README.md) | 繁體中文

使用 PySide6 開發的圍棋對局、棋譜編輯與 AI 覆盤工作室。支援 SGF 變化樹、棋譜標記、在地棋譜庫、KataGo 即時分析和整盤覆盤；介面可切換深色／暖白主題，也提供 Qt Quick 棋盤工作區。

[開啟網頁版](https://ccs96307.github.io/NightyGo/) 或閱讀[網頁版說明](web/README.zh-TW.md)。KataGo 直接在裝置上執行，安裝的模型保存在瀏覽器。

## 開發與啟動

本專案使用 uv 管理 PySide6 環境。在專案目錄執行：

```bash
uv sync --locked
uv run --locked python -m nightygo
```

程式會以時間、嚴重程度與模組名稱輸出標準 log。啟動前設定
`NIGHTYGO_LOG_LEVEL=DEBUG` 可顯示診斷細節。

## 桌面與網頁版

[操作對照、前八名候選手實測與平台差異](docs/desktop-parity.zh-TW.md)

桌面版使用原生 KataGo；可在 AI Studio 匯入或匯出與網頁版相容的 JSON 搜尋設定。
啟動時可預載上次的模型。即時分析會持續加深、跟隨落子，AI 落子與整盤覆盤則依設定限制每個局面的搜尋。
可將完整 SGF 棋譜集存入棋譜庫或建立郵件草稿。Ctrl+Alt+Z 可復原分支編輯。

## 功能

- 支援 9、13、19 路棋盤，可設定貼目、棋規與開局讓子。
- 落子前顯示半透明棋子預覽，並可選擇五組圍棋落子錄音、三種貓叫或靜音。
- 可切換經典木紋、星空或夜空棋盤，以及傳統、星空或月岩棋子材質。
- 悔棋，並點選棋譜樹中的節點跳至局面或瀏覽變化分支。
- 匯入與匯出 SGF 棋譜集，保留註解與其他變化線。
- 編輯棋局資訊、棋步註解、主線／分支和棋盤上的三角形、方形、圓形、叉號、標籤、線與箭頭。
- 搜尋近期棋譜的棋手、賽事、結果和自訂標籤；未儲存棋局會提示並自動建立復原快照。
- 在「Settings → AI Studio」一併設定 KataGo 引擎與模型；依可用 RAM／NVIDIA VRAM 推薦模型級別，並可下載模型及在 64 位元 Linux／Windows 安裝相容的官方 OpenCL 引擎。
- 點棋盤或清單上的 KataGo 候選著，逐手預覽後續變化。整盤覆盤可點選勝率曲線跳手。規則領地與死活疊圖可分別切換。
- 於「View → QML workspace preview」試用 Qt Quick 棋盤；「Settings → Preferences」可選 Mimi 橘白、深色或暖白主題、字級與動態效果強度（關閉／細緻／完整）。落子、提子、預覽和棋譜樹導覽都有短促且克制的轉場。

使用「File → Open SGF」開啟棋譜，使用「File → Save SGF」儲存。
AI 設定集中在 AI Studio。選擇模型後按「一鍵設定 AI」，即可在同一流程安裝官方引擎、下載並設為目前模型；也可在引擎區選擇既有執行檔並調整進階啟動參數。模型與自動安裝的引擎會存放於應用程式資料目錄。自動安裝目前支援 64 位元 Linux／Windows 的官方 OpenCL 套件；其他系統可指定既有 KataGo 執行檔。記憶體建議依可用 RAM／VRAM 和模型架構估算，實際需求也會受引擎後端和搜尋快取影響。Preferences 的字級、主題、動態效果、音效與材質會即時預覽；按「確定」才儲存，按「取消」會還原原設定。
可使用頂端工具列的語言選單，在 English、繁體中文、简体中文、日本語與 한국어 之間切換；選擇會自動記住。

## 發布與版本同步

在已更新且沒有追蹤檔變更的 `main` 上執行 `bash scripts/prepare-release.sh v0.2.1`
（以下一版為例）。工具會同步 Python 套件、uv 鎖檔和兩端版本，只提交版本檔並建立本機註解標籤。
確認後執行工具印出的原子推送指令，一次推送 main 和標籤；不會移動既有標籤。
桌面 CI 依 `v主版.次版.修訂版` 標籤打包，並檢查各平台的版本資訊。
Pages 會檢查 main 內已提交的版本；先用工具準備標籤，才能讓原始碼、網站和發布檔同步。
單獨推標籤不會回寫原始碼。無視窗查詢：

```bash
python3 scripts/release_version.py
uv run --locked python -m nightygo --version
```

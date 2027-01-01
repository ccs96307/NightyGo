# WebGPU 優化前後：先核對結果，再看速度

用同一台電腦、同一版 Chrome、同一顆實體 GPU，分別建置兩個版本的 [網頁引擎](../scripts/build-web-engine.sh)。將兩份建置好的 `web/` 各用一個本機 HTTP 服務提供，例如優化前用 8000、優化後用 8001。兩個版本都用**同一份** [量測程式](../scripts/browser-tests/candidate-ranks.mjs)，不要並行搶 GPU。下例在專案根目錄用 Bash 執行，每次從全新的搜尋樹開始，Chrome 不開視窗。

```bash
set -e
npm ci --prefix scripts/browser-tests --ignore-scripts --no-audit --no-fund
model="$HOME/Downloads/kata1-tf3-b11c768-s12502M-d6619M.bin.gz"
sgf=scripts/browser-tests/fixtures/candidate-comparison-katrain.sgf
capture() {
  node scripts/browser-tests/candidate-ranks.mjs --url "http://127.0.0.1:$1/" \
    --sgf "$sgf" --model "$model" --visits 1024 > "$2.json"
}
for i in 1 2 3; do
  capture 8000 "before$i"
  capture 8001 "after$i"
done
```

有了 JSON 就能離線重算，不需要 GPU 或 Playwright。各一份時只留一組 `--before`、`--after`。預設輸出 Markdown，加 `--json` 取得未四捨五入的結果和兩組引擎雜湊。

```bash
node scripts/browser-tests/webgpu-ab.mjs \
  --before before1.json --before before2.json --before before3.json \
  --after after1.json --after after2.json --after after3.json
```

- 每筆都核對 SGF 與模型 SHA-256、模型版本、規則、貼目、輪次、要求與實際根節點訪問數、Chrome 版本與瀏覽器回報的 GPU 欄位。瀏覽器可能隱藏裝置識別碼，仍需自行固定實體硬體。每組內的 worker、JS、WASM 雜湊和載入設定須一致；跨組則允許更換建置與批次上限。
- **不用平均誤差放行。** 每筆原始白方推論、根節點與前八手的排名、座標、訪問數、勝率、目差、完整 PV 必須與第一筆完全相同。缺少資料、輸入不相符或任何一手有差，程式以狀態碼 1 結束，不發出速度報告。
- 各欄獨立取中位數。完整搜尋不含載入及取得原始推論的時間；倍率是前後搜尋時間中位數之比。時間縮短或每秒訪問數上升為正改善率。首手與八手計時是引擎首次回報的延遲，不是畫面繪製時間。
- 通過只代表這些輸入在量測精度內沒有回歸，不能推論其他棋局或棋力。若要比較不同後端，另用 [KaTrain 比對流程](katrain-candidate-parity.zh-TW.md)，不要把桌面、CPU 或舊版獨立探測結果混入 WebGPU A/B。

## 同一棵樹的雙葉測試

`node scripts/browser-tests/tree-pair.mjs --url http://127.0.0.1:8001/ --model "$model" --visits 64`

這個測試需要實體 WebGPU，分別建立關閉及開啟預取的全新 Worker。每次只多跑一個訪問，逐字比對完整的引擎 JSON（含所有候選、變化圖、361 個領地值），涵蓋 SGF、接續第一推薦手、改日本規則、回到空盤。兩邊都要繼承同樣的子樹，換規則後則不得繼承。沒有真正用到第二列的測試不會通過。

## 逐訪問回歸與實際操作

以下指令均使用無頭 Chrome。矩陣需要支援 8 列的實體 GPU，會啟動多個獨立的 Worker，請勿與計時測試並行。

```bash
url=http://127.0.0.1:8001/
node scripts/browser-tests/tree-sgf.test.mjs
node scripts/browser-tests/tree-matrix.mjs --url "$url" --model "$model" --visits 24 > matrix.json
node scripts/browser-tests/live-territory.mjs "$model" "$url" --webgpu
node scripts/browser-tests/device-loss.mjs "$model" "$url" --webgpu
```

- 六份自製 9、13、19 路 SGF 涵蓋中盤、收官、劫、死活、讓子及不同規則。對每個局面分別執行單列、B2、B4、B8 與自動模式。四種模式各與單列比對 24 次完整快照，共 576 次比較。另用雙葉測試檢查跨局面、繼承及規則改變。
- 主搜尋才可擴展節點、消耗亂數、提交訪問。預測路徑有私用的選點排除與虛擬損失，推測錯的列不會進入主樹。每一種批次寬度首次使用時，逐列和單列比對政策、價值、目差、領地的浮點位元；有異即退回單列。日後僅在完整輸入張量與選項相同時取用，每筆僅一次，換局面清空。首次驗證不能證明其他局面或驅動必然一致。
- `treePrefetch` 記錄 GPU 提交（pairs、quads、octets）、預取查詢與命中（lookups、hits）、待用、捨棄及首次驗證。效能面板的命中率是最近取樣內 hits / lookups，不是整棵樹的 NNCache 命中率。每秒訪問數只計根節點新增的真實訪問；延遲是每次神經網路呼叫的牆鐘時間，含讀回，不是 GPU 單一 shader 的時間。
- 批次是上限，並非要求補齊。裝置提示、模型尺寸、記憶體及派工限制皆須通過，接著按有效訪問成本升降。CPU、軟體轉譯與低資源環境不開啟推測。FP32 32 維注意力在適用形狀上讓兩個查詢共用鍵，依序計算 softmax，分數暫存最多每列 8 MiB；其他形狀走原核心。
- 即時測試在使用者連下兩手後等待正確輪次、非歷史預覽的候選列。這是 DOM 觀測時間，並非螢幕亮起時間。另模擬舊工作結束訊息遺失、快速悔棋與重做、PV 切換和 GPU 裝置遺失。

## 桌面對照

`uv run --locked python scripts/check-desktop-parity.py --engine "$KATAGO" --model "$model" > desktop.json`

`node scripts/browser-tests/candidate-report.mjs --native desktop.json --web after1.json --exact-rank --min-overlap 8`

桌面 JSON 的 `timing.totalMs` 與 `timing.vps` 量測離屏 Qt 送出搜尋至收到結果的時間。固定 FP32、單搜尋執行緒、固定種子與 1,024 次訪問，適合對照候選值。一般桌面自動多執行緒可能有額外在途訪問和不同順序，必須另列，不拿它當精準回歸基準。

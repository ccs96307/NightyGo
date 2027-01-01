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

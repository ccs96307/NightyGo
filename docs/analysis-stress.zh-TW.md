# 320 手棋譜與持續分析壓力測試

[壓測程式](../scripts/stress_analysis.py)在 Linux 上測兩個用戶端反覆停止、換手、恢復分析時，結果是否更新、停止是否變慢、記憶體是否持續增長。它用真實 KataGo，不以固定次數決定停止時間，所以**不要用這份報告比較 WebGPU 速度或候選點準確度**。固定搜尋次數的對照請看[候選手比對](katrain-candidate-parity.zh-TW.md)。

[測試棋譜](../scripts/browser-tests/fixtures/stress-320.sgf)為合成的 19 路 Chinese-OGS 棋局，貼 6.5 目，共 320 次合法落子、15 顆提子、無虛手。測試載入整份棋譜，在第 320 手（輪黑）和第 319 手（輪白）間交替悔棋與重做。每輪等候候選手和領地就緒，再持續分析至少 7 秒，確認搜尋次數確實增加，停止後量測記憶體。不重新啟動程式或模型。

- **網頁：**本機臨時連接埠、隔離的無介面 Chrome、關閉 GPU 與聲音，確認實際使用 WASM CPU。從網頁匯入 SGF 和模型，驗證輪到的一方、候選手、領地開關與分析按鈕狀態。
- **桌面：**Qt offscreen，不顯示視窗，僅替換音效裝置。實際載入棋譜並用 GTP 子行程分析，驗證目前局面、候選手和 361 個有限的領地值。原生引擎需自行指定；以下用 Eigen CPU、單搜尋執行緒，無須 GPU。

## 重現

從專案根目錄執行。需 Linux 的 `/proc`、uv、Node.js、npm、Google Chrome，另需 Git、CMake、C++ 編譯器、Eigen 3 和 zlib 開發檔才能建置原生引擎。已有該版引擎與 B6 模型可略過建置。

```bash
uv sync --locked
npm ci --prefix scripts/browser-tests --ignore-scripts --no-audit --no-fund
work=$(mktemp -d)
git clone --filter=blob:none --no-checkout https://github.com/saigo-online/katago-webgpu.git "$work/kata"
git -C "$work/kata" checkout --detach d5ad1c0423dba989c60a2f06b1848e7eec2b5941
cmake -S "$work/kata/cpp" -B "$work/build" -DCMAKE_BUILD_TYPE=Release \
  -DUSE_BACKEND=EIGEN -DNO_GIT_REVISION=1 -DUSE_AVX2=ON
cmake --build "$work/build" -j2
model="$work/kata/cpp/tests/models/g170-b6c96-s175395328-d26788732.bin.gz"
engine="$work/build/katago"
echo "f5d32604e3675c480c7c8f6aa579a1ea857135628a0afccc8fa56330fbacd38d  $model" | sha256sum -c -
uv run --locked python scripts/stress_analysis.py --model "$model" --engine "$engine" > stress.json
```

不支援 AVX2 的 CPU 改用 `-DUSE_AVX2=OFF`。預設依序執行網頁與桌面各至少 180 秒，不含模型載入，並完成當前一輪。可用 `--target web`（無需引擎）、`--target desktop` 單獨測試。以 `--seconds 1800` 延長至半小時。快速檢查只需兩輪，**不判斷長期趨勢**：

```bash
uv run --locked python scripts/stress_analysis.py --model "$model" --engine "$engine" --seconds 2 --hold 0.5
uv run --locked python -m unittest discover -s tests -p test_stress_analysis.py -v
```

## 讀取報告

標準輸出為 JSON，含棋譜和模型的 SHA-256、後端、原始樣本、時限和檢查結果。每輪從啟動分析到畫面首次符合條件記為 `first_ms`，從要求停止到恢復待命記為 `stop_ms`。載入失敗、錯誤局面、無法加深搜尋、超時或超出下列門檻都會傳回非零結束碼。

| 預設門檻 | 失敗條件 |
|---|---|
| `--max-stop-ms 5000` | 任一次停止超過 5 秒 |
| `--max-growth-mib 128` | 後段 RSS 中位數比前段增加超過 128 MiB |
| `--max-first-growth-ms 1000` | 後段首筆結果中位數比前段慢逾 1 秒 |

後兩項至少需要 10 輪。排除最初兩輪，取前後等量的完整黑白配對，避免局面比例不同造成誤差。`rss_mib_per_min` 是中位數差除以兩段取樣時間的中位數差，不是外推的洩漏速率。

桌面 RSS 加總 UI 與引擎；網頁加總該測試 Chrome 的 renderer，不含瀏覽器主程序。共用記憶體可能重複計入。峰值僅指停止後的採樣點，不代表分析期間最高用量。`wasm_capacity_mib` 是 WASM 線性記憶體容量，**不是**仍在使用的物件大小。若趨勢向上，先延長測試並分辨快取暖機、分配器留存與真實洩漏；通過短期門檻不代表沒有洩漏。

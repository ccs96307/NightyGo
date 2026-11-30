# KaTrain 與 NightyGo 的前八候選手

在同一個 19 路局面，第 21 手後輪白，貼 6.5 目。使用高強度模型 `kata1-tf3-b11c768-s12502M-d6619M.bin.gz`，雙方從空搜尋樹開始，搜尋到根節點恰好 1,024 次。參考端是 KaTrain 1.20 隨附的 KataGo 1.18.1 OpenCL。網頁端是 Chrome 的 WebGPU，使用 NVIDIA GeForce RTX 5070 Ti Laptop GPU。[比對棋譜](../scripts/browser-tests/fixtures/candidate-comparison-katrain.sgf) · [KaTrain 查詢](../scripts/browser-tests/fixtures/katrain-b11-query.json) · [原生數據](../scripts/browser-tests/fixtures/katrain-b11-1024.json) · [WebGPU 數據](../scripts/browser-tests/fixtures/webgpu-b11-1024.json)

| 排名 | 候選手 | KaTrain 白勝率 | NightyGo 白勝率 | KaTrain 白方目差 | NightyGo 白方目差 | 子節點訪問次數（KaTrain／NightyGo） |
|---:|:---:|---:|---:|---:|---:|---:|
| 1 | S5  | 17.917% | 17.917% | −2.090 | −2.090 | 647／647 |
| 2 | N4  | 15.953% | 15.953% | −2.562 | −2.562 | 75／75 |
| 3 | O2  | 17.193% | 17.185% | −2.337 | −2.338 | 151／152 |
| 4 | M3  | 14.894% | 14.894% | −2.602 | −2.602 | 57／57 |
| 5 | S3  | 15.147% | 15.374% | −2.826 | −2.798 | 31／30 |
| 6 | Q4  | 6.025%  | 6.025%  | −6.253 | −6.253 | 8／8 |
| 7 | Q15 | 17.171% | 17.171% | −2.335 | −2.335 | 47／47 |
| 8 | M2  | 13.629% | 13.629% | −3.119 | −3.119 | 5／5 |

負目差表示白方落後。排序取自 KataGo 的 `moveInfos.order`。KaTrain 的查詢以黑方回報，表格統一換算為白方。整組最大差距在 S3，白勝率差 0.227 個百分點，目差 0.029 目。兩個後端在 O2、S3 的搜尋分配恰好差一次，其他六手的訪問數相同。[KaTrain 的候選手排序](https://github.com/sanderland/katrain/blob/f4981cf905cece90085ce4e3967415d0c16d525f/katrain/core/game_node.py#L417-L450)

## 修正前的差異

舊版在相同局面的主搜尋跑到 1,024 次，另外對八個候選手各做 32 次獨立搜尋。主搜尋提供排名，獨立搜尋提供勝率及目差。舊版把 S3 列第三、O2 列第五，並用 Q16 取代原生引擎第七名的 Q15。兩邊共有的七手中，N4 的白勝率相差 5.50 個百分點，S3 的白方目差相差 0.88 目。

新版持續加深同一棵 KataGo 搜尋樹，用一次分析快照更新排名、勝率、目差、訪問次數與變化。網頁每輪的搜尋預算由整棵樹共享。

## 如何重現

1. 兩端使用頁首連結的同一份 SGF。其 SHA-256 是 `01ec052228535f3e0c45699e50d92e8940f31f69d2957c65f9afd1080bc8076e`。這份棋譜把 Chinese-OGS 的七個規則欄位寫進 `RU`。原始棋譜使用 `RU[Chinese-OGS]`，KaTrain 1.20 遇到這個別名會送出日本規則。實測只改這項條件，S5 的白勝率就從 17.917% 變為 28.141%。[原始棋譜](../scripts/browser-tests/fixtures/candidate-comparison.sgf) · [KaTrain 的規則解析](https://github.com/sanderland/katrain/blob/f4981cf905cece90085ce4e3967415d0c16d525f/katrain/core/engine.py#L64-L72)
2. 確認兩端模型 SHA-256 都是 `cfe9842343f43ca2317301c7f53262fbae8f5309bc909576c45d1321a12b7c33`。原生端載入 KaTrain 的 `analysis_config.cfg`，設定 `numAnalysisThreads=1,numSearchThreads=1,nnMaxBatchSize=1,nnRandomize=false,nnForcedSymmetry=0,rootNumSymmetriesToSample=1,forDeterministicTesting=true,openclUseFP16=false`。查詢保留 KaTrain 的 `wideRootNoise=0.04`，不限制搜尋秒數。一般互動模式開啟隨機對稱或多執行緒時，同機第二次搜尋也可能有不同順序。
   若要在 KaTrain 隨附引擎重播原始查詢，將下列路徑換成本機檔案位置。引擎的分析協定每行讀取一筆 JSON。

   ```bash
   jq -c . scripts/browser-tests/fixtures/katrain-b11-query.json | \
     /path/to/katago analysis -model /path/to/kata1-tf3-b11c768-s12502M-d6619M.bin.gz \
       -config /path/to/katrain/KataGo/analysis_config.cfg \
       -override-config 'numAnalysisThreads=1,numSearchThreads=1,nnMaxBatchSize=1,nnRandomize=false,nnForcedSymmetry=0,rootNumSymmetriesToSample=1,forDeterministicTesting=true,openclUseFP16=false'
   ```

3. 網頁端可用下列指令對正式站取樣。它會檢查實際載入的模型雜湊、使用硬體 WebGPU、核對棋譜與實際訪問次數，並列出兩份前八名聯集中的每一手。

```bash
npm ci --prefix scripts/browser-tests
node scripts/browser-tests/candidate-ranks.mjs \
  --url https://ccs96307.github.io/NightyGo/ \
  --sgf scripts/browser-tests/fixtures/candidate-comparison-katrain.sgf \
  --model /path/to/kata1-tf3-b11c768-s12502M-d6619M.bin.gz \
  --visits 1024 > web-1024.json
node scripts/browser-tests/candidate-report.mjs \
  --native scripts/browser-tests/fixtures/katrain-b11-1024.json --web web-1024.json
```

Pages 工作流程另用小型 B6 模型跑同局面的 128 次搜尋。部署前須通過完整八手順序比對，每手勝率誤差上限為 0.05 個百分點，目差上限為 0.03 目。

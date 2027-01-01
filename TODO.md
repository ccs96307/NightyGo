# NightyGo TODO

## [ ] 網路棋譜：最新完局清單與一鍵分析

**暫不開放線上入口。** 網頁只在本機有已儲存的棋譜時顯示「本機棋譜」，可搜尋、編輯標籤及刪除副本。這些操作不會向外傳送任何棋譜。上方的「開啟 SGF」可以讀取使用者自己的檔案。

### 來源調查

- [OGS 討論：以已知 ID 下載單局](https://forums.online-go.com/t/how-to-scrape-my-games/21071/6) 與 [取得全部棋局清單](https://forums.online-go.com/t/get-v1-games-responds-404/23289) 是不同介面。以 GitHub Pages 的 Origin 實測下方公開清單請求，HTTP 404，並非單純缺少跨來源回應標頭。已知棋局 ID 的下載方式不等於有可用的最新清單。不可逐號掃描取代清單。
- [Joe’s Go Database](https://www.pjreddie.com/projects/jgdb/) 提供靜態壓縮資料集，經過處理並刪除大部分中繼資料，無法用它可靠列出今天的賽事。
- [GoGoD 的發行方式與更新說明](https://gogodonline.co.uk/) 為付費購買特定版次的 SGF 合集，不是供 GitHub Pages 即時取用的公開更新服務。

重驗清單端點（不傳 Cookie、不寫入棋譜，僅保留狀態碼與 CORS 標頭）：

```sh
curl --max-time 10 -sS -o /dev/null -D - \
  -H 'Origin: https://ccs96307.github.io' \
  'https://online-go.com/api/v1/games?ended__isnull=false&ordering=-ended&page_size=1' \
  | grep -Ei '^HTTP/|^access-control-allow-origin:'
```

### 啟用條件

- [ ] 找到明確允許第三方列出公開完局並按需下載 SGF 的供應方，確認來源、覆蓋範圍、署名、頻率、快取與移除要求。清單與單局都必須可由 Pages 直接跨來源取得；若改採獲准的同源定時同步，不在前端放憑證或使用不明代理。
- [ ] 僅在使用者開啟線上功能時更新索引，顯示來源與最後更新時間，依完局時間排序、分頁及去重；只在點選時下載單局。離線、逾時、回應限流或來源故障時仍能開啟本機棋譜。
- [ ] 限制下載大小、驗證 SGF、規則與手順。先保留未儲存棋局，失敗時留在原局。載入成功後以相符的棋盤尺寸啟動分析；模型未就緒時導向設定，不將本機棋譜上傳。
- [ ] 在五種語言、桌機和手機測試清單、切換、取消、網路失敗與未儲存棋局復原，驗證過期的下載或分析結果不會覆蓋新棋局。

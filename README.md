# 冠軍玩具「活動特價商品」定時查詢器

零外部套件依賴（僅需內建 Python 3 與 Windows 內建 `curl.exe` / PowerShell），同時支援**純背景腳本監控**與**本機網頁儀表板**，共用同一份 SQLite 資料庫（`data/monitor.db`）。

## 核心原理（為何不會輕易觸發 Cloudflare 429）
- 直接從分類頁的 SSR 結構化資料（`<script id="__NUXT_DATA__">`）一次解析當頁 36 筆商品的**隱藏售價、原價、庫存量（`quantity`）、限購數、圖片 URL**。
- **掃第 1 頁只需 1 個請求、掃全 6 頁只需 6 個請求**（每頁間隔隨機 2～4 秒），不需要逐一爬取 213 個商品頁。
- 自動解碼網址 ID（`2602<8碼Hex>...`）推算**建檔時間**，並解碼圖片檔名（`2602_<8碼Hex>...`）推算**圖片上傳時間**。
- 若遇到 HTTP 429 / 403 或 Cloudflare 安全驗證頁，會立刻停止該次掃描並自動冷卻 30 分鐘，絕不硬撞或嘗試繞過驗證。

## 快速使用

### 1. 網頁儀表板＋背景定時監控（最推薦）
雙擊 `啟動_網頁儀表板與監控.bat`，或執行：
```powershell
python monitor.py --web
```
會自動開啟 `http://127.0.0.1:8765`，同時在背景每 7 分鐘掃描第 1 頁、每 60 分鐘掃描全部 6 頁。

### 2. 純背景模式（不開網頁）
雙擊 `啟動_純背景監控.bat`，或執行：
```powershell
python monitor.py --daemon
```

### 3. 安裝為 Windows 系統背景排程（開機免開視窗自動跑）
於本資料夾右鍵以 PowerShell 執行 `安裝Windows排程.ps1`（會建立每 7 分鐘掃第 1 頁與每 60 分鐘掃全頁的排程）。日後想看介面時執行：
```powershell
python monitor.py --web-only
```
移除排程請執行 `移除Windows排程.ps1`。

### 4. 其他實用指令
- 單次全站掃描：`python monitor.py --once --full`
- 單次掃第 1 頁：`python monitor.py --once --page1`
- 測試 Windows 桌面通知：`python monitor.py --test-notify`
- 匯出 Excel 相容 CSV：`python monitor.py --export-csv`

## 預設通知設定（可在網頁儀表板或 `config.json` 修改）
- **補貨中 → 立即選購（開賣／補貨）**：預設開啟 Windows 系統桌面通知（本機）、並支援 **Discord Webhook（富卡片含縮圖與售價）** 與 **LINE Messaging API**。
- **新上架 / 價格變動 / 關鍵字過濾**：預設關閉，隨時可在網頁的「排程紀錄 & 設定」分頁勾選開啟。

## 雲端 24 小時免開電腦部署（LINE + Discord）
已內建 **GitHub Actions（免費免綁卡）** 與 **Docker（Zeabur / Railway / VPS 含手機版線上儀表板）** 部署檔，詳細步驟請參閱 `CLOUD_SETUP.md`。

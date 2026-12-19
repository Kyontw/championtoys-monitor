# 雲端 24 小時監控部署指南（LINE + Discord 推播）

本專案已完整支援**免開電腦雲端監控**，並同時支援 **Discord Webhook（含縮圖、隱藏售價與直達連結）** 與 **LINE Messaging API**。

> [!IMPORTANT]
> **LINE Notify 已於 2025/03/31 停用**，因此本工具採用官方 **LINE Messaging API**（免費方案每月 200 則推播額度，本程式會把同一次掃描的多筆異動合併成 1 則訊息，非常省額度）。

---

## 第一步：取得 Discord 與 LINE 金鑰

### A. Discord Webhook URL（免費無上限，30 秒完成）
1. 在你的 Discord 伺服器點選想接收通知的文字頻道 → **編輯頻道（齒輪）** → **整合** → **Webhook** → **新 Webhook**。
2. 點擊 **複製 Webhook 網址**，格式為：`https://discord.com/api/webhooks/...`

### B. LINE Messaging API（免費每月 200 則）
1. 前往 [LINE Developers Console](https://developers.line.biz/console/) 登入你的 LINE 帳號。
2. 建立一個 Provider → 建立一個 **Messaging API Channel**（照畫面填機器人名稱即可）。
3. 進入該 Channel 的 **Messaging API** 分頁：
   - 用手機掃描畫面上的 QR Code，**把機器人加為好友**。
   - 滑到最下方 **Channel access token (long-lived)** → 點擊 **Issue**，複製這串 Token（即 `LINE_CHANNEL_ACCESS_TOKEN`）。
4. 切換到 **Basic settings** 分頁：
   - 最下方會看到 **Your user ID**（`U` 開頭的 33 碼字串，即 `LINE_USER_ID`）。
   - *（若不填 `LINE_USER_ID`，程式會改用 Broadcast 推播給所有加入此機器人的好友。）*

---

## 第二步：選擇雲端部署方式（二選一）

### 方案 A：GitHub Actions（完全免費、免綁信用卡）
適合純推播通知，不需要線上網頁儀表板：

1. 在 GitHub 建立一個 **Private（私有）Repository**，把本資料夾（`championtoys-monitor`）內的檔案全部推送上去（注意不要在 `config.json` 寫入私密 Token，全部用 Secrets 設定）。
2. 進入 Repo 的 **Settings → Secrets and variables → Actions → Repository secrets**，新增以下 3 個 Secrets：
   - `DISCORD_WEBHOOK_URL`：貼上你的 Discord Webhook 網址
   - `LINE_CHANNEL_ACCESS_TOKEN`：貼上 LINE Channel Access Token
   - `LINE_USER_ID`：貼上你的 LINE User ID（選填）
3. *（選填）* 在同頁的 **Variables** 分頁可自訂：
   - `NOTIFY_ON_RESTOCK`：`true`（預設開啟）
   - `NOTIFY_ON_NEW_ITEM`：`false`（改 `true` 會在有新特價建檔時通知）
   - `NOTIFY_ON_PRICE_CHANGE`：`false`（改 `true` 會在價格變動時通知）
   - `KEYWORD_FILTERS`：逗號分隔關鍵字，例如 `赫蘿,兔女郎,碧藍航線`（留空表示全部通知）
4. 到 Repo 上方的 **Actions** 分頁 → 點選 **ChampionToys Special Monitor** → 點右側 **Run workflow**：
   - 先選 `test-notify` 跑一次，確認 **Discord 與 LINE 都有收到測試訊息**。
   - 再選 `page1` 跑一次，確認 GitHub Actions 的雲端 IP 沒有被 Cloudflare 擋住（若 Log 出現 `HTTP 403 / 安全驗證頁`，請改用方案 B 並選擇台灣／日本節點）。
5. 驗證通過後就會自動每 **10 分鐘掃第 1 頁**、每小時整點**掃全 6 頁**！

---

### 方案 B：Zeabur / Railway / VPS（Docker 一鍵部署，含手機版線上儀表板）
適合想在手機／電腦隨時開網頁看儀表板，或 GitHub Actions 機房 IP 被 Cloudflare 擋住時使用：

1. 將本資料夾推上你的 GitHub Private Repo（專案根目錄已附好 `Dockerfile`）。
2. 在 **Zeabur**（建議選台灣／日本節點）或 **Railway** 新增服務，連結該 GitHub Repo，平台會自動偵測 `Dockerfile` 建置啟動。
3. 在該服務的 **Environment Variables（環境變數）** 填入：
   - `DISCORD_WEBHOOK_URL`
   - `LINE_CHANNEL_ACCESS_TOKEN`
   - `LINE_USER_ID`
   - （選填）`PAGE1_INTERVAL_MINUTES=7`、`FULL_SCAN_INTERVAL_MINUTES=60`
4. 掛載持久化磁碟（Volume）到 `/app/data`（避免重啟後歷史紀錄清空），並綁定平台提供的免費網域即可從手機開啟儀表板！

---

## 本機快速測試 LINE + Discord
如果你想先在本機測試 Token 是否正確，可以在 PowerShell 執行：
```powershell
$env:DISCORD_WEBHOOK_URL="你的Discord網址"
$env:LINE_CHANNEL_ACCESS_TOKEN="你的LINE_Token"
$env:LINE_USER_ID="你的LINE_User_ID"
python monitor.py --test-notify
```
（或直接在本機開啟網頁儀表板，到「排程紀錄 & 設定」貼上後按「測試全部通知」。）

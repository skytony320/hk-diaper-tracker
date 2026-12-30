# hk-diaper-tracker — 香港嬰兒大碼 (L 碼) 貼身紙尿片全網格價與歷史追蹤系統

一套專為香港家長設計的全自動紙尿片格價系統，採用 **三層採集架構（消委會開放數據 + 結構化網店 + Playwright 精準追蹤）**、嚴格防污染過濾引擎，以及免打包靜態互動儀表板（可直接部署至 **GitHub Pages** / **Cloudflare Pages**）。

## 核心特色
- **嚴格防污染過濾**：內建成人失禁用品黑名單（包大人、添寧、安心寶、Dr.P、Topvalu 成人等）、拉拉褲／泳褲分離機制、碼數防誤判（防止 `XL` / `XXL` / `L-LL` / `mL` 誤判為嬰兒 `L` 碼）。
- **多階段片數與促銷折算**：支援 `3 X 40PC`、`44+2'S`、`原箱4包`（查表補償）、`買4件$464`、`買2件慳$60.00`、`買2送1`、`2件85折`、`第2件半價` 等香港常見優惠語句。
- **連運費真實每片價試算**：內建香港 10 大平台運費與免運門檻，儀表板可即時切換 **HKTVmall O2O 自取／普通／VIP／Gold VIP／Diamond VIP**。
- **歷史數據與警報**：SQLite 本地保存每日快照，自動計算 7 日均價、30 日均價、歷史最低價（ATL）與抵買評級，預留 Telegram / Webhook 推送接口。

## 目錄結構
```text
hk-diaper-tracker/
├── main.py                      # CLI 入口（--tier / --dry-run / --rebuild-dashboard / --export-csv）
├── config/
│   ├── settings.yaml            # 品牌白名單、黑名單、目標價位、開關（XL／拉拉褲）
│   ├── shipping_rules.json      # 香港 10 大平台運費及免運門檻
│   ├── sku_piece_lookup.json    # 常見 L 碼貼身片每包標準片數補償表
│   └── watchlist.json           # Price.com.hk / HKTVmall 精準追蹤清單
├── scrapers/                    # Tier 1 / Tier 2 / Tier 3 模組化爬蟲（優雅降級）
├── core/                        # 正規化、片數解析、優惠折算、運費、SQLite、分析與通知
├── docs/                        # 靜態互動儀表板（Tailwind + Chart.js CDN，免 Node 打包）
├── tests/                       # pytest 邊界測試套件
├── scripts/run_tracker.ps1      # Windows 11 一鍵執行腳本
└── .github/workflows/daily_scrape.yml  # 每日香港時間 09:30 自動抓取
```

## Windows 11 快速啟動
```powershell
# 執行完整抓取並更新儀表板數據
.\scripts\run_tracker.ps1

# 僅試跑（不寫入資料庫）
.\scripts\run_tracker.ps1 -Tier all -DryRun

# 執行並開啟本機儀表板預覽
.\scripts\run_tracker.ps1 -OpenDashboard

# 匯出最新結果為 UTF-8 BOM CSV（可用 Excel 直接開啟）
.\scripts\run_tracker.ps1 -ExportCsv
```

## 部署至 GitHub Pages / Cloudflare Pages
1. 將專案推送至 GitHub Repository：
   ```powershell
   git init
   git add .
   git commit -m "init: hk-diaper-tracker"
   git remote add origin https://github.com/<你的帳號>/hk-diaper-tracker.git
   git branch -M main
   git push -u origin main
   ```
2. **GitHub Pages**：進入 Repo `Settings` → `Pages` → Source 選 `Deploy from a branch` → Branch 選 `main`、資料夾選 `/docs`。
3. **Cloudflare Pages**：連結同一個 GitHub Repo，Build command 留空、Build output directory 填 `docs`。
4. **自動排程**：`.github/workflows/daily_scrape.yml` 會於每日香港時間 **09:30** 自動抓取並 Commit 更新數據；如需 Telegram 低價警報，可於 Repo `Settings` → `Secrets and variables` → `Actions` 新增 `TELEGRAM_BOT_TOKEN` 與 `TELEGRAM_CHAT_ID`。

## 擴充至 XL 碼或拉拉褲
只需編輯 `config/settings.yaml`：
```yaml
target_sizes:
  - L
  - XL
include_pants: true
```
下次執行時系統會自動分開標記 `diaper_type="tape"` 與 `diaper_type="pants"`，絕不混雜。

# Antigravity Telegram Bot 🤖

**繁體中文** | [English](README_EN.md)

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://python.org)
[![Telegram](https://img.shields.io/badge/Telegram-Bot%20API-blue.svg)](https://core.telegram.org/bots/api)
[![Google Antigravity](https://img.shields.io/badge/Antigravity-Agent%202.0-orange.svg)](https://antigravity.google)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

透過 Telegram 在手機、電腦或任何裝置上遠端調度你的 **Google Antigravity Agent & Gemini**。  
參考 [NousResearch Hermes Agent](https://github.com/nousresearch/hermes-agent) 的 Telegram 平台架構進行深度重構，具備工業級的網路容錯、Markdown 格式化引擎、多模態多媒體處理、智慧訊息批次防抖與互動式選單。

---

## ✨ 核心特色與升級亮點

### 1. 🛡️ 深度參考 Hermes 的 MarkdownV2 格式化引擎 (`formatter.py`)
- **GFM 表格轉換**：自動將 Markdown 管道表格（`| col | col |`）轉換為適合手機端閱讀的卡片式條列格式。
- **程式碼區塊完整性防護**：訊息超過 4096 字元需分段發送時，自動在截斷處補齊 ` ``` ` 並在下一段重新開啟對應語言標籤，程式碼格式絕不跑版破壞。
- **語法錯誤自動降級（Fallback）**：若因特殊字元導致 Telegram Markdown 解析報錯，自動剝除格式標記以乾淨純文字（Plain Text）重新發送，**訊息 100% 成功送達不丟失**。

### 2. ⚡ 智慧訊息與相簿批次防抖 (Debounce & Batching)
- **長文字自動聚合**：當使用者在 Telegram 貼上超過 4000 字元長文時，Telegram 客戶端會自動切分成多條訊息連續發送。Bot 會自動聚合為單一完整 Prompt 再傳給 Agent。
- **相簿/多圖聚合**：連續發送多張圖片或 Telegram 相簿時，自動合併下載並傳送給 Gemini 進行多圖視覺分析。

### 3. 🎙️ 全方位多模態支援 (Multimodal Ingestion)
- 📸 **圖片與相簿**：自動下載高畫質照片至快取，交由 Gemini 視覺模型分析。
- 🎙️ **語音訊息**：支援 Telegram `.ogg` 語音輸入，直接交給 Gemini 聽覺與語音理解。
- 📁 **檔案與文件**：支援傳送 Python 程式碼、PDF、JSON、CSV 等，Agent 可直接讀取與除錯。
- 📍 **地理位置**：支援 Telegram 位置圖釘分享。
- 📤 **生成檔案主動回傳**：若 Agent 在回答中生成圖片或匯出文件，Bot 會自動擷取本機檔案並作為 Telegram 原生附件發送給使用者。

### 4. 🎛️ 互動式 UI 與即時進度更新
- **點擊式模型切換器**：輸入 `/model` 即彈出帶分頁的 Inline Keyboard 按鈕，支援 Gemini 4 Neon / Hydrogen / Argon、Gemini 3.8 Flash、Claude Opus/Sonnet 5.5 與最新本地 OpenCode 模型一鍵切換。
- **即時執行狀態與進度指示**：執行時持續維持 Typing 指示器，並動態解析 Agent 工具調用（🔧 工具執行、🔍 搜尋、📄 檔案讀寫、🧠 思考），附帶「🛑 中止執行 (Cancel)」按鈕。

### 5. 🧠 本機雙軌持久記憶庫 (Hermes Agent 架構)
- **雙軌本地文字庫**：採用與 Hermes Agent 相容架構，本機維護 `USER.md`（個人風格、溝通習慣、指令原則）與 `MEMORY.md`（伺服器 IP、帳密、部署端點、避坑經驗），以 `§` 分段。
- **斷線與崩潰防丟 (Crash-Resilient State)**：每次輪次執行時會話 ID、模型與 Token 統計均原子寫入磁碟，即使 Telegram 掉線或進程重啟，上下文 **100% 無縫承接不丟失**。
- **持續監聽與運行內容檢測 (Continual Memory Extractor)**：自動監聽 Telegram 對話關鍵偏好與 Agent 執行產出的系統端點/配置，即時落盤沉澱。
- **靜態快照注入 (Frozen Snapshot Pattern)**：對話啟動時自動注入記憶快照（USER.md + MEMORY.md + 最近一次 SESSIONS.md 摘要），不破壞 LLM Prefix Caching，節省 Token 並極速回應。
- **寫入驗證閘 (v1.1)**：所有條目帶 `[日期 · auto/manual]` 元數據；雙向包含去重（舊條目被新條目涵蓋時自動更新）；同標籤衝突時自動寫入一律跳過（模型猜測永不覆蓋人工策展事實），人手 `/memory add` 以用戶為準。
- **多代輪轉備份**：每次寫入前自動輪轉保留 5 代 `.bak` 備份（`.bak` → `.bak.4`），誤寫可即時 rollback；30KB 上限爆滿時按價值驅逐（auto 先於 manual、舊先於新），唔再單純丟最舊。

### 6. 🌐 網路容錯與 Proxy 支援
- 支援 HTTP / HTTPS / SOCKS5 代理。
- 具備連線池重設與指數退避重試機制，在電腦睡眠喚醒、WiFi 切換時自動平滑重連。

### 7. 🔒 嚴格 Telegram ID 白名單綁定 (Strict User Binding)
- **安全隔離**：只有明確在 `ALLOWED_USER_IDS` 或 `TELEGRAM_ALLOWED_USERS` 綁定的 Telegram ID 才能使用 Bot。
- **陌生人自動攔截**：未授權使用者傳送訊息會立刻被安全攔截並提示其 Telegram ID，防止未授權使用與 API 額度消耗。
- **動態綁定支援**：可透過 `agy-gateway bind <id>` 與 `agy-gateway unbind <id>` 即時管理授權名單。

### 8. 💻 雙後端架構：Antigravity + 本地 OpenCode (`opencode_runner.py`)
- **本地 OpenCode 模型接入**：透過 `opencode run --format json` 非互動模式執行本地模型，NDJSON 串流即時解析工具調用與 Token 用量，無需依賴全域 `opencode.json` 預設（避免指向失效代理）。
- **會話無縫承接**：每個使用者嘅 OpenCode Session ID 獨立持久化（`opencode run -s <id>`），跨重啟對話上下文不丟失。
- **自動備援 (Auto-Fallback)**：當 Antigravity 後端失敗時，自動切換本地 OpenCode 接續執行，狀態卡會標示實際服務後端（⚡ Antigravity / 💻 本地 OpenCode / 🔁 OpenCode 備援）。
- **一鍵切換**：`/model` 選單內建 (OC) 本地模型分區，點擊即切換後端。
- **跨後端記憶連續 (Context Handoff)**：切換模型/後端**唔會再清空會話**——兩邊 native session 各自保留，切返轉頭可無縫恢復；Bot 內部維護滾動對話紀錄（rolling transcript），切換後自動把對方後端嘅近期對話注入新後端，因用量耗盡而切換模型都唔會再丟失記憶。

### 9. 📝 執行中即時修正整合 (Mid-Run Correction Steering)
- **修正即時生效**：任務運行途中直接傳送文字訊息，Bot 會**立即中止目前執行**，並把「原始任務 + 所有修正」合併重新執行——唔使等第一次跑完。
- **支援多則修正**：可連續傳送多則修正，全部按時間順序累積；最終只輸出**一個整合所有輸入嘅答案**，若修正與原始任務衝突以最新修正為準。
- **靜默重跑**：人為中止（修正或 `/cancel`）觸發嘅 SIGTERM 退出會被正確識別為取消，唔會再誤顯示 `Exit Code: -15` 失敗訊息。
- **指令級控制**：`/steer <內容>` 可清空已累積修正並以新指示重跑；`/cancel`、`/reset` 會一併清除修正狀態。

### 10. ⏱️ 1 分鐘守護與掉線自動恢復 (Watchdog & Auto-Reconnect)
- **全自動狀態探測**：每 60 秒透過 `watchdog.py` 檢查進程存活與 Telegram API 連通性。
- **自動拉起與重連**：若發現網路重置或進程異常，守護程序會自動執行優雅重連與重啟，杜絕靜默斷線。
- **專屬維運指令 `agy-gateway`**：整合 `status`、`start`、`stop`、`restart`、`check`、`logs`，並內建 macOS LaunchAgent 與 Linux Systemd 開機持久自啟服務模板。

### 11. 🧠 直出完整繁中思考過程 (Unfolded Thinking & Clean CoT)
- **全繁中思考推演**：規範 Agent 在底層思維空間（Chain of Thought）全程使用繁體中文進行深度需求拆解、架構決策與步驟推演，嚴禁英文思考，並內建即時翻譯兜底通道。
- **直出不折疊 (Zero-Folding)**：徹底杜絕 Telegram 折疊引用塊（`**>`）或 HTML `<details>` 隱藏標籤，思考過程平鋪直接展開呈現，一目了然。
- **去重與三段式結構化合成**：過濾內部系統 Prompt 機械套話（如 `task_state` 維護指示、工具程式碼雜訊）與多次重複的目標復述，將多步驟執行自動提煉為：
  - 📋 **【需求分析與規劃】**：首步對用戶意圖的理解與架構方針。
  - 🔍 **【關鍵發現與進展】**：在查閱工具/代碼過程中發現的客觀事實。
  - 🎯 **【推演結論與行動】**：完成所有調查後的技術決策與回答導向。
- **單一曝光無重複**：思考過程優雅呈現於執行狀態卡片中（上限放寬至 1500 字），下方回覆正文保持純淨回答，杜絕同屏雙重重複輸出。

### 12. 🧩 Antigravity 原生工作流程與深度推理指令集 (`workflow_commands.py`)
- **架構規劃與規格釐清**：
  - `/plan <需求>`：生成架構實作方案工件（Implementation Plan），分析現狀、拆解步驟、技術選型與驗證標準，審閱確認前不改動代碼。
  - `/grill-me` (別名 `/grill`)：進入架構面試官模式，主動提出關鍵問題，深度審查極端邊界情況（Edge Cases）與技術約束。
- **自主目標與深度推理**：
  - `/goal <目標>`：給定終端目標後自主攻堅、反覆除錯與驗證，中途不打擾使用者，直到目標 100% 達成。
  - `/boost <任務>`：啟動深度思考循環，專攻競態條件、疑難 Bug 與高難度演算法。
  - `/teamwork <任務>`：啟動多 Agent 協同團隊，適用於跨儲存庫遷移、大規模重構與長週期任務。
- **外圍工具與技能庫**：
  - `/skills [名稱]`：自動掃描並解析內建、全域與專案級 Skills（`SKILL.md` frontmatter），支援瀏覽或檢視特定技能詳情。
  - `/btw <問題>`：在不阻塞主任務進度的情況下，在背景插問獨立問題。
  - `/browser <網址/任務>`：調用沙盒化瀏覽器 Agent 進行網頁資料爬取或 UI 排版檢查。
  - `/diff`：即時查看當前專案 Git 工作區修改與變更摘要。
  - `/schedule <時間> <指令>`：排程一次性倒數計時器或背景定時任務。

### 13. 🎓 `/learn` 經驗提煉與雙軌持續自動學習 (`learner.py`)
- **Antigravity 原生 `/learn` 協議**：主動審視對話歷史中的指正、錯誤與突破，自動進行深層根因推導。
- **三態知識分流持久化**：
  - 🛡️ **硬性行為守則 (Hardline Rule / Policy)**：自動落地為 `policies/*.json`，在後續新會話作為最高優先級硬約束注入。
  - 👤 **使用者個人偏好 (User Preference)**：寫入 `USER.md`，即時同步溝通習慣與命名喜好。
  - 🖥️ **系統環境事實 (System Fact)**：寫入 `MEMORY.md`，沉澱伺服器 IP、埠號等技術規格。
- **雙軌無感自動學習**：
  - **軌道一（快速保底）**：每輪任務結束後正則攔截指正信號，即刻記錄使用者偏好。
  - **軌道二（深度背景 Reviewer）**：非阻塞啟動 Reviewer 模型，對指正進行根因分析並編譯為結構化守則。

### 14. 🛡️ 自主閉環鐵律與防假死中斷守護 (Autonomous Completion Guard & Recovery)
- **杜絕「非同步假死」**：嚴禁 Agent 在回覆中宣稱「稍後自動做」或「正在背景運行」而停止調用工具。明確約束單次回合必須自主連續調用工具執行到底，直到全流程 100% 驗證通過。
- **防止「自我重啟自殺」**：嚴禁 Agent 在對話任務執行中途調用 `kickstart` 或 `restart.sh`，避免自斷進程管道。
- **Watchdog 忙碌守護鎖**：在長任務執行期間，Watchdog 偵測到活動進程自動掛起守護重啟，徹底防止長任務被誤殺。
- **異常重啟主動告警**：若進程遭遇外部強制中斷或機器重啟，Bot 重啟後第一時間在 Telegram 主動發送告警卡片，通知使用者上次任務中斷並附帶任務摘要，絕不讓使用者乾等。

### 15. 📦 超百萬 Token 自動壓縮與無縫續做引擎 (`agent_runner.py` / `opencode_runner.py`)
- **三道自動觸發閉環（預設開啟，門檻 1,000,000 tokens）**：
  - **Pre-turn 自動壓縮**：新請求送出前，若活躍會話累積已達 `AUTO_COMPACT_THRESHOLD`，自動提煉核心記憶並開啟全新輕量會話，直接攜帶摘要執行任務（免額外空確認回合）。
  - **Mid-turn 工具原子安全點讓出與續做**：即時監控 `agy --output-format stream-json` 之每步 `step_update.usage`（按 `step_index` 去重）。當累積超過 1M tokens 或單步實時上下文視窗觸及 `AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD`（預設 850,000），自動等待進行中工具全部安全落盤才優雅讓出，若該步剛好已自然收尾產出 `result` 則不打斷；讓出後立刻提煉斷點並於新會話自動接回未完成工作（單次任務最高連續續做 `AUTO_COMPACT_MAX_CONTINUATIONS=5` 次）。
  - **Reactive 上下文溢出救援**：當後端報 `context_length_exceeded`、`prompt is too long` 或 `413`（精準排除 429 限流），直接從本機磁碟 `transcript.jsonl`、`task_state.md` 與 `SESSIONS.md` 提取實況斷點（含已執行工具與思維脈絡），重置會話並自動續做。
- **狀態透明與隔離防護**：`/usage`、`/status` 與回覆頁尾即時顯示自動壓縮進度與次數；壓縮摘要注入層與背景自動學習／記憶抽取嚴格隔離，避免壓縮摘要文字誤觸發 `/learn` 或污染滾動對話紀錄。
- **一鍵自更新 (`/update`)**：支援在 Telegram 直接下達 `/update` 拉取 GitHub 最新版本、安裝更新並安全重載服務。

---

## 📁 模組化專案架構

```
tg-antigravity-bot/
├── bot.py                  # 核心應用程式入口、Telegram Update 路由與批次調度
├── config.py               # 環境變數載入、自動壓縮門檻設定與權限校驗
├── memory_manager.py       # 本機持久記憶雙軌庫 (USER.md/MEMORY.md)、持續監聽與快照注入
├── session_store.py        # 會話與進程抗掉線持久化狀態儲存庫 (JSON 磁碟原子寫入)
├── formatter.py            # Telegram MarkdownV2 轉換、GFM 表格重構與代碼感知分段
├── agent_runner.py         # agy CLI 子進程管理、即時 Token 監控、超百萬自動壓縮與無縫續做
├── opencode_runner.py      # 本地 OpenCode 後端：NDJSON 串流、Session 持久化、溢出救援與備援
├── workflow_commands.py    # Antigravity 原生工作流程、推理指令集與 /update 自更新
├── learner.py              # Antigravity /learn 協議與雙軌持續自動學習引擎
├── media_handler.py        # 照片、影片、語音、檔案下載快取與本機生成媒體偵測
├── ui_components.py        # 模型切換 Inline Keyboard、狀態、自動壓縮進度與說明卡片
├── policy_store.py         # 行為準則讀取與注入（手寫規則與 /learn 編譯規則）
├── watchdog.py             # 60 秒守護：存活、忙碌狀態保護與可驗證重啟
├── test_*.py               # 全套單元測試矩陣 (10 套測試、200+ 項驗收 100% 通過)
├── requirements.txt        # Python 依賴清單
├── .env.example            # 設定檔範本
└── README.md               # 說明文件
```

---

## 🚀 快速開始

### 1. 取得 Telegram Bot Token
1. 在 Telegram 搜尋 [@BotFather](https://t.me/BotFather)
2. 發送 `/newbot`，依照提示設定名稱並取得 **Bot Token**

### 2. 下載專案與安裝依賴

```bash
cd ~/tg-antigravity-bot

# 建立並啟用虛擬環境（可選）
python3 -m venv venv
source venv/bin/activate

# 安裝依賴
pip install -r requirements.txt
```

### 3. 設定環境變數

```bash
cp .env.example .env
```

編輯 `.env` 檔案：

```env
TELEGRAM_BOT_TOKEN=123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
ALLOWED_USER_IDS=                           # 先留空，步驟 4 取得
PROXY_URL=                                  # 若在大陸地區可設定 http://127.0.0.1:7890

# 超百萬 Token 自動壓縮與無縫續做（預設開啟）
AUTO_COMPACT_ENABLED=true                   # 超過門檻或上下文溢出時自動壓縮並接續工作
AUTO_COMPACT_THRESHOLD=1000000              # 會話累積 Token 觸發門檻（預設 100 萬）
AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD=850000 # 單步實時上下文視窗硬防線（預設 85 萬）
AUTO_COMPACT_MAX_CONTINUATIONS=5            # 單次任務最多連續自動壓縮續做次數

# 本地 OpenCode 後端（可選，啟用本機模型與自動備援）
ENABLE_OPENCODE_FALLBACK=true               # Antigravity 失敗時自動用本地 OpenCode 重試
OPENCODE_PATH=                              # opencode 可執行檔路徑（留空自動尋找）
OPENCODE_MODEL=sensenova/deepseek-v4-flash  # 本地預設／備援模型
OPENCODE_TIMEOUT=600                        # 本地執行超時（秒）
```

### 4. 啟動並取得你的 User ID

```bash
python bot.py
```

1. 在 Telegram 搜尋你的 Bot 並發送 `/start`
2. Bot 會回覆你的 **User ID**
3. 將此 ID 填入 `.env` 的 `ALLOWED_USER_IDS` 中（例如 `ALLOWED_USER_IDS=1120349178`）
4. 重啟 Bot 即可完成身份安全綁定！

---

## 📖 指令一覽表

### 🕹️ 核心會話與控制
| 指令 | 說明 |
|---|---|
| `/start` | 歡迎頁面、查看目前 User ID 與快速導覽 |
| `/usage` | 📊 查看當前會話、最近單輪、自動壓縮門檻進度與全域累計 Token 統計 |
| `/model` | 開啟互動式選單切換 AI 模型（支援點擊切換與分頁，含 Gemini 4 Neon 與本地 OpenCode 模型） |
| `/memory` 或 `/mem` | 🧠 查看、搜尋與手動管理本機持久記憶 (`USER.md` / `MEMORY.md`) |
| `/compact` | 📦 手動立即壓縮當前會話上下文（系統亦會在超 100 萬 Token 時全自動壓縮並無縫續做） |
| `/reset` 或 `/new` | 🔄 重置當前對話記憶，開啟全新 Session |
| `/status` | 📈 查看目前 Agent 運作狀態、Token 用量、自動壓縮設定、會話 ID、工作目錄與上線時間 |
| `/cancel` 或 `/stop` | 🛑 中止目前正在執行的長時間任務 |
| `/steer <內容>` | 🔄 中止目前任務，清空已累積修正並以新指示立即重跑 |
| `/update` | ⬆️ 從 GitHub 檢查並一鍵拉取最新版本更新 Bot |
| `/clear` | 🧹 清理本機快取的多模態暫存檔案 |
| `/help` | ❓ 顯示完整分類功能說明卡片 |

### 🧩 Antigravity 原生工作流程與推理指令
| 指令 | 說明 |
|---|---|
| `/learn [重點]` | 🎓 遵循 Antigravity 原生 `<LEARN>` 協議，回顧會話或針對指正提煉 Policy/User/Memory 並即刻持久化 |
| `/skills [名稱]` | 🧩 自動掃描專案與全域 Agent 技能庫（`SKILL.md` frontmatter），支援瀏覽清單或查看特定技能詳情 |
| `/plan <需求>` | 📋 生成實作方案工件（Implementation Plan），分析現狀、步驟、技術選型與驗證標準，確認前不改代碼 |
| `/grill-me <需求>` (別名 `/grill`) | 🥩 架構面試官模式，主動提問 3~5 個關鍵問題，深度盤點邊界情況 (Edge Cases) 與技術約束 |
| `/goal <目標>` | 🎯 持續自主攻堅與除錯，循環推進直到終端目標 100% 達成（無須每步暫停等待確認） |
| `/boost <任務>` | 🚀 啟用深度思考循環，專門攻克複雜競態條件 (Race Conditions)、棘手 Bug 或高難度演算法 |
| `/teamwork <任務>` | 👥 啟動多 Agent 協同團隊模式，適用於跨儲存庫遷移、大規模重構與長週期複雜任務 |
| `/btw <問題>` | 💡 在不中斷或阻塞主任務進度的情況下，在背景插問獨立問題 |
| `/browser <網址/任務>` | 🌐 啟動沙盒化瀏覽器 Agent，進行即時網頁資料檢索、爬取、UI 排版或渲染驗證 |
| `/diff` | 📝 即時查看當前工作區 Git 未提交的修改統計與具體差異 (`git diff`) |
| `/schedule <時間> <指令>` | ⏰ 排程倒數計時器（例如 `10m`、`1h`）或背景定時任務 |


---

## 🧬 行為準則注入 (Policy Injection)

每個新對話開始時，`MEMORY_DIR/policies/` 下所有 `status: active` 的規則會注入 prompt，置於 `🚨 HARDLINE BEHAVIOR POLICIES` 標題之下。規則是**手寫的 JSON 檔**。

```json
{
  "id": "rule_evidence-discipline",
  "summary": "一句指令式規則",
  "root_cause": "為何需要這條規則",
  "evidence": "來源／依據",
  "trigger": "（選填）何時適用",
  "constraint": "（選填）禁止或必須做什麼",
  "verification": "（選填）如何自證遵守",
  "version": 1, "created_at": 0, "last_updated": 0,
  "status": "active"
}
```

- `status: active` 會注入，其餘不會。刪除規則就是移除檔案。
- `policy_store.set_policy_status(rule_id, "active" | "disabled")` 是唯一的開關。沒有自動老化。
- 注入只寫 `last_injected_at`，純屬觀察：**注入不等於使用**。系統只知道規則進了 prompt，不知道它是否與任務相關，更不知道是否影響了輸出。
- 規則載入失敗會記錄 `POLICY NOT LOADED`，全部注入失敗會記錄 `HARDLINE POLICIES NOT INJECTED`。一條無聲消失的約束正是這個模組要防的事。

### 曾經存在的自動管線

一套 LLM evaluator → 證據門檻 → 提案佇列 → 人工審批 → 規則編譯的管線曾經存在於 `evolution/`。它在整個生命週期中產出了 **0 條規則**：evaluator 需要輔助 API key，未曾設定，因此從未產生過任何 candidate。與此同時它的佇列每輪對話寫入一筆無人消費的 job，其輪詢是一次 file descriptor 洩漏的來源，並曾導致 Bot 停止回應數小時。

該套件已整個移除。目前生效的規則全部由人撰寫。

```bash
venv/bin/python3 -m test_policy_store      # 注入、結構化欄位、手動開關、失敗可見性
venv/bin/python3 -m test_command_menu      # 指令選單與 handler 一致性
venv/bin/python3 -m test_stream_limit      # NDJSON 串流上限、watchdog 重啟契約
```

---

## 🕳️ 避坑記錄 (Pitfalls)

全部為 2026-09-12 實測所得，非推論。每則附上真實症狀與可搜尋的錯誤字串 —— 這些坑的共同點是**失敗時看起來像正常運作**。

### 1. Bot 停止回應，但 log 全綠

**症狀**：`getUpdates` 持續 `200 OK`，進程存活，watchdog 每分鐘檢查都通過 —— 但所有回覆都發不出去。持續四小時無人察覺。

**真因**：file descriptor 洩漏。`launchctl limit maxfiles` 在 macOS 上 soft limit 只有 **256**，所有 launchd 啟動的服務都繼承它（shell 的 `ulimit -n` 是 1048576，所以手動跑完全正常）。撞頂後 `socket()` 失敗，但已建立的 keep-alive 連線不需要新 fd，因此 polling 照常成功。

**症狀不會說「too many open files」**，而是：
- `sqlite3.connect()` → `unable to open database file`（檔案明明存在、目錄可寫）
- `socket()` / `getaddrinfo()` → `[Errno 8] nodename nor servname provided, or not known`（看起來像 DNS 壞了，其實不是）

**診斷**：`lsof -p <pid> | awk '$5=="REG"{print $9}' | sort | uniq -c | sort -rn` —— 同一個檔案開了幾十次就是洩漏。

**加固**：plist 加 `SoftResourceLimits` → `NumberOfFiles` = 8192。

### 2. `with sqlite3.connect(path) as conn:` 不會關閉連線

Python 的 sqlite3 context manager **只管 transaction 的 commit/rollback**，不 close 連線。每 3 秒輪詢一次即每 3 秒洩漏 2 個 fd。必須自己包一層 `finally: conn.close()`。這是上一則的直接成因。

### 3. `/compact` 回傳原始 NDJSON 當「摘要」

**真因**：`asyncio.StreamReader.readline()` 預設單行上限 **64 KiB**。agy 每行一個 JSON 物件，長對話（實測 126 萬 tokens）單行輕易超過。超過時 `readline()` 拋 `ValueError: Separator is found, but chunk is longer than limit`，若被 `except: break` 吞掉，整個 stream 就此中斷 —— 結尾的 `result` 事件永遠收不到，fallback 再用 `json.loads()` 解整份 NDJSON（多於一行必然失敗），最後把原始事件流當成回應輸出。

**修法**：`create_subprocess_exec(..., limit=32*1024*1024)`，並且**不要吞掉 readline 例外**。

同一根因會讓 usage 統計變成 `input_tokens: 0`，因為 usage 在 `result` 事件裡。

### 4. 一句 `hi` 花掉 19,333 tokens

逐層對照實測（模型 Gemini 3.8 Flash (High)）：

| 條件 | input tokens |
|---|---|
| 空目錄，無 `--add-dir` | 13,048 |
| 409 個 dummy 目錄，無 `--add-dir` | 13,050 |
| `cd ~` 但無 `--add-dir` | 13,065 |
| `--add-dir ~` | 19,333 |

**`--add-dir` 是唯一開關**：加上它才會載入該目錄的 `AGENTS.md`（+1,477）與 `.agents/skills/` 全部 SKILL.md 描述（+4,808，70 個 × 約 69 tokens），且每個 tool round 重送一次。**cwd 不會觸發**，而不傳 `--add-dir` 並不會失去檔案存取 —— agent 仍以 cwd 讀寫。

agy **不會**注入目錄清單：409 個目錄與空目錄同價，所以貴不是因為 workspace 大。`--disable-slash-commands` 無效（19,339），它只禁 slash 展開。

### 5. `cache_read_tokens: 0` 不代表沒有 prompt caching

單輪測試永遠看到 0，很容易誤判。多輪任務第 3 輪起就命中（實測 16,286 / 16,283 / 16,278 / 20,341）。**用單輪數據下結論會得到相反的答案。**

### 6. Watchdog 報告重啟成功，但 bot 沒有回來

`launchctl kickstart` exit 0 只代表指令被接受，不代表進程起來了。若重啟函式不回報結果、呼叫端又無條件開始冷卻，一次失敗的重啟會被記錄成成功，並靜音 15 分鐘。**成功的定義必須是「進程真的回來了」**，輪詢確認。

### 7. `pkill -f "python.*bot\.py"` 會殺掉別的 bot

本機另有 `~/projects/drawbot/bot.py`。停止腳本必須以 **cwd 範圍**過濾：

```bash
for PID in $(pgrep -f "[Pp]ython.*bot\.py"); do
    CWD="$(lsof -a -p "$PID" -d cwd -Fn | grep '^n' | cut -c2-)"
    [ "$CWD" = "$DIR" ] && kill "$PID"
done
```

watchdog 的存活偵測也一樣：範圍太寬會讓一個**已死的 bot 看起來還活著**，永遠不重啟。

### 8. 注入不等於使用

`injected != matched != affected_output`。把「規則進了 prompt」寫進 `last_used_at`，會讓閒置計時器永遠歸零，自動老化因而永不觸發 —— 而依賴該機制的一切（例如豁免老化的 pin）就變成純粹裝飾。**建模前先確認你量度的事件與你要的語義是同一件事。**

### 9. 什麼時候該吞例外

本專案曾有 44 處靜默 `except: pass / break`。逐一審視後只有 5 處是錯的。分界線：

> **這個例外被吞掉之後，有沒有東西已經消失了而沒人知道？**

- 是 → 必須出聲（規則沒載入、狀態綁定遺失、重啟其實失敗了）
- 否 → 保持安靜（Telegram `edit_text` 失敗、殺一個已死的進程、跳過一行非 JSON）

把 best-effort 的 UI 更新也改成報錯只會製造噪音，**噪音本身是另一種沉默** —— 真正的 ERROR 會被淹沒。

### 10. 驗證中間步驟不等於驗證結果

本次除錯中犯過兩次：確認「protocol.md 載入了 357 tokens」就當規則生效（實際上使用者有既存對話，注入條件 `if not conv_id` 根本不成立，規則從未到達模型）；確認「指令 exit 0」就當重啟成功。

**edit 成功不是行為正確的證據。** 驗證必須落在最終可觀察的行為上 —— 例如直接讀 agy 的 `brain/<conv_id>/.system_generated/logs/transcript_full.jsonl` 確認規則真的進了 prompt。

### 11. macOS「完全取用磁碟」拖入二進制無反應，且反覆彈出 Python 授權

**症狀**：使用者明明在彈窗中點了「允許」，但 Agent 每次執行新任務（特別是找檔案或 Python 任務）依舊狂跳 `Python 3.14 想要取用您的...` 彈窗；試圖將 `/opt/homebrew/bin/python3` 或 `python3.14` 拖入「完全取用磁碟」時，系統設定介面**毫無反應、靜默拒絕**。

**真因**：
1. **點擊彈窗「允許」只給單一目錄**：彈窗授權只會將應用加入「檔案與資料夾」（如僅限桌面）。一旦 Agent 執行 `find ~` 掃描到相簿（`Photos`）、行事曆（`Calendars`）、下載等系統保護區，macOS 就會為**每一個不同的隱私目錄獨立彈出新視窗**。
2. **macOS 系統設定拖曳只接受 `.app` 套件**：Homebrew 的 `bin/python3.14` 是純 Unix Mach-O 二進制，System Settings 拒絕接收。必須加入真實的應用套件 **`Python.app`**（進程實際上正是由 `.../Resources/Python.app/Contents/MacOS/Python` 託管）。
3. **Agent 全域掃描觸發防護**：Agent 從家目錄頂層執行 `find /Users/<user>` 會無差別深入 `~/Library` 的通訊錄、相片庫、訊息庫，直接撞上各類獨立 TCC 攔截。

**修法**：
1. 在「完全取用磁碟 (Full Disk Access)」中加入真實的 `Python.app`。
2. 在 `protocol.md` 中增加目錄約束，嚴禁 `find ~`，強制將檔案檢索鎖定在 `~/projects/` 目錄內。

### 12. 多步驟 Agent 思考過程的「全域拼接污染」

**症狀**：Telegram 呈現的思考過程充斥重複開頭（「了解用戶要求...」重複三四遍），並夾帶大量 `task state needs updating`、`task_state.md` 等內部提示詞機械套話。

**真因**：在多步驟工具調用回合中，模型每調用一次工具都會產出一段微型思考（Micro-CoT）。若簡單以 `\n\n.join(chunks)` 全域串聯，等於把模型在每一步 ReAct 迴圈中為了防遺忘而自我復述的目標與內部協議更新步驟全部暴露出來。

**修法**：實作句子級內部套話過濾器（`_clean_sentence_noise`），並採三段式結構化合成（【需求分析與規劃】+【關鍵發現與進展】+【推演結論與行動】），過濾過渡碎屑並在同屏僅曝光一次。

### 13. 任務執行中自我重啟「自殺」引發連線腰斬

**症狀**：當指示 Agent 修改 `bot.py` 或周邊模組時，任務跑到一半 Telegram 狀態突然停住，長時間無回覆；再次詢問「怎麼停了」時，模型瞎猜是「服務重載信號觸發了工具超時保護」。

**真因**：Agent 在處理任務時自作主張執行了 `restart.sh`、`launchctl kickstart` 或 `pkill -f bot.py`。由於當前執行的 `agy` 子進程是由主 Bot 進程派生，主進程一旦接收重載信號，所有正在執行的子進程與串流管道當場被系統 SIGTERM 斬斷。

**修法**：
1. 在 `protocol.md` 明確嚴禁任務中途自我重啟。
2. 在 `watchdog.py` 增加 `is_agent_active()` 判定，當有任務執行時掛起守護重啟。
3. 在 `bot.py` 記錄執行中狀態標記，若啟動時發現上次異常中斷，第一時間在 Telegram 主動推播中斷警報，不讓使用者乾等。

### 14. Agent「非同步幻想」：許諾稍後自動完成卻終結進程

**症狀**：Agent 在回覆中自信宣稱「我稍後會執行...」、「測試已在背景啟動，稍後會自動完成...」，但隨後再無任何動靜，任務直接爛尾。

**真因**：Telegram Bot 採用 CLI 單回合執行模式（`agy --print`）。LLM 在文字中承諾未來動作且未發起工具調用時，CLI 即判定回合結束並直接退出進程（Exit 0）。背後根本不存在任何常駐定時器或接續線程會替它收尾。

**修法**：在 `protocol.md` 與 `agent_runner.py` 每輪提示詞中強制注入「自主閉環鐵律 (Autonomous Completion Invariant)」——嚴禁未來時態承諾，單回合必須自主連續調用工具執行到底，直到全流程 100% 落地。

### 15. 自動壓縮摘要注入誤觸發自動學習並污染記憶檔

**症狀**：會話超過 100 萬 Token 觸發 Pre-turn 自動壓縮後，使用者僅發送一句 `hi`，系統卻誤把整段 `【前續會話自動壓縮記憶注入】` 摘要當作使用者指正送入背景 `/learn` Reviewer，甚至把摘要內的「嚴禁 / 約束」行寫進 `USER.md` 與跨後端 `user_transcripts`。

**真因**：外層 `run_agent_turn()` 將壓縮摘要包裝進 `current_prompt` 後傳入 `_run_agy_turn()` / `run_opencode_turn()`，底層結束時直接把包裝後的 `prompt`（而非使用者原始輸入 `original_prompt`）交給 `auto_learn_from_turn()`、`monitor_and_extract()` 與 `append_transcript()`。

**修法**：在 `_run_agy_turn()` 與 `run_opencode_turn()` 新增 `raw_user_prompt` 參數並由外層透傳 `original_prompt`；背景記憶抽取、持續學習與滾動對話紀錄一律只消費 `raw_user_prompt`，徹底隔離系統注入層與使用者原始訊息。

---

## 🍏 macOS 權限配置指南（完全無人值守執行）

Telegram Bot 作為後台守護進程運行時，Agent 在執行本機檔案檢索、代碼讀寫、或 Python 開發任務時，常被 macOS 系統級的安全防護（TCC 機制）彈窗攔截。人不在電腦前時，彈窗卡住會導致任務超時中斷。

> [!IMPORTANT]
> **常見授權陷阱**：
> 1. **不要只在彈窗點「允許」**：彈窗只會授權單一資料夾（如桌面），一旦 Agent 搜尋到相簿、下載或日曆，macOS 又會彈出新視窗。
> 2. **不要直接拖入終端執行檔 `python3.14`**：macOS 系統設定會靜默拒絕拖入的 Unix Executable 二進制檔，必須加入真正的應用套件 **`Python.app`**。

### 永久授權步驟：

#### 步驟 1：開啟「完全取用磁碟 (Full Disk Access)」【最核心】
在 Mac 終端執行以下兩行命令：
```bash
# 1. 自動打開 Mac 的「完全取用磁碟」設定窗口
open "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"

# 2. 自動在 Finder 中高亮定位 Python 3.14 的真實應用程式套件
open -R /opt/homebrew/Cellar/python@3.14/3.14.3_1/Frameworks/Python.framework/Versions/3.14/Resources/Python.app
```
* **操作**：直接將彈出 Finder 視窗中高亮選中的 **`Python.app`**（帶有藍黃圖示）拖入打開的「完全取用磁碟」列表中，確認右側開關切換為**開啟（藍色）**。
* *(亦可點擊列表下方的 `+` 號，按快捷鍵 `Cmd + Shift + G`，貼上上述路徑後點擊打開)*。

#### 步驟 2：開啟「輔助功能」與「開發者工具」（選用）
若任務涉及模擬點擊、視窗控制或未簽名二進制調試：
* 「系統設定」->「隱私權與安全性」->「輔助功能 (Accessibility)」：將 `Python.app` 與 `Terminal` 加入並開啟。
* 「系統設定」->「隱私權與安全性」->「開發者工具 (Developer Tools)」：開啟 `Terminal` 與 `Python`。

#### 步驟 3：配置 `sudo` 免密碼（選用，針對 root 任務）
若需允許 Bot 在後台自動執行管理員指令（如安裝全局套件、重載系統服務）：
```bash
echo "$USER ALL=(ALL) NOPASSWD: ALL" | sudo tee /etc/sudoers.d/antigravity-nopasswd
```

完成上述設定後，執行 `./restart.sh` 重啟 Bot 服務，即可享有 100% 免確認的流暢自動化體驗。

---

## 🔄 背景長效運行 (Daemon)

### 方式 A：使用 tmux (推薦)

```bash
tmux new -s agy-bot
cd ~/tg-antigravity-bot
source venv/bin/activate
python bot.py

# 按下 Ctrl + B，然後按 D 鍵即可後台掛起
# 重新進入: tmux attach -t agy-bot
```

### 方式 B：使用 nohup

```bash
nohup python bot.py > bot.log 2>&1 &
```

### 方式 C：使用 macOS Launchd 服務（開機自啟）

建立 `~/Library/LaunchAgents/com.antigravity.tgbot.plist`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.antigravity.tgbot</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/my/tg-antigravity-bot/venv/bin/python</string>
        <string>/Users/my/tg-antigravity-bot/bot.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/Users/my/tg-antigravity-bot</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/Users/my/tg-antigravity-bot/bot_stdout.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/my/tg-antigravity-bot/bot_stderr.log</string>
</dict>
</plist>
```

啟用服務：
```bash
launchctl load ~/Library/LaunchAgents/com.antigravity.tgbot.plist
```

---

## 🤝 參考與致謝
- [NousResearch / hermes-agent](https://github.com/nousresearch/hermes-agent) — 參考其優異的 Telegram Gateway 平台設計、MarkdownV2 轉換與分段容錯邏輯。
- [Google Antigravity](https://antigravity.google) — 提供強大的全功能 AI 代理與程式設計工具鏈。

# 專案術語表

本術語表定義 DingtalkAgentX 文件體系中使用的標準術語 (canonical terms) 。撰寫或維護本專案的繁體中文技術文件時，同一概念應維持同一首選術語，避免以同義詞任意替換；程式碼識別符號、設定鍵名、API 路徑、命令與檔案名稱維持原始拼寫並以行內程式碼呈現。

## 專案與系統名稱

| 術語 | 英文或原始寫法 | 說明與使用約定 |
| --- | --- | --- |
| DingtalkAgentX | `DingtalkAgentX` | 本專案於 GitHub 儲存庫與 `README.md` 的正式名稱。正文優先使用此名稱。 |
| DingAgentX | `DingAgentX` | 程式碼註解、Web 控制台標題、`/api/meta` 回應與 CLI 說明文字中出現的系統識別名稱。引用介面標題或 API 回應原文時保留此寫法。 |
| 釘釘 | DingTalk | 目標即時通訊平台。 |
| Web 控制台 | Web Console | 執行 `python -m dingtalkx.web` 啟動的本機網頁管理介面，預設監聽 `http://127.0.0.1:8770`。 |

## 協定與連線

| 術語 | 英文或原始寫法 | 說明與使用約定 |
| --- | --- | --- |
| LWS | `lws` / LWS | 釘釘桌面用戶端底層加密長連線傳輸協定，採用 X25519 密鑰交換與 ChaCha20-Poly1305 記錄層加密。 |
| LWP | `LWP` | 執行於 LWS 加密通道之上的類 HTTP 文本訊框應用層協定，用於 RPC 請求、回應與伺服器推送。 |
| 長連線 | Persistent Connection | 透過 `LwpClient` 與釘釘伺服器維持的單條持續連線，搭配 42 秒週期心跳維持連線有效。 |
| 訊框 | Frame | LWP 協定的單一請求、回應或推送資料單元，由起始行、標頭區與主體 (body) 組成，標頭與主體以 `\n\n` 分隔。 |
| 標頭設定檔 | Header Profile | `dingtalkx/lwp/wire.py` 定義的固定標頭集合與順序規範，例如 `login`、`reg_small`、`warm`、`hb_cold`、`hb_bare`。 |
| 客戶端版本 | `edition` (`cn` / `global`) | 區分中國版釘釘 (`cn`，杭州機房) 與 DingTalk 國際版 (`global`，新加坡機房 `SGUNIT` 與海外 UA 標記) 的連線設定，持久化於帳號 `meta.json`。 |
| 裝置識別碼 | `did` / Device ID | 32 位元十六進位字串，用於標識 LWP 連線裝置。Web 控制台每次掃碼登入會隨機產生。 |
| 工作階段註冊 | `/reg` | 登入取得 `oauth_k1:` 存取權杖後，向伺服器送出 `/reg` 請求將帳號身分綁定至目前長連線的程序。 |
| 推送確認 | Push ACK | 收到伺服器 `/s/` 推送訊框後回傳的確認訊框；未回傳確認可能導致伺服器中斷連線。 |

## 帳號、會話與訊息

| 術語 | 英文或原始寫法 | 說明與使用約定 |
| --- | --- | --- |
| 帳號 | Account | 登入至本專案的釘釘使用者單位，以 4 至 20 位純數字 `uid` 作為識別碼，對應獨立目錄 `~/.dingtalkx/accounts/<uid>/`。 |
| 登入憑證 | Credentials | 掃碼確認後由伺服器回傳的驗證資料包 (`AuthCredentials`) ，包含 `access_token`、`access_token2`、`expired_time` 與 `uid` 等資訊。 |
| 監聽器 | Listener / `DingListener` | 管理單一帳號長連線生命週期、斷線重連、心跳、推送解碼、自動回覆與 Agent 派發的核心執行單元。 |
| 會話 | Conversation / Chat | 釘釘中的單一私聊或群組對話，以 `conversation_id`（常簡稱 `cid`）識別。 |
| 訊息記錄 | Message Log | 儲存於 `~/.dingtalkx/messages.jsonl` 的本機 JSON Lines 檔案，記錄所有帳號收發的訊息流水。 |
| 積壓訊息 | Backlog Message | 訊息時間早於監聽器啟動時間超過 300 秒 (`BACKLOG_SKIP_MS = 300_000`) 的歷史推送訊息。系統僅記錄不觸發自動回覆或 Agent。 |

## Agent 與自動化功能

| 術語 | 英文或原始寫法 | 說明與使用約定 |
| --- | --- | --- |
| Coding Agent | Coding Agent / Agent | 由本專案以子行程方式呼叫的本機 AI 程式開發代理工具，目前支援 Claude Code (`claude`) 與 Codex (`codex`) 。 |
| Agent 後端 | Agent Backend | `settings.json` 中 `agent_backend` 指定的執行引擎，可選 `claude`、`codex` 或 `none`。 |
| 派發器 | Dispatcher / `AgentDispatcher` | 負責依觸發條件篩選訊息、管理各會話先進先出 (FIFO) 佇列、組裝提示詞並呼叫 Agent 後端的元件。 |
| Agent 會話上下文 | Agent Session Context | Agent 在特定 `session_key` 下持續保留的對話脈絡，對應 Claude Code 的 `--session-id` / `--resume` 或 Codex 的 `thread_id`，映射記錄於 `agent_sessions.json`。 |
| 自動回覆規則 | Auto-Reply Rule (`rules`) | 以觸發詞完全比對訊息文字並回覆固定內容的規則；派發優先順序高於 Coding Agent。 |
| 觸發條件 | Trigger Condition (`triggers`) | 決定哪些未命中自動回覆規則的訊息可進入 Agent 佇列的過濾條件，包括前綴、關鍵字、私聊開關、群組 `@` 提及、會話名單與發送者名單。 |
| 長期記憶 | Long-Term Memory | 每個帳號獨立維護的 `memory.md` 檔案，各條目以 `\n§\n` 分隔，全帳號所有會話共用，總字數上限為 2000 字。 |
| 記憶回顧 | Memory Review | 彙整帳號最近 24 小時（最多最後 500 則）聊天記錄並交由 Agent 整理更新 `memory.md` 的流程，過程中不對外發送訊息。 |
| 排程任務 | Scheduled Task | 儲存於帳號目錄 `tasks.json` 的定時任務，支援延遲執行 (`--in`) 、指定時間 (`--at`) 與每日重複 (`--daily`) 三種模式；到點後交由建立該任務的會話 Agent 處理。 |

## 常用技術用詞統一規範

為保持全套文件一致性，正文中統一採用以下臺灣繁體中文技術用語：

- 使用「預設」，不使用 `默認`。
- 使用「設定」，不使用 `配置`。
- 使用「介面」或「API」，不使用 `接口`。
- 使用「欄位」，不使用 `字段`。
- 使用「快取」，不使用 `緩存`。
- 使用「呼叫」，不使用 `調用`。
- 使用「搜尋」，不使用 `搜索`。
- 使用「帳號」，不使用 `賬號`。
- 使用「登入」，不使用 `登錄` 或 `登陸`。
- 使用「記錄」指稱系統與訊息紀錄；引用 Web 控制台現有介面標籤原文時，以直角引號呈現並視需要補註繁體說明。

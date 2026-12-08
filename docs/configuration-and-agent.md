# 設定參考與 Agent 整合指南

本文件詳細說明 DingtalkAgentX 的 Web 控制台功能、`settings.json` 完整參數規格、Coding Agent 後端整合機制、訊息觸發過濾順序、長期記憶與排程任務運作方式。本文件適用於進行帳號設定與自動化規則調校的導入人員與維運人員。

## Web 控制台分頁總覽

啟動 `python -m dingtalkx.web` 後，透過瀏覽器開啟 `http://127.0.0.1:8770` 即可操作單頁式 Web 控制台。介面採用 Hash 路由，提供以下主要頁面：

| 路由 | 介面分頁 | 主要功能 |
| --- | --- | --- |
| `#/home` | 首頁 | 顯示專案簡介、功能說明與快速啟動命令；尚未登入任何帳號時作為預設入口。 |
| `#/accounts` | 全部帳號 | 檢視所有已登入帳號狀態、新增掃碼帳號、批次啟動或停止、刪除帳號。 |
| `#/a/<uid>/overview` | 概覽 | 檢視帳號收發總數、近 7 天分組柱狀圖、Agent 佇列狀態（處理中與排隊數）、排程任務清單與最近 20 筆訊息，並提供啟動、停止與重啟控制。 |
| `#/a/<uid>/chats` | 聊天記錄 | 瀏覽會話列表（帳號運行中優先整合伺服器全量會話列表）、全文搜尋本機訊息與會話標題、手動發送訊息、切換單一會話的 Agent 啟用開關、重置該會話的 Agent 上下文。 |
| `#/a/<uid>/memory` | 記憶 | 檢視長期記憶條目與 2000 字容量進度條、新增/編輯/刪除條目、觸發「立即回顾」整理最近 24 小時聊天內容。 |
| `#/a/<uid>/settings` | 設定 | 管理帳號資料刷新、隨控制台自動啟動 (`autostart`) 、客戶端版本 (`cn` / `global`) 、Coding Agent 後端與參數、觸發條件、關鍵字自動回覆規則與刪除帳號。 |
| `#/a/<uid>/logs` | 記錄（「日志」） | 即時輪詢顯示該帳號最近 400 筆記憶體運作記錄（包含連線、收發、規則命中、Agent 派發與錯誤訊息）。 |

介面支援淺色與深色主題切換，主題偏好儲存在瀏覽器 `localStorage` 的 `dx-theme` 鍵值，亦可於 URL 加上 `?theme=dark` 或 `?theme=light` 覆寫。

## 帳號設定檔規格 (`settings.json`)

每個帳號的設定儲存於 `~/.dingtalkx/accounts/<uid>/settings.json`，可透過 Web 控制台「设置」分頁或 `PUT /api/accounts/{id}/settings` 修改。

### 頂層設定欄位

| 欄位鍵名 | 型別 | 預設值 | 生效時機 | 說明與限制 |
| --- | --- | --- | --- | --- |
| `autostart` | `boolean` | `false` | 下次啟動 Web 控制台時 | 設為 `true` 時，Web 控制台啟動 (`on_startup`) 會自動啟動此帳號的監聽器。 |
| `agent_backend` | `string` | `"none"` | 須重啟帳號 | 指定 Coding Agent 後端。允許值：`"claude"`（Claude Code）、`"codex"`（Codex）、`"none"`（僅收發與記錄，不生成回覆）。 |
| `agent_model` | `string \| null` | `null` | 須重啟帳號 | 指定 Agent 使用的模型名稱。`claude` 留空時會自動以 `sonnet` 作為兜底參數；`codex` 留空時不傳入 `-m`，由 `codex` CLI 採用本機預設模型。 |
| `agent_timeout` | `integer` | `0` | 須重啟帳號 | 單次 Agent 執行逾時時間，單位為秒。`0` 表示不限制執行時間；超過時限會強制終止整個子行程樹。 |
| `workdir` | `string \| null` | `null` | 須重啟帳號 | Agent 子行程的執行工作目錄 (`cwd`) 。留空時繼承 Web 控制台行程的目前工作目錄。若填入不存在的目錄路徑，Agent 呼叫會直接跳過並回傳空結果。 |
| `context_scope` | `string` | `"chat"` | 須重啟帳號 | 控制 Agent 上下文隔離粒度。`"chat"` 表示每個會話 (`conversation_id`) 各自獨立；`"global"` 表示整個帳號所有會話共用單一上下文。Web 控制台介面目前未提供此欄位表單，須透過 API 或手動編輯 `settings.json` 調整。 |
| `system_prompt` | `string \| null` | `null` | 須重啟帳號 | 自訂人設或系統提示詞。留空時使用 `dispatcher.py` 內建預設 `INSTRUCTIONS`。 |
| `memory_enabled` | `boolean` | `false` | 須重啟帳號 | 設為 `true` 時，於會話首輪或長期記憶變動時將 `<memory>` 區塊注入提示詞；同時也是觸發記憶回顧的前置條件。 |
| `triggers` | `object` | `{}` | 須重啟帳號 | Agent 訊息觸發過濾條件物件，詳細子欄位見下表。 |
| `rules` | `array` | `[]` | 立即熱套用 | 固定關鍵字自動回覆規則陣列。透過 Web 控制台或 `PUT /api/accounts/{id}/settings` 更新 `rules` 時，系統會即時呼叫 `DingListener.set_rules()` 套用並同步寫入 `rules.json`。 |

### 觸發條件欄位 (`triggers`)

| 欄位鍵名 | 型別 | 預設值 | 說明 |
| --- | --- | --- | --- |
| `prefix` | `string \| null` | `null` | 觸發前綴（例如 `"/ai"`）。有值時，訊息去除前後空白後必須以此字串開頭才會觸發。 |
| `keywords` | `array[string]` | `[]` | 關鍵字清單。非空時，訊息內容必須包含清單中至少一個關鍵字才會觸發。 |
| `dm_enabled` | `boolean` | `true` | 私聊觸發開關。設為 `false` 時略過非群組會話訊息。 |
| `group_only` | `boolean` | `false` | 僅處理群組訊息開關。設為 `true` 時略過非群組會話訊息。Web 控制台介面目前未單獨顯示此開關。 |
| `group_at_only` | `boolean` | `false` | 群組僅被 `@` 提及時觸發。設為 `true` 時，群組訊息正文必須包含 `@` 字元才會觸發。 |
| `include_chats` | `array[string]` | `[]` | 允許觸發的會話 ID 白名單。為空表示不限；非空時僅清單內的會話可觸發。 |
| `exclude_chats` | `array[string]` | `[]` | 禁止觸發的會話 ID 黑名單。清單內的會話一律略過。Web 控制台「聊天记录」頁的單會話 Agent 開關會讀寫 `include_chats` 與 `exclude_chats`。 |
| `include_senders` | `array[string]` | `[]` | 允許觸發的發送者 UID 白名單。為空表示不限；非空時名單外發送者會被拒絕 (`denied`) 並寫入記錄。 |
| `exclude_senders` | `array[string]` | `[]` | 封鎖的發送者 UID 黑名單。清單內發送者的訊息一律略過。 |

### 自動回覆規則欄位 (`rules[]`)

每條自動回覆規則為一個 JSON 物件：

| 欄位鍵名 | 型別 | 預設值 | 說明 |
| --- | --- | --- | --- |
| `id` | `string` | 隨機 8 字元 | 規則識別碼；省略時自動由英數字與 `@#$` 隨機產生。 |
| `trigger` | `string` | 必填 | 觸發詞。比對方式為去除前後空白後的**完全比對** (`text.strip() == trigger.strip()`) 。 |
| `reply` | `string` | `""` | 命中觸發詞時自動回覆的固定文字內容。 |
| `enabled` | `boolean` | `true` | 是否啟用該條規則。 |

### 設定檔範例

```json
{
  "autostart": true,
  "agent_backend": "claude",
  "agent_model": "sonnet",
  "agent_timeout": 300,
  "workdir": "/data/workspace/my-project",
  "context_scope": "chat",
  "system_prompt": "你是專案研發助理，請簡潔回答並先給結論。",
  "memory_enabled": true,
  "triggers": {
    "prefix": null,
    "keywords": [],
    "dm_enabled": true,
    "group_only": false,
    "group_at_only": true,
    "include_chats": [],
    "exclude_chats": [],
    "include_senders": ["12345678"],
    "exclude_senders": []
  },
  "rules": [
    {
      "id": "a1B2c3D4",
      "trigger": "ping",
      "reply": "pong",
      "enabled": true
    }
  ]
}
```

> [!NOTE]
> - 帳號所屬的客戶端版本 (`edition`: `"cn"` 或 `"global"`) 儲存於 `~/.dingtalkx/accounts/<uid>/meta.json` 而非 `settings.json`，於掃碼登入成功時自動寫入；若需修正升級前建立的歷史帳號版本，可於「设置 → 账号 → 客户端版本」切換並重啟帳號。
> - 在「聊天记录」頁透過單會話 Agent 開關呼叫 `PUT /api/accounts/{id}/chats/{chat}/agent` 時，後端僅更新磁碟上的 `settings.json`。由於運行中的 `DingListener` 在啟動時讀取設定快照至記憶體，若帳號已在運行中，變更後須重啟帳號以確保過濾行為同步更新。

## 訊息派發與過濾判定順序

監聽器收到新推送訊息且確認非重複、非積壓訊息（時間未早於監聽器啟動時間超過 300 秒）後，依以下嚴格順序判定處理路徑：

1. **自動回覆規則優先**：依序掃描 `DingListener.rules`，若遇到啟用中且 `text.strip() == rule.trigger.strip()` 的規則，立即標記該訊息已讀 (`updateToViewV2`) 並送出固定回覆 `rule.reply`，結束流程，不再進入 Agent。
2. **進入 `AgentDispatcher`**：僅限 `direction == "in"` 且未命中規則的訊息會提交至派發器。排程任務 (`_task`) 與記憶回顧 (`_review`) 會略過觸發過濾直接排隊。
3. **執行 `AgentDispatcher.check()` 依序檢查**：
   - 發送者 UID 等於帳號自身 UID -> `skip`（避免觸發自己發出的訊息回執）。
   - 設定了 `prefix`，但訊息不以 `prefix` 開頭 -> `skip`。
   - 非群組會話且 `dm_enabled` 為 `false` -> `skip`。
   - `group_only` 為 `true` 且非群組會話 -> `skip`。
   - `include_chats` 非空且會話 ID 不在清單中 -> `skip`。
   - `exclude_chats` 非空且會話 ID 在清單中 -> `skip`。
   - `exclude_senders` 非空且發送者 UID 在清單中 -> `skip`。
   - `keywords` 非空且訊息未包含任一關鍵字 -> `skip`。
   - `group_at_only` 為 `true`、屬於群組會話且訊息未包含 `@` -> `skip`。
   - `include_senders` 非空且發送者 UID 不在清單中 -> `denied`（記錄 `名单外发送者` 並略過）。
   - 以上全部通過 -> `ok`，投遞至對應 `session_key` 的 FIFO 佇列。

> [!WARNING]
> **私聊與群組會話 ID 判定注意**：`dispatcher.py` 目前以 `is_group = ':' in cid` 作為群組判斷依據（見程式碼註解與實作），若目標釘釘帳號的私聊會話 ID 格式亦包含冒號（如 `小uid:大uid`），會影響 `dm_enabled`、`group_only` 與 `group_at_only` 的判定結果。相關技術細節請見 [安全模型、風險限制與疑難排解](security-and-troubleshooting.md#已知實作限制與邊界行為) 。

## Coding Agent 整合機制

`dingtalkx/agent.py` 將本機已安裝的 Coding Agent CLI 包裝為統一的 `AgentBackend` 介面。

### 支援的後端與實際執行命令

| 後端名稱 (`agent_backend`) | 執行檔 | 實際組合之子行程命令 | 輸出解析與會話延續方式 |
| --- | --- | --- | --- |
| `claude` | `claude` | `claude -p --dangerously-skip-permissions --model <agent_model\|sonnet> [--session-id <uuid> \| --resume <uuid>]` | 首次以 UUIDv5 產生的 `--session-id` 啟動，成功後標記 `started: true`，後續改用 `--resume`。直接讀取 `stdout` 去除首尾空白作為回覆正文。 |
| `codex` | `codex` | 首次：`codex exec --json --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox [-m <agent_model>] -`<br/>後續：`codex exec resume --json --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox [-m <agent_model>] <thread_id> -` | 逐行解析 `stdout` 的 JSON Lines 事件：從 `thread.started` 取得並儲存 `thread_id`；從 `item.completed` 且 `item.type == "agent_message"` 擷取最終回覆正文。會話鍵加上 `codex\|` 前綴以與 Claude 區隔。 |
| `none` | 無 | 不啟動任何子行程 | `NullBackend` 直接回傳空字串，帳號僅進行訊息收發、入庫與固定規則回覆。 |

### 子行程執行環境與上下文管理

- **環境變數注入**：每次啟動 Agent 子行程時，系統在繼承現有 `os.environ` 基礎上注入三個環境變數：
  - `DINGTALKX_AGENT=1`：標識目前處於 Agent 子行程中（影響 `ding task add` 的 `created_by` 欄位標記為 `agent`）。
  - `DINGTALKX_ACCOUNT=<account_id>`：目前處理的釘釘帳號 UID，供子行程內執行 `ding.py` 時自動帶入帳號。
  - `DINGTALKX_CHAT_ID=<chat_id>`：目前會話 ID，供子行程內執行 `ding task add` 未指定 `--chat` 時自動綁定回目前會話。
- **每會話獨立 FIFO 佇列**：`SessionWorker` 為每個 `session_key` 建立獨立 `asyncio.Queue`，同一會話內的多則訊息嚴格循序處理，不併發執行、不遺失訊息，也不合併批次。
- **會話重置與首輪失敗恢復**：
  - 呼叫 `POST /api/accounts/{id}/chats/{chat}/reset` 或點擊控制台會話標題列的重置按鈕時，系統會中斷進行中的工作、清空排隊佇列、重置 `agent_sessions.json` 中的 Session ID（改用新 UUIDv4 且 `started: false`），並清除該會話已讀記憶快取 (`memory_seen`) 。
  - 若某會話在「首輪」呼叫時發生逾時、非零結束碼或取消，`_abandon_first_turn()` 會自動替換為全新的未啟動 Session ID，避免下次啟動時嘗試續接不存在的無效會話。
  - 逾時或取消時，`_kill_tree()` 會連同整個子行程樹一併終止（Windows 使用 `taskkill /F /T /PID`，Linux/macOS 使用 `os.killpg(..., SIGKILL)`）。

### 提示詞格式

一般聊天訊息送交 Agent 時，`AgentDispatcher.build_prompt()` 依以下結構組裝文字並透過 `stdin` 傳入：

```xml
<!-- 若啟用 memory_enabled 且記憶尚未注入或已變更，最上方附加 <memory>...</memory> 區塊 -->
<message>
  <chat id="conversation_id" name="發送者暱稱"/>
  <sender id="sender_uid" name="發送者暱稱"/>
  <msg_id>訊息ID</msg_id>
  <time>2026-12-08 18:00:00</time>
  <content>訊息文字內容</content>
</message>

<system_prompt 或預設 INSTRUCTIONS>
<OUTPUT_RULES：不需要回覆就直接結束，不要輸出思考過程，只輸出回覆正文>
<SEND_HELP：說明直接輸出正文即會代發，並附 ding memory 與 ding task 用法提示>
```

若 Agent 判斷不需回覆（例如機器人間客套寒暄），只要輸出空字串即可靜默結束，控制台不會對外發送任何訊息。

## 長期記憶與記憶回顧

長期記憶 (`dingtalkx/memory.py`) 讓同一釘釘帳號下的所有會話共用持久化事實（例如人物背景、偏好、約定與待辦事項）。

- **儲存格式**：檔案位於 `~/.dingtalkx/accounts/<uid>/memory.md`，每條記憶之間以 `\n§\n` 分隔（文字內的 `§` 字元與多餘空白在寫入前會自動正規化為單一空白）。寫入採先寫 `.tmp` 暫存檔再以 `os.replace` 原子替換。
- **容量上限**：單一帳號所有記憶條目的總字數上限為 `2000` 字 (`MEMORY_LIMIT = 2000`) 。新增或修改後若總字數超過上限，操作會被拒絕並回傳錯誤，須先刪除或精簡舊條目。不允許新增完全重複的條目或空內容。
- **注入最佳化**：為節省 Token，派發器在記憶體中以 `memory_seen[session_key]` 快取上次注入的 `<memory>` 完整文字；只有在該會話首次執行或記憶內容有變動時，才會在提示詞前段附上記憶區塊。
- **記憶回顧**：
  - **前置條件**：帳號必須已開啟 `memory_enabled`、已設定非 `none` 的 `agent_backend`，且帳號監聽器處於運行中狀態。
  - **執行行為**：透過 Web 控制台「记忆」頁點擊「立即回顾」（或呼叫 `POST /api/accounts/{id}/memory/review`），系統篩選過去 24 小時（86400 秒）內的本機訊息流水（最多取最後 500 則），連同現有記憶與 `REVIEW_PROMPT` 交給 Agent 以獨立會話鍵 `_review` 執行，指示 Agent 使用 `ding memory add/edit/rm` 整理記憶且不向任何人發送訊息。完成後於 `meta.json` 記錄 `memory_review_last` 時間。

## 排程任務機制

排程任務 (`dingtalkx/tasks.py`) 允許使用者或 Agent 預約未來時間點，在原會話脈絡下自動喚醒 Agent 執行工作。

- **儲存與掃描**：任務儲存於 `~/.dingtalkx/accounts/<uid>/tasks.json`（按 `run_at` 與 `id` 排序）。帳號監聽器運行期間，每 20 秒掃描一次到期任務。
- **三種時間模式**：
  - **相對延遲 (`--in`)**：例如 `30m`、`2h`、`1d`，支援單位 `s`、`m`、`min`、`分钟`、`h`、`小时`、`d`、`天`（一次性任務，`kind = "once"`）。
  - **指定時間 (`--at`)**：支援 `HH:MM`（若今天時間已過自動排至明天）、`YYYY-MM-DD HH:MM`、`YYYY-MM-DDTHH:MM`、`YYYY-MM-DD HH:MM:SS`、`MM-DD HH:MM`（過去時間會被拒絕；`kind = "once"`）。
  - **每日重複 (`--daily`)**：格式 `HH:MM`（例如 `09:00`，`kind = "daily"`），每次觸發時自動將 `run_at` 順延至下一個排程時間點。
- **觸發行為**：任務到點時，系統將任務封裝為 `<task><chat id="..."/><content>...</content></task>`，投入建立該任務之 `chat_id` 對應的會話佇列。若 Agent 輸出非空正文，控制台即代發至該會話；若輸出為空則不發送訊息。
- **離線錯過處理**：排程任務僅在帳號處於運行狀態時才會觸發。若帳號停機期間錯過原定執行時間：
  - 一次性任務 (`once`) 延遲超過 1 小時 (`LATE_LIMIT = 3600` 秒) 時，系統於恢復運行後自動判定為過期 (`expire`) 並刪除，不再補執行。
  - 一次性任務延遲在 1 小時以內時，於恢復運行後立即補執行。
  - 每日重複任務 (`daily`) 會於恢復運行後觸發執行並重新計算下次 `run_at` 至未來最近的排程時間。

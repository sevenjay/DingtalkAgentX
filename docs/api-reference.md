# Web 控制台 API 與程式介面參考

本文件記錄 DingtalkAgentX Web 控制台 (`dingtalkx/web.py`) 提供的 36 個本機 HTTP REST API 端點，以及供 Python 開發者直接呼叫的 `DingTalkApi` (`dingtalkx/api.py`) 介面總覽。本文件適用於進行前端整合、外部自動化串接或協定擴充的開發者。

## 基本連線與回應約定

- **預設位址**：`http://127.0.0.1:8770`（透過 `python -m dingtalkx.web --port <port>` 指定連接埠）。
- **網路存取範圍**：預設僅繫結本機環回位址 `127.0.0.1`，不啟用身分驗證 (`auth_required: false`) 。
- **資料格式**：除頭像端點回傳圖片二進位資料外，所有請求主體與回應均採用 `application/json` (UTF-8) 。
- **路徑參數 `{id}`**：多數端點的 `{id}` 為帳號純數字 UID（4 至 20 位數字）；登入輪詢與取消端點的 `{id}` 則為 `POST /api/accounts/add` 回傳的暫存鍵值 `pending_<epoch_ms>`。

### 狀態碼與錯誤回應格式

顯式處理的錯誤回應採用統一 JSON 結構：`{"error": "<錯誤說明>"}`。

| HTTP 狀態碼 | 語義說明 | 常見觸發情境與復原方式 |
| --- | --- | --- |
| `200` | 請求成功 | 操作已完成並回傳結果。注意部分伺服器即時查詢端點（如 `history`、`members`、`info`）在帳號未運行時仍回傳 HTTP `200`，並於回應主體包含 `"error": "listener not running"`。 |
| `400` | 請求參數有誤 | 不支援的 `edition` 值、長期記憶內容為空、重複、編號無效或超出 2000 字上限，或任務編號 `tid` 非整數。依錯誤訊息修正輸入後重試。 |
| `404` | 找不到對應資料 | 頭像快取與遠端皆無法取得、查詢不存在的登入 `pending_*` 鍵值，或 `PUT /api/accounts/{id}/edition` / `PUT /api/accounts/{id}/chats/{chat}/agent` 指定的帳號不存在。確認帳號 UID 或鍵值是否正確。 |
| `409` | 狀態衝突 | 執行需在線的操作（傳送訊息、刷新資料、記憶回顧）時帳號監聽器未處於運行中，或記憶回顧未滿足前置條件（未開啟記憶、未設 Agent 後端或 Agent 回傳空結果）。先啟動帳號並補齊設定後再重試。 |
| `500` | 伺服器內部錯誤 | 現行實作未註冊全域錯誤中介層，除顯式捕捉 `NotFound` 的端點外，傳入不存在的帳號 UID 或已失效的登入 `pending_` 鍵值會拋出未攔截例外。先透過 `GET /api/accounts` 確認有效帳號清單。 |

### 帳號與登入狀態詞對照

| 狀態值 | 所屬領域 | 中文語義 |
| --- | --- | --- |
| `no_login` | 帳號狀態 | 尚未登入（無有效權杖） |
| `stopped` / `idle` | 帳號狀態 | 已停止 |
| `login_flow` | 帳號狀態 | 掃碼登入流程進行中 |
| `connecting` | 帳號狀態 | 正在建立 LWS 連線與 `/reg` 註冊 |
| `running` | 帳號狀態 | 運行中（連線與監聽正常） |
| `reconnecting` | 帳號狀態 | 斷線重連中（每 5 秒重試一次） |
| `error` | 帳號狀態 | 執行異常 |
| `pending` | 掃碼流程狀態 | 等待掃描 QR Code |
| `scanned` | 掃碼流程狀態 | 已掃碼，等待手機確認 |
| `success` | 掃碼流程狀態 | 登入成功，已建立帳號目錄 |
| `failed` | 掃碼流程狀態 | 登入失敗（檢視 `message` 欄位） |
| `cancelled` | 掃碼流程狀態 | 登入流程已取消 |

---

## 系統中繼資料與執行環境

### `GET /api/meta`

取得控制台系統資訊、預設客戶端版本與可用版本清單、支援的 Agent 後端安裝狀態與伺服器時間。

- **回應範例** (`200`)：

  ```json
  {
    "name": "DingAgentX",
    "version": "0.2.0",
    "platform": "dingtalk",
    "default_edition": "cn",
    "editions": [
      {"id": "cn", "label": "钉钉（中国版）", "short_label": "中国版", "region": "cn"},
      {"id": "global", "label": "DingTalk（国际版）", "short_label": "国际版", "region": "sg"}
    ],
    "backends": [
      {"id": "claude", "label": "Claude Code", "installed": true},
      {"id": "codex", "label": "Codex", "installed": false},
      {"id": "none", "label": "不接入 agent(仅收发)", "installed": true}
    ],
    "server_time": 1796725600.12,
    "auth_required": false
  }
  ```

### `GET /api/runtimes`

偵測本機各 Agent CLI 工具的安裝狀態與版本字串（對已安裝之執行檔執行 `<binary> --version`，逾時 8 秒）。

- **回應結構** (`200`)：物件陣列，每項包含 `id` (`string`) 、`label` (`string`) 、`installed` (`boolean`) 、`version` (`string`) 。

---

## 帳號管理與掃碼登入

| 方法 | 路徑 | 說明與請求/回應要點 |
| --- | --- | --- |
| `GET` | `/api/accounts` | 列出所有已登入帳號摘要陣列。每項包含 `id`、`name`、`edition` (`"cn"\|"global"`) 、`edition_saved` (`boolean`) 、`state`、`error`、`company`、`avatar`、`backend`、`memory`、`queue` (`{busy, queued}`) 、`created`。 |
| `POST` | `/api/accounts/add` | 發起新的掃碼登入流程。可選傳入 JSON 主體 `{"edition": "cn"\|"global"}` 或查詢參數 `?edition=...`（省略時沿用 `default_edition`）；回傳 `{"account_id": "pending_<epoch_ms>", "state": "pending", "edition": "..."}`。傳入非法 `edition` 回傳 `400`。 |
| `GET` | `/api/accounts/{id}/login/status` | 查詢掃碼登入進度。`{id}` 為 `pending_*` 鍵值；回傳 `{"account_id": "<成功後為uid>", "state": "...", "message": "...", "qr": "data:image/png;base64,...", "edition": "..."}`。鍵值不存在回傳 `404`；狀態為 `success` 時系統會自動清除記憶體中的暫存流程。 |
| `DELETE` | `/api/accounts/{id}/login` | 取消進行中的掃碼流程並關閉其連線。回傳 `{"ok": true}`。 |
| `GET` | `/api/accounts/{id}` | 取得單一帳號完整詳情，包含 `id`、`name`、`uid`、`nick`、`did`、`edition`、`edition_saved`、`avatar`、`company`、`mobile`、`token_expired`、`state`、`error`、`queue` 與 `settings`。 |
| `PUT` | `/api/accounts/{id}/edition` | 更新並持久化帳號 `meta.json` 中的客戶端版本。請求主體為 `{"edition": "cn"\|"global"}`；成功回傳 `{"id": "<uid>", "edition": "...", "needs_restart": true\|false}`。修改後須重啟帳號生效；無效 `edition` 回傳 `400`，帳號不存在回傳 `404`。 |
| `DELETE` | `/api/accounts/{id}` | 停止帳號監聽器、刪除 `~/.dingtalkx/accounts/<uid>/` 目錄並清除記憶體記錄桶（保留共用 `messages.jsonl`）。此操作不可撤銷；回傳 `{"ok": true}`。 |
| `POST` | `/api/accounts/{id}/start` | 啟動帳號監聽器。若監聽器已在運行則維持現狀；回傳 `{"id": "<uid>", "state": "..."}`。 |
| `POST` | `/api/accounts/{id}/stop` | 停止帳號監聽器並關閉其 `AgentDispatcher` 與 LWP 連線；回傳 `{"id": "<uid>", "state": "stopped"}`。 |
| `POST` | `/api/accounts/{id}/restart` | 依序執行停止與重新啟動；回傳 `{"id": "<uid>", "state": "..."}`。 |
| `POST` | `/api/accounts/{id}/profile/refresh` | **前置條件**：帳號監聽器須處於運行中，否則回傳 `409`。呼叫 `getMyUserProfileExtension` 刷新帳號資料並更新 `meta.json`，成功時回傳最新帳號詳情。 |

---

## 設定與執行記錄

### `GET /api/accounts/{id}/settings`

讀取帳號 `~/.dingtalkx/accounts/<uid>/settings.json` 完整物件；檔案不存在時回傳 `{}`。

### `PUT /api/accounts/{id}/settings`

以淺層合併 (`{**old, **body}`) 更新帳號設定並寫回 `settings.json`。

- **請求主體**：JSON 物件，包含欲更新的欄位（完整欄位定義見 [設定參考與 Agent 整合指南](configuration-and-agent.md#帳號設定檔規格-settingsjson) ）。
- **熱套用與重啟行為**：
  - 若請求主體包含 `rules` 陣列且帳號監聽器運行中，系統會即時套用新規則並同步寫入 `rules.json`。
  - 其他設定項（如 `agent_backend`、`agent_model`、`workdir`、`triggers`、`memory_enabled`）須呼叫 `POST /api/accounts/{id}/restart` 才會生效。
- **成功回應** (`200`)：合併後的完整設定物件。

### `GET /api/accounts/{id}/logs`

輪詢取得帳號記憶體環形記錄（上限 400 筆）。

- **查詢參數**：
  - `since` (`integer`, 選填, 預設 `0`)：僅回傳 `seq` 大於此數值的記錄項目。
- **成功回應** (`200`)：`{"logs": [{"seq": 1, "time": "HH:MM:SS", "level": "INFO", "text": "..."}]}`。

---

## 會話、訊息與聯絡人

| 方法 | 路徑 | 查詢參數或請求主體 | 說明與回應要點 |
| --- | --- | --- | --- |
| `GET` | `/api/accounts/{id}/chats` | 無 | 取得會話清單。帳號運行中時優先呼叫伺服器 `listNewestExtV3` 整合本機收發計數（含 `open_cid`、`unread`、`server_last_ts`、`members`）；離線或遠端查詢失敗時回退為本機 `messages.jsonl` 最近 2000 筆聚合結果。 |
| `GET` | `/api/accounts/{id}/chats/{chat}/messages` | `limit` (`int`, 預設 `200`) | 讀取指定會話的本機訊息記錄。回傳 `{"messages": [...], "title": "..."}`。 |
| `GET` | `/api/accounts/{id}/chats/{chat}/history` | `count` (`int`, 預設 `20`, 上限 `100`)、`anchor` (`int`, 選填訊息 ID)、`pages` (`int`, 預設 `5`, 上限 `20`) | 呼叫伺服器 `listMessagesPagination` 向前拉取雲端歷史訊息。省略 `anchor` 時先查詢 `getByIdUnlimited` 取得最新訊息 ID 作為起點。回傳 `{"messages": [...], "count": N}`；監聽器未運行時回傳 HTTP `200` 及 `{"messages": [], "error": "listener not running"}`。 |
| `GET` | `/api/accounts/{id}/chats/{chat}/members` | `offset` (`int`, 預設 `0`, 下限 `0`)、`count` (`int`, 預設 `100`, 上限 `500`) | 呼叫伺服器 `listMembers` 取得群組成員列表（`uid`、`role`、`nick`、`join_ts`）。監聽器未運行時回傳 HTTP `200` 及 `{"members": [], "error": "listener not running"}`。 |
| `GET` | `/api/accounts/{id}/chats/{chat}/info` | 無 | 呼叫伺服器 `getByIdUnlimited` 取得單一會話詳情與最新訊息信封（回應移除 `ext` 欄位）。監聽器未運行時回傳 HTTP `200` 及 `{"error": "listener not running"}`。 |
| `POST` | `/api/accounts/{id}/chats/{chat}/send` | JSON `{"text": "訊息內容"}` | 透過運行中的監聽器向會話發送文字訊息並記錄為 `direction: "out"`。成功回傳 `{"conversation_id", "text", "status", "body_len"}`；監聽器未運行時回傳 `409`。 |
| `POST` | `/api/accounts/{id}/chats/{chat}/reset` | 無 | 中斷該會話進行中的 Agent 工作、清空排隊訊息並重置 `agent_sessions.json` 中的會話上下文。回傳 `{"ok": true, "cleared": <清空排隊筆數>, "chat": "<cid>"}`。 |
| `PUT` | `/api/accounts/{id}/chats/{chat}/agent` | JSON `{"enabled": true\|false}` | 更新 `settings.json` 中 `triggers.include_chats` 與 `triggers.exclude_chats` 以切換單一會話是否允許觸發 Agent。回傳 `{"ok": true, "enabled": ..., "chat": "..."}`；帳號不存在回傳 `404`。 |
| `GET` | `/api/accounts/{id}/search` | `q` (`string`, 選填) | 於本機最近 2000 筆訊息流水與會話標題執行不分大小寫子字串搜尋。回傳 `{"q": "...", "messages": [最多100筆], "chats": [最多20筆]}`。 |
| `GET` | `/api/accounts/{id}/people` | `q` (`string`, 選填)、`ids` (逗號分隔 UID 清單，最多 200 個) | 搜尋聯絡人或批量解析 UID 對應名稱與頭像 URL。`q` 模式最多回傳 20 筆（運行中且 `q` 為純數字時會額外呼叫伺服器 `getUserProfileByUids`）；`ids` 模式在線時對缺名 UID 最多即時查詢前 30 筆。回傳 `[{"id", "name", "desc", "avatar"}]`。 |
| `GET` | `/api/accounts/{id}/avatars/user/{uid}` | 無 | 取得使用者頭像圖片二進位檔，附帶 `cache-control: private, max-age=86400`。優先讀取本機 `avatars/` 快取，無快取且帳號運行中時嘗試透過 `getUserProfileByUids` 與 CSpace 下載並快取（限釘釘網域白名單、上限 2 MB）；無法取得時回傳 `404`。 |

---

## 統計概覽、長期記憶與排程任務

### 統計概覽

| 方法 | 路徑 | 說明與回應結構 |
| --- | --- | --- |
| `GET` | `/api/accounts/{id}/overview` | 彙整最近 5000 筆本機訊息，回傳 `{"days": [固定補齊7筆], "total": N, "counts": {"in": N, "out": N}, "chats": [...], "recent": [最新20筆倒序]}`。 |
| `GET` | `/api/accounts/{id}/stats` | 彙整最近 5000 筆本機訊息的近 7 天收發統計，回傳 `{"days": [{"date": "MM-DD", "in": N, "out": N}], "total_in": N, "total_out": N}`。 |

### 長期記憶

| 方法 | 路徑 | 請求主體 | 說明與錯誤處理 |
| --- | --- | --- | --- |
| `GET` | `/api/accounts/{id}/memory` | 無 | 讀取帳號長期記憶。回傳 `{"entries": [...], "used": N, "limit": 2000, "usage": "已用 N/2000 字", "last_review": "..."}`。 |
| `POST` | `/api/accounts/{id}/memory` | `{"text": "..."}` | 新增記憶條目。成功回傳更新後的記憶結構；空內容、重複條目或超過 2000 字上限時回傳 `400`。 |
| `PUT` | `/api/accounts/{id}/memory/{n}` | `{"text": "..."}` | 修改第 `n` 條記憶（`n` 從 `1` 起算）。成功回傳更新後的記憶結構；編號無效、空內容或超限時回傳 `400`。 |
| `DELETE` | `/api/accounts/{id}/memory/{n}` | 無 | 刪除第 `n` 條記憶（`n` 從 `1` 起算）。成功回傳更新後的記憶結構；編號無效時回傳 `400`。 |
| `POST` | `/api/accounts/{id}/memory/review` | 無 | 觸發記憶回顧。**前置條件**：帳號須開啟 `memory_enabled`、已設定非 `none` 之 `agent_backend` 且監聽器運行中，不符任一條件皆回傳 `409`。過去 24 小時無訊息時回傳 `{"ok": true, "result": "empty"}`；完成整理時更新 `meta.json` 的 `memory_review_last` 並回傳 `{"ok": true, "result": "<最多200字>"}`；若 Agent 回傳空字串則回傳 `409`。 |

### 排程任務

| 方法 | 路徑 | 說明與錯誤處理 |
| --- | --- | --- |
| `GET` | `/api/accounts/{id}/tasks` | 讀取帳號 `tasks.json` 全部排程任務陣列；每項包含 `id`、`chat_id`、`anchor`、`kind` (`"once"\|"daily"`) 、`run_at` (epoch 秒)、`daily_at`、`content`、`created_by`、`created`。 |
| `DELETE` | `/api/accounts/{id}/tasks/{tid}` | 依整數任務 ID 刪除排程任務。成功回傳 `{"ok": true}`；`tid` 無法轉為整數時回傳 `400`。 |

---

## Python 協定介面總覽 (`DingTalkApi`)

若開發者需在 Python 程式碼中直接操作釘釘 LWP RPC，可透過 `LwpClient` 搭配 `session.bind_session()` 建立已註冊工作階段的 `DingTalkApi` (`dingtalkx/api.py`) 實例：

```python
import asyncio
from dingtalkx import consts
from dingtalkx.lwp.client import LwpClient
from dingtalkx.session import bind_session, load_login

async def main():
    creds = load_login()
    client = LwpClient()
    client.device_id = consts.DID
    await client.connect()
    api, reg = await bind_session(client, creds["access_token"])
    if reg.status == 200:
        res = await api.send_text("12345678", "測試訊息")
        print(res["status"])
    await client.close()

asyncio.run(main())
```

`DingTalkApi` 主要非同步方法分類如下：

| 分類 | 方法 | 對應 LWP RPC URI | 說明 |
| --- | --- | --- | --- |
| 工作階段與同步 | `register(token, body, profile="reg_small")` | `/reg` | 綁定 `oauth_k1:` 存取權杖並切換至 `session` 模式。 |
| 工作階段與同步 | `get_state(ts_ms)` / `ack_diff(ts_ms)` | `/r/Sync/getState`、`/r/Sync/ackDiff` | 查詢同步狀態與確認推送差異。 |
| 訊息收發 | `send_text(...)`、`send_markdown(...)`、`send_reply(...)`、`send_mention(...)` | `/r/IDLSend/send` | 發送純文字、Markdown（`ext 1204`）、引用回覆與 `@` 提及訊息。 |
| 訊息操作 | `forward(msg_id, conversation_id)`、`recall_message(conversation_id, msg_id)`、`mark_viewed(msg_id, conversation_id)` | `/r/IDLSend/forward`、`/r/IDLMessage/recallMessageV2`、`/r/IDLMessageStatus/updateToViewV2` | 轉發訊息、收回訊息（免費版 24 小時內）、標記訊息已檢視。 |
| 會話與歷史 | `feed_chats()`、`get_chat_info(cids)`、`get_chat_info_unlimited(cid)`、`list_members(cid, offset, count)`、`pull_history(cid, msg_id, count)`、`get_message(cid, msg_id)`、`group_id(cid)`、`create_chat(uid)` | `/r/IDLConversation/*`、`/r/IDLMessage/*` | 查詢全量會話、單會話詳情、群組成員、歷史翻頁與群 ID；`create_chat(uid)` 在本機計算 `小uid:大uid` 單聊 ID。 |
| 帳號與組織資料 | `get_my_profile()`、`get_user_profile(uid)`、`get_user_profiles(uids)`、`get_user_profile_ext(uid)`、`org_info(org_id)`、`list_devices()`、`space_token()`、`cookies_info()` | `/r/Adaptor/UserMixI/*`、`/r/Adaptor/ContactI/getOrgInfo` 等 | 查詢個人與他人資料、組織模型、在線裝置與 CSpace 權杖。 |
| 搜尋與判定 | `search(org_id)`、`search_user(keyword)`、`is_self_chat(cid)`、`is_thread_chat(cid)`、`is_bot(uid)`、`get_group_name(cid)` | `/r/Adaptor/Search*`、`/r/Adaptor/UserMixI/searchUserProfileByKeywordV3` 等 | 呼叫搜尋面板四連發、關鍵字查用戶與會話類型輔助判定。 |
| 通用呼叫 | `call(uri, body, profile)` | `wire.RPC_URIS` 中任一已登記 URI | 呼叫 124 個已登記 RPC 之一；未在目錄中時拋出 `KeyError`。 |

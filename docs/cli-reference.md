# 命令列工具參考

DingtalkAgentX 提供兩套命令列工具：`ding.py` 面向日常操作與 Agent 子行程呼叫，操作 Web 控制台建立的多帳號目錄；`cli.py` 面向底層 LWP 協定除錯與獨立操作，使用獨立的單帳號憑證檔案。本文件詳述兩套工具的指令、參數、環境變數與行為差異。

## 兩套工具的差異對照

開始使用前，先區分 `ding.py` 與 `cli.py` 的適用場景與資料位置：

| 比較項目 | `ding.py`（通道 CLI） | `cli.py`（底層 LWP CLI） |
| --- | --- | --- |
| 主要受眾 | 使用者、排程腳本、Claude Code / Codex 子行程 | 協定研究人員、開發者除錯 |
| 憑證與資料位置 | `~/.dingtalkx/accounts/<uid>/`（與 Web 控制台共用） | `~/.dingtalkx/credentials.json` 與 `login.msgpack`（獨立單帳號） |
| 帳號選擇方式 | 透過 `--account`、環境變數 `DINGTALKX_ACCOUNT` 或自動偵測唯一帳號 | 固定讀取單一 `credentials.json` |
| 支援功能 | 長期記憶、排程任務、本機會話與訊息查詢、傳送文字訊息、查詢帳號 ID | 終端機 QR Code 登入、長連線推送監聽、傳送文字、搜尋面板、呼叫任意已登記 LWP RPC |

---

## `ding.py` 命令參考

基本呼叫語法：

```bash
python ding.py <子指令> [選項] [參數]
```

### 通用選項與帳號解析規則

所有子指令均接受 `--account <ID>` 選項：

- `--account <ID>`（選填）：指定目標釘釘帳號的純數字 UID（必須符合 4 至 20 位純數字正規表示式 `^\d{4,20}$`）。
- 省略 `--account` 時，系統依以下優先順序自動解析：
  1. 讀取環境變數 `DINGTALKX_ACCOUNT`（由 `AgentBackend` 在啟動 Agent 子行程時自動注入）。
  2. 掃描 `~/.dingtalkx/accounts/` 下所有純數字目錄名稱；若**剛好只有 1 個帳號**，自動選用該帳號。
  3. 若找不到任何帳號或存在多個帳號且未指定 `--account`，命令會向標準錯誤 (`stderr`) 輸出提示並以結束狀態碼 `1` 終止。

### `ding.py memory`：管理長期記憶

管理帳號 `~/.dingtalkx/accounts/<uid>/memory.md` 中的長期記憶條目（總字數上限 2000 字）。執行成功後會列出最新記憶清單與已用字數統計；觸發驗證錯誤（內容為空、條目重複、編號超出範圍或超出 2000 字上限）時回傳結束狀態碼 `1`。

| 子動作 | 語法 | 說明 |
| --- | --- | --- |
| 檢視（預設） | `python ding.py memory [list] [--account <ID>]` | 列出所有記憶條目與使用字數。省略子動作時等同 `list`。 |
| 新增 | `python ding.py memory add <內容...> [--account <ID>]` | 新增一條記憶（多個參數會以空白拼接，自動清除 `§` 與多餘空白）。 |
| 修改 | `python ding.py memory edit <編號> <新內容...> [--account <ID>]` | 依 1 起始的編號修改既有記憶條目。 |
| 刪除 | `python ding.py memory rm <編號> [--account <ID>]` | 依 1 起始的編號刪除記憶條目。 |

使用範例：

```bash
python ding.py memory
python ding.py memory add "專案週報於每週五 17:00 前提交"
python ding.py memory edit 1 "專案週報於每週五 16:30 前提交至研發群"
python ding.py memory rm 1
```

### `ding.py task`：管理排程任務

管理帳號 `~/.dingtalkx/accounts/<uid>/tasks.json` 中的排程任務。排程任務須在帳號監聽器運行期間才會觸發執行。

| 子動作 | 語法 | 說明 |
| --- | --- | --- |
| 檢視（預設） | `python ding.py task [list] [--account <ID>]` | 列出所有排程任務（輸出欄位：`#<id>`、排程時間、`chat_id`、任務內容）。省略子動作時等同 `list`。 |
| 新增 | `python ding.py task add (--in <時長> \| --at <時間> \| --daily <HH:MM>) [--chat <chat_id>] <任務內容...> [--account <ID>]` | 建立排程任務並排入清單。 |
| 刪除 | `python ding.py task rm <編號> [--account <ID>]` | 依任務 ID 刪除指定排程任務；找不到編號時回傳狀態碼 `1`。 |

`task add` 專屬選項說明：

- `--in <時長>`：相對目前時間延遲執行一次（互斥選項）。支援單位：`s`、`m`、`min`、`分钟`、`h`、`小时`、`d`、`天`（數值須為正整數，例如 `30m`、`2h`、`1d`）。
- `--at <時間>`：指定絕對時間執行一次（互斥選項）。支援格式：`HH:MM`（若當日已過則自動排至隔日）、`YYYY-MM-DD HH:MM`、`YYYY-MM-DDTHH:MM`、`YYYY-MM-DD HH:MM:SS`、`MM-DD HH:MM`。輸入已過去的完整日期時間會回傳錯誤。
- `--daily <HH:MM>`：每天固定 24 小時制時間重複執行（互斥選項），例如 `09:00`。
- `--chat <chat_id>`：指定任務到點後交付執行的目標會話 ID。在 Agent 子行程內執行時可省略，系統會自動讀取環境變數 `DINGTALKX_CHAT_ID`；人工於終端機執行時若未設該環境變數則必須提供 `--chat`。

> [!NOTE]
> `--in`、`--at`、`--daily` 為互斥選項，且新增任務時必須指定其中之一，否則時間解析將失敗並回傳結束狀態碼 `1`。

使用範例：

```bash
python ding.py task add --in 30m --chat 12345678 "提醒團隊確認發布清單"
python ding.py task add --at "2026-12-09 09:30" --chat 12345678 "整理昨日服務錯誤統計"
python ding.py task add --daily 09:00 --chat 12345678 "發送每日站立會議待辦提醒"
python ding.py task list
python ding.py task rm 1
```

### `ding.py chats`：列出本機會話

從 `~/.dingtalkx/messages.jsonl` 聚合本機已記錄的會話清單，依最新訊息時間由新到舊排序。

```bash
python ding.py chats [--limit <N>] [--account <ID>]
```

- `--limit <N>`（選填，整數，預設 `30`）：最多顯示的會話筆數。
- 輸出欄位依序為：`conversation_id`、類型標籤（含 `:` 顯示 `群聊`，否則 `私聊`）、最新訊息前 40 字元、最後更新時間。

> [!NOTE]
> `ding.py chats` 與 `ding.py messages` 仍會檢查 `--account` 參數的有效性，但目前實作直接掃描 `~/.dingtalkx/messages.jsonl` 全檔，並未依帳號 UID 過濾記錄。多帳號環境中若需依帳號區分會話，請使用 Web 控制台或 `GET /api/accounts/{id}/chats`。

### `ding.py messages`：檢視本機訊息記錄

從 `~/.dingtalkx/messages.jsonl` 讀取指定會話的歷史訊息記錄。

```bash
python ding.py messages <chat_id> [--limit <N>] [--account <ID>]
```

- `chat_id`（必填）：目標會話的 `conversation_id`。
- `--limit <N>`（選填，整數，預設 `50`）：顯示該會話最後 `N` 筆訊息。
- 輸出格式：`[MM-DD HH:MM]<方向箭頭> <暱稱或發送者>: <最多 120 字元正文>`，其中 `→` 代表發出 (`out`) 、`←` 代表收到 (`in`) 。

### `ding.py send`：發送文字訊息

使用多帳號目錄中的憑證與已記錄的客戶端版本 (`edition`) 建立暫時性 `DingListener` 長連線（`agent=False`），向指定會話發送純文字訊息後關閉連線。

```bash
python ding.py send <chat_id> <訊息文字...> [--account <ID>]
```

- `chat_id`（必填）：目標會話的 `conversation_id`。
- `text`（必填，支援多個引數以空白拼接）：要發送的純文字內容。
- **連線逾時與結束碼**：啟動後最多等待 30 秒（60 次檢查，每次間隔 0.5 秒）等待監聽器進入 `running` 狀態；若逾時則輸出 `连接超时` 並回傳結束狀態碼 `1`。發送回應狀態為 `200` 時回傳狀態碼 `0`，否則回傳 `1`。

### `ding.py account`：顯示目前帳號 ID

印出經解析與驗證後的目前作用中帳號 UID。

```bash
python ding.py account [--account <ID>]
```

---

## `cli.py` 命令參考

`cli.py` 直接呼叫 `LwpClient`、`QrLoginFlow`、`session.bind_session()` 與 `DingTalkApi`，適合在無 Web 控制台環境下測試底層 LWP 連線與原始 RPC。

基本呼叫語法：

```bash
python cli.py [--edition cn|global] <子指令> [參數]
```

無參數執行時會顯示使用說明與目前已登記的 RPC 總數（124 個）。`--edition`（可置於子指令前或後）用於指定中國版 (`cn`) 或 DingTalk 國際版 (`global`) 連線設定；未指定時依 `DINGTALKX_EDITION` 環境變數或預設 `cn` 運作。

### `cli.py qr`：終端機掃碼登入

建立 LWS 長連線，於終端機印出登入 URL 與 ASCII QR Code，並等待手機掃描與確認。

```bash
python cli.py qr
```

- 掃碼等待逾時與確認等待逾時各為 `180` 秒。
- 登入成功後，憑證摘要寫入 `~/.dingtalkx/credentials.json`，原始 MessagePack 憑證寫入 `~/.dingtalkx/login.msgpack`，並自動以新權杖執行一次 `/reg` 測試工作階段綁定後關閉連線。

### `cli.py listen`：長連線監聽推送

載入 `~/.dingtalkx/credentials.json` 建立長連線並執行 `/reg`，持續列印解析出的推送事件並維持 42 秒週期心跳。

```bash
python cli.py listen
```

- **前置條件**：須先執行 `python cli.py qr` 取得有效憑證。
- 每筆符合事件條件（含 `oid` 或 `openConversationId` 鍵值）的推送會以 `[msg]` 開頭印出前 400 字元的 JSON。按 `Ctrl+C` 終止。

### `cli.py send`：傳送文字訊息

使用 `~/.dingtalkx/credentials.json` 憑證登入後呼叫 `DingTalkApi.send_text()` 發送文字訊息。

```bash
python cli.py send <conversation_id> <訊息文字...>
```

- 執行成功會輸出回應狀態碼與請求主體位元組長度（例如 `200 body_len ...`）。

### `cli.py search`：呼叫搜尋面板 RPC 序列

依序呼叫釘釘用戶端進入搜尋面板時的四個 RPC：`search_tabs`、`search_feed`、`search_hot` 與 `corpid`，並列印各自的回應狀態碼與主體長度。

```bash
python cli.py search [org_id]
```

- `org_id`（選填）：目標組織 ID；省略時使用 `consts.ORG_ID`（預設 `"0"`）。

### `cli.py api`：呼叫已登記的原始 LWP RPC

直接呼叫 `dingtalkx/lwp/wire.py` 中 `RPC_URIS` 目錄內的任意已登記介面，用於協定測試。

```bash
python cli.py api <uri> [body_text]
```

- `uri`（必填）：必須存在於 `RPC_URIS`（124 個已登記 URI 之一），否則印出拒絕訊息並結束。
- `body_text`（選填）：以 UTF-8 位元組送出的原始請求主體；省略時送出空位元組 `b""`。
- **注意**：`cli.py api` 的現行實作僅建立 LWS 握手並將 `header_mode` 設為 `"session"` 後直接送出請求，**未執行 `/reg` 綁定帳號憑證**；需要登入身分驗證的業務 RPC 請改以 Python 呼叫 `session.bind_session()` 與 `DingTalkApi`。

## 環境變數一覽

| 環境變數 | 設定來源 | 用途 |
| --- | --- | --- |
| `DINGTALKX_AGENT` | `agent.py` 自動注入（值為 `"1"`） | 通知 `ding.py` 目前為 Agent 子行程呼叫，使 `ding task add` 將 `created_by` 設為 `"agent"`。 |
| `DINGTALKX_ACCOUNT` | `agent.py` 自動注入（或使用者手動設定） | `ding.py` 未傳入 `--account` 時的預設帳號 UID。 |
| `DINGTALKX_CHAT_ID` | `agent.py` 自動注入（或使用者手動設定） | `ding.py task add` 未傳入 `--chat` 時的預設目標會話 ID。 |
| `DINGTALKX_EDITION` | `web.py` / `cli.py` 的 `--edition` 或手動設定 | 預設客戶端版本：`cn`（中國版）或 `global`（DingTalk 國際版，自動套用 SG 節點、`SGUNIT` 與海外 UA）。Web 控制台新增或已標記版本之帳號優先以帳號自身 `edition` 為準。 |
| `DINGTALKX_LOG_LEVEL` | 使用者手動設定（預設 `INFO`） | 設定 Web 控制台記錄檔 (`~/.dingtalkx/console.log`) 與終端機輸出的日誌等級（例如 `DEBUG`）。 |
| `DINGTALKX_LWS_REGION` | `web.py` 的 `--region` 或手動設定 | 覆寫 LWS 區域節點（`auto`、`dns`、`sg`、`us`、`cn`）；除錯用途亦可搭配 `DINGTALKX_LWS_HOST`、`DINGTALKX_LWS_DIRECT_IP`、`DINGTALKX_CLIENT_GLO_UNIT`、`DINGTALKX_TZ`、`DINGTALKX_UA` 覆寫個別參數。 |

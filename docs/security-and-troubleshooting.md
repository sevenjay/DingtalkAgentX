# 安全模型、風險限制與疑難排解

本文件說明 DingtalkAgentX 的安全邊界、高風險權限防護措施、非官方協定免責事項、已知實作限制，以及常見異常的標準排查流程。本文件適用於負責部署、安全審查與日常維運的系統管理員與開發者。

## 安全模型與防護建議

### 1. Coding Agent 免確認模式風險

> [!CAUTION]
> **極高風險操作警告**
>
> 當帳號設定 `agent_backend` 為 `claude` 或 `codex` 時，系統會以跳過所有權限確認與沙箱限制的旗標啟動本機 Agent 子行程：
> - Claude Code：`claude -p --dangerously-skip-permissions ...`
> - Codex：`codex exec --json --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox ...`
>
> 任何能觸發該 Agent 的釘釘訊息，皆可能透過提示詞注入 (Prompt Injection) 引導 Agent 在 `workdir`（或控制台目前目錄）中讀取敏感檔案、修改程式碼或執行系統命令。

啟用 Agent 前，必須採取以下最小權限控管措施：

1. **限制發送者白名單**：在「设置 → 触发条件」中設定「只回复这些发送者 (`include_senders`) 」，僅允許高度信任的同事或本人管理帳號觸發。
2. **限制作用會話**：透過會話白名單 (`include_chats`) 或「聊天记录」頁的單會話 Agent 開關，將觸發範圍縮減至特定工作群組或測試對話；避免對外部客戶群組或公開大群開啟。
3. **隔離工作目錄 (`workdir`)**：為每個帳號指定獨立且僅含必要專案檔案的專用工作目錄，不要留空繼承系統敏感目錄，也不要指向包含私密金鑰或全機設定的目錄。
4. **設定執行逾時 (`agent_timeout`)**：避免設為 `0`（不限時間），依任務性質設定合理逾時秒數（例如 `120` 至 `600` 秒），防止子行程長時間卡死或耗盡系統資源。
5. **以低權限作業系統使用者運行**：建議在獨立的作業系統帳號或隔離容器中執行 Web 控制台，降低命令執行波及主機其餘資料的風險。

### 2. Web 控制台本機存取邊界

- Web 控制台 (`dingtalkx/web.py`) 固定將 `aiohttp` 伺服器繫結於 `127.0.0.1`，且**未實作任何登入驗證或存取權杖機制** (`auth_required: false`) 。
- 任何可存取本機 `127.0.0.1:<port>` 的本機程序或連接埠轉發通道，均可讀取所有帳號的聊天記錄、修改設定、刪除帳號或代發訊息。
- **禁止事項**：不要在未架設反向代理身分驗證與 HTTPS 加密的情況下，將控制台連接埠直接暴露至區域網路或公開網際網路。

### 3. 本機憑證與敏感資料保護

- `~/.dingtalkx/` 目錄保存明文設定、登入存取權杖 (`meta.json`、`creds.msgpack`、`credentials.json`、`login.msgpack`) 與完整聊天流水 (`messages.jsonl`) 。
- 在 Linux 與 macOS 上，建議限制目錄存取權限為僅擁有者可讀寫：

  ```bash
  chmod 700 ~/.dingtalkx
  ```

- 專案 `.gitignore` 已排除執行期資料與憑證檔案，提交程式碼或打包備份前仍須確認未將 `~/.dingtalkx/` 內容複製進版本庫。

### 4. 非官方協定與合規免責事項

使用 DingtalkAgentX 須遵守以下條款與限制（對照專案 `README.md` 免責聲明）：

- 本專案僅供學習與技術研究使用，不得用於商業或違反當地法律的用途。
- 本專案透過釘釘桌面用戶端內部 LWS/LWP 協定運作，並非釘釘官方開放介面；使用者須自行遵守釘釘服務條款與所屬組織的資訊安全政策。
- 自動化收發訊息可能觸發釘釘平台風控機制，導致帳號功能受限或被封禁，相關後果由使用者自行承擔。
- 本專案與釘釘及其營運方無關，相關名稱與商標歸各自所有者所有。

## 已知實作限制與邊界行為

導入與二次開發前，須留意以下現行程式碼的實作特性：

1. **Agent 設定變更須重啟帳號**：修改「自动回复」固定規則 (`rules`) 後會即時套用至執行中的 `DingListener`；但修改 `agent_backend`、`agent_model`、`agent_timeout`、`workdir`、`system_prompt`、`memory_enabled` 或 `triggers`（含單會話 Agent 開關 `PUT /api/accounts/{id}/chats/{chat}/agent`）後，須重啟帳號才會重新載入設定至 `DingListener` 與 `AgentDispatcher`。
2. **私聊與群組 `conversation_id` 判斷差異**：
   - 在 `dispatcher.py` (`AgentDispatcher.check`) 與 `ding.py` (`cmd_chats`) 中，程式以 `':' in cid` 判斷是否為群聊（程式碼註解假設含 `:` 為群聊、純數字為單聊）。
   - 然而在 `api.py` (`create_chat`、`is_self_chat`) 與 `listener.py` (`reply`) 中，釘釘單聊 `cid` 可能呈現 `小uid:大uid` 形式（含 `:` 走 `send_single_body`）。
   - 若實際收到的私聊會話 ID 包含冒號，可能導致 `dm_enabled: false`、`group_only: true` 或 `group_at_only: true` 的判定結果與預期不符。導入時建議先從「日志」與「聊天记录」觀察實際會話 ID 格式，並搭配 `include_chats` / `include_senders` 明確控制。
3. **登入前積壓訊息不觸發**：`DingListener` 會將時間戳早於監聽器啟動時間超過 300 秒 (`BACKLOG_SKIP_MS = 300_000`) 的推送標記為 `backlog: true`，僅寫入 `messages.jsonl`，不觸發自動回覆與 Agent。
4. **`ding.py chats` 與 `messages` 共用全檔流水**：多帳號共用單一 `~/.dingtalkx/messages.jsonl`；Web 控制台 API 會依 `account` 欄位過濾，但 `ding.py chats` 與 `ding.py messages` 目前直接掃描整份檔案而未依 `--account` 篩選。
5. **Web 記憶回顧提示詞佔位符差異**：`web.py` 的 `Manager.memory_review()` 直接將 `memory.REVIEW_PROMPT` 串接至提示詞（未替換其中的 `{acct}` 佔位符），而 `dispatcher.py` 的 `build_prompt()` 則會將 `{acct}` 格式化為 `--account <account_id>`。由於子行程已注入 `DINGTALKX_ACCOUNT` 環境變數，若 Agent 直接執行 `ding memory ...` 仍可解析到正確帳號，但若 Agent 照字面執行 `{acct}` 則可能失敗，可視情況在 `memory.md` 或記錄中留意執行結果。
6. **單條 LWS 記錄傳送上限**：`dingtalkx/lwp/crypto.py` 的 `build_record()` 限制單條加密記錄 payload 不得超過 `2047` 位元組（`0x7FF`），過長的單次發送請求可能觸發斷言失敗。
7. **記憶與排程離線限制**：排程任務僅於帳號處於 `running` 狀態時每 20 秒掃描一次；停機超過 1 小時 (`LATE_LIMIT = 3600` 秒) 的一次性任務將於重啟後自動作廢移除。
8. **兩套 CLI 憑證不相通**：`cli.py` 使用 `~/.dingtalkx/credentials.json`，與 Web 控制台及 `ding.py` 使用的 `~/.dingtalkx/accounts/<uid>/` 彼此獨立。
9. **中國版與國際版憑證不可混用**：中國版 (`cn`) 與 DingTalk 國際版 (`global`) 的帳號體系與憑證各自綁定所屬機房，設定頁的「客户端版本」切換僅供修正歷史帳號標記或連線區域（修改後須重啟帳號），不可跨版本沿用憑證；此外 `profile.py` 頭像下載目前固定使用 `space.dingtalk.com` / `im.dingtalk.com`，國際版帳號若無法讀取頭像會自動降級顯示首字母，不影響文字收發。

---

## 疑難排解指南

進行疑難排解期間，不要任意刪除 `~/.dingtalkx/messages.jsonl` 或帳號設定檔，後續分析仍需使用這些檔案。以下依可觀察現象整理低風險、證據優先的檢查順序。

### 狀況一：QR Code 無法載入、掃碼遭拒 (`[283960061]`) 或登入逾時失敗

**可觀察現象**：Web 控制台掃碼視窗持續閃爍、顯示「票据被拒」、顯示 `[283960061]` 跨版本登入提示，或手機確認後逾時失敗；執行 `python cli.py qr` 發生連線錯誤或逾時。

**需收集資訊**：
- Web 控制台終端機輸出與本機記錄檔 `~/.dingtalkx/console.log`（可設 `DINGTALKX_LOG_LEVEL=DEBUG` 取得完整訊框細節）。
- 帳號或登入記錄中的 `edition`、`region`、`lws 握手`、`QR token`、伺服器拒絕碼或例外類型名稱（例如 `ConnectionError`、`TimeoutError`）。

**排查步驟**：

1. 若掃碼確認後出現錯誤碼 `[283960061]`（提示中國版僅支援 `+86` 手機號碼，請改用 DingTalk 國際版）：
   - 在 Web 掃碼面板上方切換至「国际版 (DingTalk)」讓系統重新產生 `lwpqr_v1_U0dVTklU:` 開頭的 QR Code 再掃描；使用 `cli.py` 時加上 `--edition global`。
2. 檢查本機網路能否連線至對應版本之釘釘 LWS 伺服器連接埠 `443`（中國版為 `59.82.29.130:443` 或 `lws-desktop.dingtalk.com:443`；國際版為 `lws-sg.dingtalk.com:443`）。
   - 若連線逾時或被拒絕，網路防火牆、公司代理伺服器或區域節點連通性異常是可能原因之一。
3. 確認 `requirements.txt` 中的 `qrcode[pil]`、`PyNaCl` 與 `cryptography` 均已正確安裝於目前使用的 Python 環境。
   - 若缺少 `qrcode` 套件，Web 控制台回傳的 `qr` 欄位會為空字串，畫面無法顯示 QR Code 圖片。
4. 若畫面顯示已掃碼但逾時未完成，確認手機端已點擊「確認登入」，並於 300 秒內（`cli.py` 為掃碼與確認各 180 秒）完成操作。

**復原方式**：確認版本選擇正確並排除網路或套件問題後，在控制台點擊「重新获取」重新發起掃碼流程。若仍持續回傳 `票据被拒`，停止頻繁重試，避免觸發伺服器風控限流。

---

### 狀況二：帳號啟動後停在「重连中」或出現 `/reg` 錯誤

**可觀察現象**：啟動帳號後狀態切換為「重连中」，「日志」分頁每 5 秒重複記錄 `连接断开: ... → 5s 后重连` 或 `/reg <非200狀態碼>`。

**需收集資訊**：
- Web 控制台「日志」分頁最早出現的錯誤行（記錄錯誤時間與狀態碼）。
- `~/.dingtalkx/accounts/<uid>/meta.json` 中的 `token_expired` 時間戳記（單位毫秒）。

**排查步驟**：

1. 確認帳號 `meta.json` 的 `edition` 是否與該帳號實際版本相符（例如升級前登入的國際版帳號尚未記錄 `edition` 時，預設會回退為 `cn` 連往中國機房，可於「设置 → 账号 → 客户端版本」切換為「DingTalk（国际版）」後重啟）。
2. 比對 `meta.json` 的 `token_expired` 與目前時間，確認登入憑證是否已過期。
   - 若憑證已過期或在手機釘釘端將 PC 裝置登出，伺服器會拒絕 `/reg` 註冊。
3. 確認 `dingtalkx/reg_frame_template.bin` 檔案存在且完整。
   - 若缺少該檔案，`DingListener` 初始化時呼叫 `load_reg_frame()` 會拋出檔案不存在錯誤。
4. 檢視記錄中是否出現 `CryptoError` 或解密失敗訊息。
   - 若網路封包異常或中斷，`LwpClient` 會在 RX Nonce 自癒失敗後重連；若持續發生，可能是目標伺服器端連線受限。

**復原方式**：先點擊「停止」中止重連迴圈；若屬憑證過期或失效，重新透過控制台「添加账号」掃碼登入以覆寫最新憑證，再重新啟動帳號。

---

### 狀況三：收到訊息但 Agent 沒有回覆

**可觀察現象**：在「聊天记录」與「日志」可看到收到對方訊息，但未出現 `→ agent` 或未送出回覆。

**需收集資訊**：
- Web 控制台「日志」分頁收訊前後的完整輸出。
- 帳號的 `~/.dingtalkx/accounts/<uid>/settings.json` 內容。
- `GET /api/runtimes` 的回傳結果。

**排查步驟**（依證據價值由高至低）：

1. 檢查「日志」是否包含 `(登录前积压)` 標記。
   - 若出現 `(登录前积压)` 標記，表示訊息時間早於監聽器啟動時間超過 300 秒，屬系統設計的防重發機制，不會觸發回覆。
2. 檢查「日志」是否出現 `规则命中 [...] → 自动回复`。
   - 自動回覆規則優先於 Agent；命中規則後訊息不會進入 Agent。
3. 確認發送者是否為帳號本人。
   - `AgentDispatcher.check()` 會略過發送者 UID 等於帳號自身 UID 的訊息。
4. 確認修改 Agent 設定後是否已**重啟帳號**，並檢查「日志」是否出現 `agent 已挂载: claude`（或 `codex`）。
   - 若顯示 `agent 已挂载: none (仅记录,不回复)`，表示設定尚未生效或後端仍為 `none`。
5. 檢查觸發條件 (`triggers`) 是否過濾掉該則訊息：
   - 核對「日志」是否出現 `名单外发送者: <uid>`（受 `include_senders` 限制）。
   - 逐項核對 `prefix`、`keywords`、`dm_enabled`、`group_only`、`group_at_only`、`include_chats`、`exclude_chats`、`exclude_senders`。
6. 若「日志」已出現 `→ agent [...]`，但後續無 `← agent [...]` 輸出：
   - 檢查 `GET /api/runtimes` 確認 `claude` 或 `codex` 位於 `PATH` 中且 `installed` 為 `true`。
   - 檢查 `settings.json` 中的 `workdir` 是否為本機實際存在的目錄（目錄不存在時 `CliBackend.run()` 會直接回傳空字串）。
   - 檢查是否觸發 `agent_timeout` 逾時，或 Agent 判定無須回覆而主動輸出空字串。
   - 在本機終端機手動測試一次 `claude -p --model sonnet`（或 `codex exec`）確認 Agent 工具自身的 API 金鑰與模型額度正常。

**復原方式**：依定位到的原因修正設定、補建工作目錄或修復本機 Agent CLI 驗證後，重啟帳號並重新發送測試訊息驗證。

---

### 狀況四：執行 `ding.py` 失敗或找不到帳號

**可觀察現象**：在終端機執行 `python ding.py ...` 時向標準錯誤輸出 `还没有账号`、`有 N 个账号,用 --account 指定` 或 `账号 id 应为纯数字 uid`。

**排查步驟**：

1. 確認 `~/.dingtalkx/accounts/` 目錄中是否存在至少一個透過 Web 控制台掃碼建立的純數字 UID 子目錄。
   - 若只曾使用 `python cli.py qr` 登入，憑證是寫在 `~/.dingtalkx/credentials.json`，`ding.py` 無法讀取。
2. 若已登入多個帳號且未設定 `DINGTALKX_ACCOUNT`，確認命令有附帶 `--account <uid>`。
3. 確認傳入的 `<uid>` 為 4 至 20 位純數字字串，不含空白或非數字字元。

**復原方式**：先透過 Web 控制台完成掃碼登入建立帳號目錄，並在多帳號環境明確加上 `--account <uid>` 或設定 `DINGTALKX_ACCOUNT` 環境變數。

---

### 狀況五：無法觸發「立即回顾」或回顧回傳錯誤

**可觀察現象**：在「记忆」分頁點擊「立即回顾」或呼叫 `POST /api/accounts/{id}/memory/review` 收到 HTTP `409` 錯誤。

**排查步驟**：

1. 依錯誤訊息逐項確認三個必要前置條件：
   - 「设置 → 数字人 → 长期记忆」(`memory_enabled`) 已開啟。
   - 「设置 → 数字人 → 运行时」(`agent_backend`) 已設為 `claude` 或 `codex`（不可為 `none`）。
   - 帳號監聽器處於「运行中」狀態（若剛修改設定，須先儲存並重啟帳號）。
2. 若收到 `回顾没有产出 (agent 返回空)`：
   - 確認本機 Agent CLI 運作正常且帳號具備執行 `ding memory` 的環境；記憶回顧提示詞要求 Agent 僅整理記憶、不回覆對象，若 Agent 執行過程未產出任何標準輸出文字亦可能觸發此狀態。

**復原方式**：補齊前置條件並重啟帳號後重新觸發；若僅需手動維護長期記憶，可直接在 Web 控制台「记忆」分頁或透過 `python ding.py memory` 增刪修改。

---

### 狀況六：群組或私聊頭像無法顯示（顯示預設首字母）

**可觀察現象**：Web 控制台聯絡人或帳號頭像顯示為灰色首字母，而非釘釘頭像圖片。

**排查步驟**：

1. 檢查帳號是否處於「运行中」狀態（首次下載頭像需線上呼叫 `getUserProfileByUids` 取得 `avatar_media`）。
2. 確認本機可存取釘釘頭像下載網域（`space.dingtalk.com`、`im.dingtalk.com` 及白名單尾碼 `dingtalk.com`、`alicdn.com`、`aliyuncs.com`、`dingtalkapps.com`）。
3. 確認該頭像檔大小未超過上限 2 MB (`AVATAR_MAX`) 且回應 `Content-Type` 屬於 `image/png`、`image/jpeg`、`image/webp` 或 `image/gif`。
4. 注意 `profile.download_avatar()` 預設未帶入 CSpace `dt_s` Cookie，若特定釘釘 CDN 端點要求登入態 Cookie，頭像代理會回傳 `404`，前端即自動降級顯示首字母，此現象不影響訊息收發與 Agent 功能。

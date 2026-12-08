# 系統架構與協定設計

本文件說明 DingtalkAgentX 的整體模組架構、訊息接收與派發流水線、釘釘 LWS 加密記錄層與 LWP 訊框協定、QR Code 登入流程，以及本機資料目錄 `~/.dingtalkx/` 的儲存結構。本文件主要面向維護系統或進行協定與二次開發的開發者。

## 整體架構分層

DingtalkAgentX 採用全非同步 (`asyncio`) 單行程架構，將底層加密長連線、業務 RPC、多帳號監聽、Agent 排程派發與本機 Web 控制台整合於同一執行期中。各模組之間的依賴與資料流如下：

```mermaid
flowchart TD
    subgraph UI["操作介面層"]
        WEBUI["Web 控制台前端 SPA (index.html)"]
        DINGCLI["通道命令列工具 (ding.py)"]
        LOWCLI["底層協定 CLI (cli.py)"]
    end

    subgraph APP["應用與管理層"]
        WEBAPI["aiohttp Web 後端與 Manager (web.py)"]
        ACC["多帳號註冊表 (accounts.py)"]
        MEM["長期記憶管理 (memory.py)"]
        TASK["排程任務管理 (tasks.py)"]
        PROF["個人與會話資料 / 頭像快取 (profile.py)"]
    end

    subgraph CORE["監聽與 Agent 派發層"]
        LIS["單帳號監聽器 DingListener (listener.py)"]
        DISP["派發器 AgentDispatcher (dispatcher.py)"]
        AGENT["Agent 後端封裝 (agent.py)"]
    end

    subgraph PROTO["釘釘協定層"]
        AUTH["QR Code 登入 QrLoginFlow (auth.py)"]
        API["業務 RPC 封裝 DingTalkApi (api.py)"]
        SESS["單帳號工作階段綁定 (session.py)"]
        LWP["LWP 長連線用戶端 LwpClient (client.py)"]
        WIRE["訊框與標頭編碼器 (frame.py / wire.py)"]
        CRYPTO["X25519 + ChaCha20-Poly1305 (crypto.py)"]
    end

    subgraph EXT["外部程序與伺服器"]
        DT["釘釘 LWS 伺服器 (lws-desktop.dingtalk.com:443)"]
        CSPACE["釘釘 CSpace HTTP 閘道 (space.dingtalk.com)"]
        CLAUDE["本機 CLI 子行程 (claude / codex)"]
        FS["本機資料目錄 (~/.dingtalkx/)"]
    end

    WEBUI <-->|HTTP JSON / 127.0.0.1| WEBAPI
    WEBAPI --> ACC
    WEBAPI --> LIS
    WEBAPI --> MEM
    WEBAPI --> TASK
    WEBAPI --> PROF
    WEBAPI --> AUTH

    DINGCLI --> ACC
    DINGCLI --> MEM
    DINGCLI --> TASK
    DINGCLI --> LIS

    LOWCLI --> AUTH
    LOWCLI --> SESS
    LOWCLI --> API

    LIS --> LWP
    LIS --> PROF
    LIS --> DISP
    LIS --> TASK
    DISP --> MEM
    DISP --> AGENT
    AGENT -->|stdin / stdout / env| CLAUDE
    CLAUDE -.->|呼叫 ding.py| DINGCLI

    AUTH --> LWP
    API --> LWP
    SESS --> API
    LWP --> WIRE
    LWP --> CRYPTO
    CRYPTO <-->|TCP 443 加密長連線| DT
    PROF -->|HTTP 下載頭像| CSPACE

    ACC --> FS
    MEM --> FS
    TASK --> FS
    LIS --> FS
```

### 核心元件職責

- **`Manager` (`dingtalkx/web.py`)**：Web 控制台的中控物件，維護所有帳號的 `DingListener` 實例 (`listeners`) 、進行中的掃碼登入流程 (`logins`) 與每帳號上限 400 筆的記憶體環形記錄 (`LogBuffer`) 。
- **`DingListener` (`dingtalkx/listener.py`)**：管理單一帳號的完整連線生命週期，包含建立 `LwpClient`、送出 `/reg`、刷新個人資料、執行 `getState`/`ackDiff` 同步、啟動 42 秒週期心跳、每 20 秒掃描到期排程任務、異常斷線時每 5 秒自動重連、收訊去重 (`seen_msgids`) 與訊息寫檔。
- **`AgentDispatcher` (`dingtalkx/dispatcher.py`)**：處理自動回覆規則以外的訊息派發。對每則訊息執行 `check()` 觸發條件判定，再將符合條件的訊息投遞至對應 `session_key` 的 `SessionWorker` 獨立 FIFO 佇列，循序組裝 XML 提示詞並呼叫 `AgentBackend.run()`。
- **`CliBackend` (`dingtalkx/agent.py`)**：封裝 `ClaudeCodeBackend` 與 `CodexBackend`，以 `asyncio.create_subprocess_exec` 呼叫本機二進位檔，透過標準輸入 (`stdin`) 傳入提示詞、透過標準輸出 (`stdout`) 接收回覆正文，並將帳號與會話資訊透過環境變數注入子行程。

## 訊息接收與自動回覆流水線

當釘釘伺服器透過長連線推送訊息至本機時，系統依以下流程處理：

```mermaid
sequenceDiagram
    participant DT as 釘釘 LWS 伺服器
    participant LWP as LwpClient
    participant LIS as DingListener
    participant DISP as AgentDispatcher
    participant W as SessionWorker (FIFO)
    participant AG as Claude Code / Codex

    DT->>LWP: 加密記錄 (/s/sync 或 /s/synca)
    LWP->>LWP: ChaCha20-Poly1305 解密、分片重組、gzip 解壓
    LWP->>DT: 回傳 20B 裸 ACK (200\nmid:<mid>\n\n)
    LWP->>LIS: on_any_push(topic, body)
    LIS->>LIS: 解碼 instr 1000 事件與 msg_id 去重
    LIS->>LIS: 寫入 ~/.dingtalkx/messages.jsonl 與記憶體佇列 (500 筆)
    alt 訊息時間早於啟動時間超過 300 秒 (backlog)
        LIS-->>LIS: 標記 backlog=True，停止派發
    else 正常即時訊息
        alt 命中啟用中的自動回覆規則 (完全比對)
            LIS->>DT: updateToViewV2 + /r/IDLSend/send 回覆固定內容
        else 未命中規則且 direction == "in"
            LIS->>DISP: submit(rec, my_uid)
            DISP->>DISP: check() 檢查自己發訊與 triggers 條件
            alt 判定結果為 ok
                DISP->>W: 放入對應 session_key 的 FIFO 佇列
                W->>DISP: build_prompt() 組裝記憶與 XML 訊息
                W->>AG: 啟動子行程執行 (注入 DINGTALKX_* 環境變數)
                AG-->>W: 回傳標準輸出正文 (若為空則靜默結束)
                opt 回覆正文非空且非記憶回顧任務
                    W->>LIS: reply(text, conversation_id)
                    LIS->>DT: /r/IDLSend/send 並記錄 direction="out"
                end
            end
        end
    end
```

### 訊息解析與媒體辨識

- 監聽器從 `/s/` 推送主體中擷取 `instr == 1000` 的 MessagePack 事件，轉為扁平 JSON 結構寫入 `messages.jsonl`。
- 欄位 `content_type` 為 `1` 時表示純文字訊息；其他類型會加上前綴標籤（`2`: `[图片]`、`3`: `[语音]`、`4`: `[视频]`、`5`: `[文件]`、`6`: `[链接]`、`10`: `[表情]`、`15`: `[位置]`、`17`: `[语音通话]`、`18`: `[视频通话]`、`20`: `[卡片]`、`24`: `[合并转发]`，其餘格式化為 `[类型N]`）。
- 收到陌生發送者訊息時，`DingListener._record()` 會背景呼叫 `getUserProfileByUids` 補全發送者姓名與頭像 `mediaId` 至記憶體快取 `_known_profiles`，不阻塞推送主迴圈。

## LWS 加密傳輸層設計

`dingtalkx/lwp/crypto.py` 與 `dingtalkx/lwp/client.py` 實作釘釘桌面用戶端的 LWS (Long-lived WebSocket-like Stream) 加密傳輸層。每個 `LwpClient` 實例可獨立指定客戶端版本 (`edition`) 以選擇連線節點（皆強制採用 IPv4 以避免雙棧網路誤連）：

- **`cn`（中國版，預設）**：連線 `lws-desktop.dingtalk.com:443`，預設直連杭州機房 (`HZ`) IP `59.82.29.130`。
- **`global`（DingTalk 國際版）**：透過 DNS 連線新加坡國際節點 `lws-sg.dingtalk.com:443`（機房 `SGUNIT`）。亦支援透過 `--region us` 切換至美國節點 `lws-us.dingtalk.com:443`。

### 握手與密鑰協商

```mermaid
sequenceDiagram
    participant C as LwpClient (本機)
    participant S as 釘釘 LWS 伺服器

    Note over C: 產生臨時 X25519 私鑰與 32B 公鑰<br/>產生隨機 8B tx_seed 與 8B rx_seed
    C->>S: Hello 請求 [0x10][len][0x87 0x80] + TLV<br/>(01=ver, 02=sni, 03=pub, 04=tx_seed, 05=rx_seed, 82=vhost, 84=ua)
    Note over C: 計算 session_key = X25519(client_priv, PIN_SERVER_PUB)<br/>原始共享秘密，不經 KDF 或雜湊
    S->>C: Hello 回應 [0x00][len][0x85 0x00] + AEAD 密文
    Note over C: 使用 nonce = BigEndian_u64(rx_seed + 1) 解密<br/>解析明文 TLV: 0x82=code(200), 0x80=機房, 0x81=TTL, 0x83=session_id(k0_...)
    Note over C,S: 進入雙向加密資料記錄階段 (rec_type 0x30)
```

### 加密記錄層規格

- **金鑰交換**：採用 RFC 7748 X25519，將每次握手臨時產生的用戶端私鑰與伺服器內建靜態公鑰 (`PIN_SERVER_PUB`) 直接執行標量乘法，產出 32 位元組對稱會話金鑰，無額外 KDF。
- **對稱加密演算法**：採用 libsodium 原版 8 位元組 Nonce 的 ChaCha20-Poly1305 (`crypto_aead_chacha20poly1305_{encrypt,decrypt}`，draft-agl 規格，非 IETF 12 位元組 Nonce 版本)，附加驗證資料 (AAD) 為空位元組 `b""`，16 位元組驗證標籤 (Tag) 置於密文尾端。
- **雙向 Nonce 計數器**：發送端 (TX) 與接收端 (RX) 各自維護獨立的 64 位元大端序 (`>Q`) 計數器，起始值分別為 Hello 請求中的 TLV `0x04` 與 `0x05`。每收發一條加密記錄時計數器先加 1，Nonce 不隨網路封包傳輸。
- **失步自癒機制**：接收端解密失敗時，`LwpClient.recv_record()` 會嘗試以目前 RX 計數器為基準的偏移量集合（包含 `±1` 至 `±256` 等候選值）重新解密，成功時自動重錨 `_rx_ctr`。
- **記錄封包結構**：
  - 4 位元組標頭：`[type_and_hi][len_lo][0x80][0x00]` 後接密文與標籤。
  - 發送端 (`crypto.build_record`) 使用 11 位元長度編碼，單條記錄密文上限為 `2047` 位元組 (`0x7FF`) 。
  - 接收端 (`client.recv_record`) 解析 12 位元長度，並於 `_collect_fragment()` 支援以 `0x00 0x00 0x02 0x00` 開頭的大封包分片重組（位元組偏移 `8..12` 為重組後總長度 `u32`）。

## LWP 應用層訊框與編碼規範

LWP 訊框在 LWS 記錄解密後的明文層運作，格式類似精簡版 HTTP 文本：

- **請求訊框**：`LWP <uri>\nmid:<8位小寫十六進位> 0\n<key>:<value>\n...\n\n<body>`
- **回應訊框**：`<status>\nmid:<mid>\n<key>:<value>\n...\n\n<body>`
- **推送訊框**：`/s/<topic>\nmid:<mid>\n<key>:<value>\n...\n\n<body>`

### 嚴格編碼約束

依 `dingtalkx/lwp/wire.py` 與 `dingtalkx/consts.py` 的實作，釘釘伺服器對訊框格式有嚴格檢核：

1. **固定標頭順序與設定檔 (Header Profile)**：不可使用任意順序的字典傳送標頭，必須依連線階段套用預定義設定檔：
   - **登入階段 (`header_mode = "login"`)**：使用 `reg_init_short`（`/reg/init`）、`login`（QR Code 相關 RPC）、`hb_cold`（冷心跳與登入階段推送 ACK），所有請求均必須攜帶 32 字元十六進位 `did` 與正確的 `cache-header`、`ua`（須含 Gaea 版本段）。國際版 (`edition = "global"`) 另會於標頭按字母序注入 `client-glo-unit: SGUNIT`（並同步納入 `cache-header`），以及在 `ua` 的 `Architecture/x86_64` 後附加 `2ndType/overseas pt/global`（語系 `en_US`、時區 `Asia/Singapore`）。
   - **註冊階段 (`/reg`)**：使用 `reg_small`（或 `reg_corp`、`reg_sub`），帶入 `token: oauth_k1:...` 與 `reg_frame_template.bin` 的主體。
   - **工作階段 (`header_mode = "session"`)**：一般業務 RPC 僅需 `warm` 設定檔（`dt: p` 與非空主體時的 `len`）；心跳 `/!` 使用空標頭的 `hb_bare`；收到伺服器 `/s/` 推送時須回覆 20 位元組裸 ACK (`200\nmid:<mid>\n\n`) 。
2. **主體長度校驗**：非空主體時必須攜帶與實際位元組數完全相符的 `len` 標頭；主體為空時不附帶 `len`。
3. **客製化 MessagePack 編碼**：`wire.pack()` 對長度超過 31 位元組的 UTF-8 字串強制使用 `str16` (`0xda`) 而跳過 `str8` (`0xd9`) ；對位置參數流 (`positional_body`) 則將多個裸 MessagePack 值直接串接（無外層陣列包裝）且使用 `fixstr` 編碼。
4. **已登記 RPC 目錄**：`wire.RPC_URIS` 共登記 124 個與釘釘 `9.0.8-Release.261105001` PC 用戶端一致的 URI（其中 `/r/Adaptor/IDLCalendar/batchGetEventTodos` 需保留前導空白）。
5. **壓縮回應處理**：回應或推送標頭含 `zip:true` 且主體前兩位元組為 gzip 魔術位元組 (`0x1f 0x8b`) 時，自動以 `zlib.decompressobj(31)` 解壓縮。

## QR Code 登入與工作階段建立

Web 控制台 (`web.py` 的 `LoginFlow`) 與底層 CLI (`cli.py` 與 `auth.py` 的 `QrLoginFlow`) 共用相同的 LWP 登入 RPC 與推送事件驅動確認流程：

1. 依目標版本 (`cn` 或 `global`) 建立 `LwpClient(edition=...)` 並完成 LWS 握手（Web 控制台每次產生隨機 32 位元十六進位 `did`；`cli.py` 使用 `consts.DID` 固定預設雜湊值）。
2. 送出 `/reg/init` (`reg_init_short`) 與 `/r/Adaptor/QrcodeI/generateForLwpQrV2` (`login`) ，帶入隨機產生的 `DEVICE_TICKET`（`str16` 編碼）。
3. 解析伺服器回傳的 `lwpqr_` 權杖（中國版為 `lwpqr_<uuid>`；國際版為 `lwpqr_v1_U0dVTklU:<uuid>`），組合成 QR Code URL：`http://qr.dingtalk.com/action/login?code=<lwpqr_token>`。
4. 等待使用者透過手機端掃碼並確認：
   - **`cli.py`**：透過 `wait_push_event` 依序等待 `/s/` 推送中的 `lwpqr` `scan` 與 `login` 事件（各 180 秒逾時），收到後呼叫 `/r/Adaptor/QrcodeI/qrcodeLoginForLwp` 取得憑證。
   - **Web 控制台**：監聽 `/s/` 推送（中國版或國際版 `/s/qrcode_scaned`），收到 `scan` 更新畫面為已掃碼；等待收到 `login` 確認推送（最長 300 秒，亦偵測 `cancel`/`refuse` 與長連線中斷）後才呼叫一次 `/r/Adaptor/QrcodeI/qrcodeLoginForLwp`，避免提前消耗一次性權杖。若伺服器回傳非憑證提示（如欄位 `25` 跨區提示或狀態 `400` 業務錯誤），由 `auth.parse_login_error()` 解析並直接顯示錯誤碼與說明。
5. 解碼回傳的 MessagePack 憑證為 `AuthCredentials`（包含 `uid`、`nick`、`access_token`、`access_token2`、`expired_time` 等欄位），連同 `edition` 一併儲存至磁碟。
6. 後續啟動監聽時，依帳號記錄的 `edition` 建立連線，以 `oauth_k1:` 開頭的 `access_token` 搭配 `reg_frame_template.bin` 主體送出 `/reg` (`reg_small`) ，收到 `200` 後即完成工作階段綁定。

## 本機資料儲存結構

所有執行期產生的資料皆儲存在本機使用者的 `~/.dingtalkx/` 目錄下（專案 `.gitignore` 已排除憑證與執行期資料入庫）：

```text
~/.dingtalkx/
├── console.log                       # Web 控制台與底層 LWP 運作記錄檔（受 DINGTALKX_LOG_LEVEL 控制）
├── messages.jsonl                    # 所有帳號共用的收發訊息流水記錄（每行一筆 JSON，含 account 欄位）
├── credentials.json                  # [僅 cli.py] 單帳號掃碼登入憑證摘要
├── login.msgpack                     # [僅 cli.py] 單帳號原始 MessagePack 憑證
├── listener_state.json               # [預設後備] 未指定 state_file 時的自動回覆規則檔
└── accounts/
    └── <uid>/                        # Web 控制台與 ding.py 使用的多帳號獨立目錄（4-20 位純數字 UID）
        ├── meta.json                 # 帳號基本資訊（id, uid, nick, did, edition, token, token_expired, profile, memory_review_last）
        ├── creds.msgpack             # 伺服器回傳的原始登入憑證二進位檔
        ├── settings.json             # 帳號設定（autostart, agent_backend, triggers, rules 等）
        ├── rules.json                # 監聽器自動回覆規則儲存檔（DingListener.set_rules 寫入）
        ├── agent_sessions.json       # 各會話 session_key 與 Claude/Codex session/thread ID 映射表
        ├── memory.md                 # 帳號長期記憶檔案（以 \n§\n 分隔條目，上限 2000 字）
        ├── tasks.json                # 帳號排程任務清單（按 run_at 與 id 排序）
        └── avatars/                  # 本機頭像快取（user_<uid>.jpg/.png/.webp/.gif）
```

> [!NOTE]
> `messages.jsonl` 為多帳號共用單一檔案，每筆記錄包含 `account` 欄位標註所屬帳號 UID。刪除 Web 控制台中的帳號時，系統會移除 `~/.dingtalkx/accounts/<uid>/` 整個目錄，但保留 `~/.dingtalkx/messages.jsonl` 中的歷史訊息。

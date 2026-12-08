<div align="center">

[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=FFD43B&labelColor=232838)](requirements.txt)
[![GitHub stars](https://img.shields.io/github/stars/cv-cat/DingtalkAgentX?style=flat-square&logo=github&labelColor=232838&color=E3A008)](https://github.com/cv-cat/DingtalkAgentX/stargazers)
[![DingTalk](https://img.shields.io/badge/platform-DingTalk%20%C2%B7%20%E9%87%98%E9%87%98-3370FF?style=flat-square&labelColor=232838)](#快速開始)
[![Claude Code · Codex](https://img.shields.io/badge/agent-Claude%20Code%20%C2%B7%20Codex-D97757?style=flat-square&labelColor=232838)](#核心特色)

**繁體中文**

</div>

# DingtalkAgentX

DingtalkAgentX（系統介面與部分程式碼亦記為 `DingAgentX`）是一套以 Python 3.9+ 實作的本機工具，讓釘釘個人帳號直連本機安裝的 Coding Agent（Claude Code 或 Codex）。透過手機釘釘 App 掃描 QR Code 登入後，收到的訊息可交由本機的 Claude Code 或 Codex 處理，回覆直接以本人帳號發出，無需在釘釘開放平台建立機器人。未安裝 Agent 時，亦可作為純收發、訊息封存與固定關鍵字自動回覆工具使用。

本說明涵蓋快速安裝、Web 控制台功能、運作機制、命令列工具、完整技術文件導覽與原始碼結構，適合導入人員、開發者與系統管理員快速上手；初次部署請從 [快速開始](#快速開始) 或 [快速開始與安裝指南](docs/getting-started.md) 著手。

> [!WARNING]
> **安全與合規風險提示**
>
> - **免確認模式執行風險**：啟用 Claude Code (`--dangerously-skip-permissions`) 或 Codex (`--dangerously-bypass-approvals-and-sandbox`) 時，Agent 會以無沙箱與跳過權限確認的模式執行，可在設定的工作目錄中讀寫檔案並執行任意命令。請僅對高度信任的會話與發送者啟用 Agent，詳細防護措施見 [安全模型、風險限制與疑難排解](docs/security-and-troubleshooting.md) 。
> - **非官方內部協定與帳號風險**：本專案僅供學習與研究使用，透過釘釘 PC 用戶端內部 LWS/LWP 協定運作，並非釘釘官方公開介面。自動化收發訊息可能觸發平台風控機制，導致帳號受限或停權，請參閱文末 [免責聲明](#免責聲明) 。

## 快速開始

前置條件：已安裝 Python 3.12+；若要啟用 Agent 自動回覆，本機須預先安裝 `claude`（Claude Code）或 `codex`（Codex）CLI。

```bash
git clone https://github.com/cv-cat/DingtalkAgentX.git && cd DingtalkAgentX
pip install -r requirements.txt
python -m dingtalkx.web --port 8770                     # 開啟 http://127.0.0.1:8770，掃碼頁面可切換中國版 / DingTalk 國際版
python -m dingtalkx.web --port 8770 --edition global    # 選用：將預設版本設為 DingTalk 國際版
```

完成掃碼登入後，在帳號「概览」頁啟動監聽；如需啟用 Coding Agent，於「设置」分頁選擇後端並設定觸發過濾規則後，**重新啟動帳號**即可生效。完整步驟見 [快速開始與安裝指南](docs/getting-started.md) 。

## Web 控制台

<img src="static/resource/webui-chats.png" width="100%" alt="聊天記錄">
<img src="static/resource/webui-overview.png" width="100%" alt="帳號概覽">

帳號管理、聊天記錄、手動傳訊、自動回覆規則、Coding Agent、觸發條件、長期記憶、排程任務與即時記錄皆可在 Web 控制台集中管理：

- **固定關鍵字自動回覆規則 (`rules`)**：儲存後即時熱套用至運行中的監聽器。
- **Agent 與觸發設定（後端、模型、工作目錄、長期記憶開關與 `triggers`）**：儲存後須重新啟動帳號才會生效。

## 核心特色

- **無需建立機器人**：直接使用個人釘釘帳號透過加密長連線收發訊息。
- **整合本機 Coding Agent**：支援接入本機 Claude Code 或 Codex CLI，預設每個會話維持獨立持久上下文（亦可設定為帳號全域共用）。
- **多帳號與雙版本同時在線**：每個釘釘帳號擁有獨立的 `~/.dingtalkx/accounts/<uid>/` 目錄並記錄所屬客戶端版本 (`cn` / `global`) ，同一控制台可同時登入並運行中國版與 DingTalk 國際版帳號。
- **本機優先與低暴露面**：登入憑證、設定、記憶與訊息流水全數儲存在 `~/.dingtalkx/`，Web 控制台預設僅監聽 `127.0.0.1`。

## 運作機制

- **規則優先與觸發過濾**：收到訊息時先比對完全相符的固定自動回覆規則；未命中規則且非帳號本人發出、非登入前超過 300 秒的積壓訊息，才會進入 Agent 觸發條件判定（支援前綴、關鍵字、私聊開關、會話名單、發送者名單，以及群組正文須包含 `@` 才觸發）。不符合條件的訊息僅寫入本機記錄，不進入佇列。
- **循序佇列**：每個會話（預設 `context_scope: "chat"`）配置獨立先進先出 (FIFO) 佇列，逐則循序交給 Agent 處理，不遺失訊息也不合併批次。
- **持久上下文**：每則訊息以 XML 格式傳入 Agent，附帶會話、發送者、訊息 ID、時間與正文；每個會話的 Session ID 或 Thread ID 持久化於 `agent_sessions.json`，可跨天延續對話。
- **彈性回覆**：Agent 輸出非空正文時，由控制台代為發送至釘釘；無須回覆時輸出空字串即靜默結束。
- **長期記憶與回顧**：透過 `ding.py memory` 或 Web 控制台維護每帳號共用的 `memory.md`（上限 2000 字）；可在控制台「记忆」分頁一鍵手動觸發回顧，由 Agent 整理最近 24 小時（最多 500 則）聊天記錄且不對外發訊。
- **排程任務**：透過 `ding.py task add` 預約一次性（`--in`、`--at`）或每日重複（`--daily`）任務；帳號運行期間每 20 秒掃描一次，到點後交回建立該任務的會話 Agent 處理。

## 命令列工具

專案提供兩套 CLI：`ding.py` 與 Web 控制台共用多帳號目錄 (`~/.dingtalkx/accounts/<uid>/`) ，供使用者與 Agent 子行程呼叫；`cli.py` 使用獨立單帳號憑證 (`~/.dingtalkx/credentials.json`) ，供底層 LWP 連線與 RPC 除錯。

```bash
# ding.py（須先在 Web 控制台掃碼建立帳號；多帳號環境請加 --account <uid>）
python ding.py memory add "內容"                           # 長期記憶；支援 list / add / edit / rm
python ding.py task add --in 30m --chat <chat_id> "內容"   # 排程任務（支援 --in / --at / --daily；Agent 子行程內可省略 --chat）
python ding.py chats                                       # 列出本機會話
python ding.py messages <chat_id>                          # 讀取本機訊息記錄
python ding.py send <chat_id> <text>                       # 發送文字訊息
python ding.py account                                     # 顯示目前解析的帳號 UID

# cli.py（獨立底層 LWP 工具，憑證另存於 ~/.dingtalkx/credentials.json）
python cli.py qr                                           # 終端機掃碼登入
python cli.py listen                                       # 長連線接收並印出推送事件
python cli.py send <conversation_id> <text>                # 以 credentials.json 憑證發送訊息
```

完整指令、旗標、環境變數與差異說明見 [命令列工具參考](docs/cli-reference.md) 。

## 技術文件導覽

| 文件 | 說明 | 適用角色 |
| --- | --- | --- |
| [快速開始與安裝指南](docs/getting-started.md) | 系統需求、相依套件安裝、啟動 Web 控制台、掃碼登入與首次啟用 Agent 操作步驟。 | 導入人員、初次使用者 |
| [系統架構與協定設計](docs/architecture.md) | 模組分層、訊息處理流水線、LWS 加密握手與 ChaCha20-Poly1305 記錄層、LWP 訊框與本機儲存結構。 | 開發者、協定研究人員 |
| [設定參考與 Agent 整合指南](docs/configuration-and-agent.md) | Web 控制台各分頁操作、`settings.json` 完整參數、觸發條件判定順序、長期記憶與排程任務機制。 | 導入人員、維運人員 |
| [命令列工具參考](docs/cli-reference.md) | `ding.py` 通道工具與 `cli.py` 底層協定工具的完整指令、旗標、環境變數與憑證路徑差異。 | 開發者、維運人員、Agent 工具開發者 |
| [Web 控制台 API 與程式介面參考](docs/api-reference.md) | 36 個本機 REST API 端點的請求方法、參數、回應格式與狀態碼說明，並附 `DingTalkApi` Python 方法總覽。 | 開發者、整合人員 |
| [安全模型、風險限制與疑難排解](docs/security-and-troubleshooting.md) | 權限風險控管、本機網路隔離、已知實作限制、邊界行為與常見異常排查程序。 | 系統管理員、維運人員 |
| [專案術語表](docs/GLOSSARY.md) | 全套文件採用的繁體中文標準術語與英文對照表。 | 文件維護者、所有讀者 |

## 原始碼目錄結構

```text
DingtalkAgentX/
├── cli.py                       # 底層 LWP 協定獨立 CLI（掃碼、監聽、傳訊、搜尋、原始 RPC 呼叫）
├── ding.py                      # 人工與 Agent 子行程共用的高階 CLI（記憶、排程、會話、訊息、傳訊）
├── requirements.txt             # Python 相依套件清單
├── docs/                        # 繁體中文技術文件集
├── dingtalkx/
│   ├── __init__.py              # 套件進入點（__version__ = '0.1.0'）
│   ├── consts.py                # 釘釘 9.0.8 PC 用戶端協定常數、伺服器位址、RPC URI 與推送主題
│   ├── models.py                # 登入憑證資料模型 AuthCredentials
│   ├── auth.py                  # QR Code 登入流程 QrLoginFlow 與推送事件比對
│   ├── session.py               # cli.py 單帳號憑證讀寫與 /reg 工作階段綁定
│   ├── accounts.py              # 多帳號目錄註冊表（~/.dingtalkx/accounts/<uid>/）
│   ├── api.py                   # LWP 業務 RPC 封裝 DingTalkApi 與訊息建構函式
│   ├── profile.py               # 帳號與使用者資料、會話/歷史查詢與 CSpace 頭像下載快取
│   ├── listener.py              # 單帳號長連線監聽器 DingListener、斷線重連、自動回覆規則與排程掃描
│   ├── dispatcher.py            # 觸發條件檢查、每會話 FIFO 佇列與提示詞組裝 AgentDispatcher
│   ├── agent.py                 # 本機 Coding Agent 子行程封裝（Claude Code / Codex / Null）
│   ├── memory.py                # 帳號長期記憶（memory.md，§ 分隔，2000 字上限）
│   ├── tasks.py                 # 排程任務解析、儲存與到期判斷（tasks.json）
│   ├── web.py                   # aiohttp Web 控制台後端與 36 個 REST API 端點
│   ├── reg_frame_template.bin   # /reg 工作階段註冊訊框主體範本
│   ├── web_static/
│   │   └── index.html           # Web 控制台單頁前端應用程式（SPA）
│   └── lwp/
│       ├── crypto.py            # X25519 密鑰協商與 libsodium 8 位元組 Nonce ChaCha20-Poly1305
│       ├── frame.py             # LWP 文本訊框與 Hello TLV 編解碼
│       ├── wire.py              # 標頭設定檔、客製化 MessagePack 編碼與 124 個已登記 RPC URI
│       └── client.py            # 非同步 LWP/LWS 長連線用戶端 LwpClient
└── static/resource/             # 控制台介面截圖資源
```

> [!NOTE]
> `dingtalkx/__init__.py` 定義的套件版本為 `0.1.0`，而 `dingtalkx/web.py` 的 `GET /api/meta` 回傳的控制台版本為 `0.2.0`。兩者皆為專案現行實作狀態。

## 參與貢獻

歡迎透過 GitHub 提交 Issue 與 Pull Request。

## Star 趨勢

<a href="https://cvcat.site/star-history/svg?repos=cv-cat/DingtalkAgentX&type=Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://cvcat.site/star-history/svg?repos=cv-cat/DingtalkAgentX&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://cvcat.site/star-history/svg?repos=cv-cat/DingtalkAgentX&type=Date" />
    <img alt="Star History Chart" src="https://cvcat.site/star-history/svg?repos=cv-cat/DingtalkAgentX&type=Date" />
  </picture>
</a>

## 免責聲明

<details>
<summary>展開檢視完整免責聲明</summary>

<br>

- 僅供學習與研究使用，不得用於商業或違法用途。
- 透過釘釘用戶端的內部協定運作，並非官方公開介面。使用時須遵守釘釘服務條款與當地法律。
- 自動收發訊息可能觸發平台風控，導致帳號受限或被封禁，後果須由使用者自行承擔。
- 與釘釘及其營運方無關，相關名稱與商標歸各自所有者所有。

</details>

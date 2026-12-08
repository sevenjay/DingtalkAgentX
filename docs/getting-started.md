# 快速開始與安裝指南

本指南說明如何在本機安裝 DingtalkAgentX、啟動 Web 控制台、透過手機釘釘 App 掃碼登入帳號，以及設定並驗證 Coding Agent 自動回覆功能。本指南適用於初次部署或導入本專案的使用者與導入人員。

## 前置條件

開始安裝前，確認本機環境符合以下條件：

- **Python 版本**：已安裝 Python 3.9 或以上版本，且可使用 `pip` 工具。
- **網路連線**：本機可對外連線至 TCP 連接埠 `443`（中國版連線 `lws-desktop.dingtalk.com` 或預設直連位址 `59.82.29.130`，DingTalk 國際版連線 `lws-sg.dingtalk.com`；頭像下載使用 `space.dingtalk.com`、`im.dingtalk.com`）。
- **釘釘手機端**：已安裝並登入對應版本的釘釘 App，用於掃描登入 QR Code（`+86` 手機號碼帳號使用中國版釘釘；非 `+86` 手機號碼或電子郵件帳號須使用 DingTalk 國際版）。
- **本機 Coding Agent（選用）**：
  - 若要使用 Claude Code 後端，本機環境變數 `PATH` 中須具備可執行的 `claude` 命令，且已完成 `claude` 工具自身的驗證設定。
  - 若要使用 Codex 後端，本機環境變數 `PATH` 中須具備可執行的 `codex` 命令，且已完成 `codex` 工具自身的驗證設定。
  - 若本機未安裝 Claude Code 或 Codex，仍可安裝並運行 DingtalkAgentX，但僅能使用手動收發訊息、記錄封存與固定關鍵字自動回覆規則。

## 風險與限制

開始操作前，請先瞭解以下限制與安全風險：

> [!CAUTION]
> **Agent 免確認模式權限風險**
>
> 啟用 Claude Code 或 Codex 後端時，DingtalkAgentX 會以無沙箱與跳過所有確認提示的模式啟動子行程（分別帶入 `--dangerously-skip-permissions` 與 `--dangerously-bypass-approvals-and-sandbox`）。Agent 具備在指定工作目錄中讀寫檔案與執行系統命令的能力。
>
> 在設定好觸發限制（例如指定允許的發送者或會話）之前，不要在不受信任的群組或對話中啟用 Agent。

- **非官方內部協定**：DingtalkAgentX 模擬釘釘 PC 用戶端（版本 `9.0.8-Release.261105001`）內部協定運作，自動收發行為可能觸發平台風控限制。
- **憑證有效期**：掃碼取得的登入憑證含過期時間 (`expired_time`) 。依系統介面說明，保持桌面端釘釘線上狀態有助於延長憑證有效期；憑證失效時須重新掃碼登入。
- **本機存取限制**：Web 控制台預設僅繫結 `127.0.0.1`，且未內建網頁登入驗證機制。不要在未加設認證與加密代理的情況下直接對外部網路暴露 Web 控制台。

## 安裝步驟

依序執行以下步驟安裝 DingtalkAgentX：

1. 複製專案儲存庫並進入專案目錄。

   ```bash
   git clone https://github.com/cv-cat/DingtalkAgentX.git
   cd DingtalkAgentX
   ```

2. （建議）建立並啟用獨立的 Python 虛擬環境，避免與系統全域套件衝突。

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

   Windows PowerShell 環境可執行 `.venv\Scripts\Activate.ps1`。

3. 安裝必要相依套件。

   ```bash
   pip install -r requirements.txt
   ```

   `requirements.txt` 包含以下套件：`msgpack>=1.0`、`cryptography>=42.0`、`PyNaCl>=1.5`、`qrcode[pil]>=7.4`、`aiohttp>=3.9`、`requests>=2.31`。

**預期結果**：安裝完成且無相依套件錯誤。若 `PyNaCl` 或 `cryptography` 建置失敗，先確認系統已更新 `pip` (`pip install --upgrade pip`) 與對應平台的建置工具鏈，然後重新執行第 3 步。

## 啟動 Web 控制台

執行以下命令啟動本機 Web 控制台：

```bash
python -m dingtalkx.web --port 8770
# 若主要使用非 +86 手機號碼或電子郵件帳號，可將預設版本設為國際版：
python -m dingtalkx.web --port 8770 --edition global
```

- `--port` 參數為選填，預設值為 `8770`。若連接埠已被其他程式佔用，改用其他可用連接埠（例如 `--port 8780`）。
- `--edition` 參數為選填，可選 `cn`（中國版，預設）或 `global`（DingTalk 國際版，自動套用新加坡節點 `lws-sg.dingtalk.com`、`client-glo-unit: SGUNIT` 與海外版 UA）。未指定時仍可於 Web 掃碼介面即時切換版本。
- 系統啟動後會在終端機輸出控制台網址、目前版本設定與記錄檔路徑 `~/.dingtalkx/console.log`，並自動啟動已勾選 `autostart` 的既有帳號。

**預期結果**：在瀏覽器開啟 `http://127.0.0.1:8770` 可載入控制台首頁。若瀏覽器無法連線，確認終端機程序是否仍在執行以及命令指定的連接埠號碼是否一致。

## 新增並啟動釘釘帳號

完成 Web 控制台啟動後，依以下步驟以掃碼方式登入帳號：

1. 在控制台介面進入「全部账号」頁面（`#/accounts`），選擇「添加账号」（若尚無任何帳號，入口頁會直接顯示掃碼區塊）。
   - 在掃碼面板上方依帳號歸屬選擇「中国版」或「国际版 (DingTalk)」。切換版本時系統會取消舊流程並重新產生對應機房的 QR Code。
   - 系統隨後呼叫 `POST /api/accounts/add` 建立隨機 32 字元十六進位裝置識別碼 (`did`) ，建立 LWS 連線並產生登入 QR Code。
2. 開啟對應版本的手機釘釘或 DingTalk App，使用「掃一掃」功能掃描畫面中的 QR Code。
   - 手機掃描後，控制台狀態會變為已掃碼，並提示在手機上確認。
3. 在手機端確認登入。
   - Web 控制台會監聽伺服器推送的 `lwpqr` `login` 確認事件（最長等待 300 秒），收到後立即呼叫 `qrcodeLoginForLwp` 換取憑證。確認成功後，系統將憑證與所屬版本 (`edition`) 寫入 `~/.dingtalkx/accounts/<uid>/creds.msgpack` 與 `meta.json`，並自動跳轉至帳號「概览」頁。
4. 在帳號「概览」頁選擇「启动」，啟動帳號監聽器 (`DingListener`) 。
   - 系統會自動依據 `meta.json` 記錄的 `edition` 連線至對應區域節點，依序執行 `/reg` 工作階段註冊、同步帳號資料（姓名、頭像、組織資訊）、發送同步初始化請求 (`getState`、`ackDiff`) ，並開始每 42 秒發送心跳封包。

**預期結果**：帳號狀態徽章顯示為「运行中」（綠色狀態點），且「日志」分頁記錄 `连接成功 ... /reg 200`。若狀態停留於「重连中」或出現錯誤橫幅，參閱 [安全模型、風險限制與疑難排解](security-and-troubleshooting.md) 檢查憑證與網路連線。

## 設定並啟用 Coding Agent

新加入的帳號預設 `agent_backend` 為 `none`（不接入 Agent，僅收發與記錄訊息）。若要啟用自動回覆，請依以下步驟完成設定：

> [!WARNING]
> 在啟用 Agent 之前，先決定好工作目錄 (`workdir`) 與觸發過濾規則（如發送者名單、觸發前綴或群組 `@` 限制），避免外部人員透過訊息驅動本機 Agent 執行未預期命令。

1. 在帳號頁面切換至「设置」分頁，捲動至「数字人」區塊。
2. 在「运行时」選擇要使用的 Agent 後端（`Claude Code` 或 `Codex`）。介面會顯示各後端是否已在本機安裝及版本號。
3. 視需求填入以下選項：
   - **模型**（介面標籤「模型」）：留空時，`Claude Code` 預設使用 `sonnet` 作為兜底模型；`Codex` 留空則採用 `codex` CLI 自身預設模型。
   - **逾時**（介面標籤「超时」）：單位為秒，`0` 表示不限執行時間。
   - **工作目錄**（介面標籤「工作目录」）：設定 Agent 子行程執行時的工作目錄；留空則繼承 Web 控制台行程的目前工作目錄。
   - **系統提示**（介面標籤「人设 / 系统提示」）：自訂系統提示詞；留空則使用內建預設提示。
   - **長期記憶**（介面標籤「长期记忆」）：開啟後，每次會話首次執行或記憶更新時會將 `memory.md` 注入提示詞。
4. 在「触发条件」卡片設定過濾規則（例如設定「触发前缀」、開啟「群里仅被 @ 时回复」或限定「只回复这些发送者」）。
5. 選擇「保存 Agent 设置」。
6. 返回帳號「概览」頁（或點擊「重启」按鈕），**重新啟動帳號**讓新的 Agent 設定生效。

> [!IMPORTANT]
> 在 Web 控制台修改「自动回复」固定規則並儲存時，變更會即時套用至運行中的監聽器；但修改「数字人」（Agent 後端、模型、工作目錄、觸發條件、長期記憶開關）設定後，必須**重啟帳號**才會生效。

## 驗證運作狀態

設定完成並重啟帳號後，透過以下步驟驗證端對端收發與回覆流程：

1. 在帳號「日志」分頁確認出現 `agent 已挂载: claude`（或 `codex`）與 `连接成功 ... /reg 200`。
2. 使用另一釘釘帳號向已登入帳號發送一則符合觸發條件的測試訊息（注意：監聽器啟動時間前 300 秒以上的舊積壓訊息不會觸發回覆；自己發出的訊息亦不會觸發 Agent）。
3. 觀察「日志」分頁是否依序出現收訊紀錄、`→ agent [...]` 派發紀錄、`← agent [...]` 回覆紀錄與 `send → 200` 發送結果。
4. 在「聊天记录」分頁確認訊息已正確收錄，並檢查釘釘 App 端是否收到回覆內容。

**失敗時的停止條件**：若發現 Agent 在非預期會話觸發或輸出異常，立即在帳號「概览」頁點擊「停止」中斷監聽器，並在「设置」頁將後端切回 `不接入 agent(仅收发)` 或收緊觸發條件後再重啟。

## 使用命令列獨立登入（選用）

除了 Web 控制台之外，專案亦提供 `cli.py` 與 `ding.py` 兩套命令列工具。若需以純終端機測試底層 LWP 連線，可執行：

```bash
python cli.py qr       # 終端機印出 QR Code 並將憑證存至 ~/.dingtalkx/credentials.json
python cli.py listen   # 建立長連線並將收到的推送事件輸出至標準輸出
```

注意 `cli.py` 使用的單帳號憑證檔 (`~/.dingtalkx/credentials.json`) 與 Web 控制台及 `ding.py` 使用的多帳號目錄 (`~/.dingtalkx/accounts/<uid>/`) 互相獨立。詳細命令說明見 [命令列工具參考](cli-reference.md) 。

## 下一步

- 瞭解全部設定項目、觸發優先順序、長期記憶與排程任務：閱讀 [設定參考與 Agent 整合指南](configuration-and-agent.md) 。
- 瞭解系統模組結構與 LWS/LWP 協定設計：閱讀 [系統架構與協定設計](architecture.md) 。
- 查閱 `ding.py` 與 Web API 規格：閱讀 [命令列工具參考](cli-reference.md) 或 [Web 控制台 API 參考](api-reference.md) 。

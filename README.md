# 視覺自主人機互動 Demo：空中闖關關主（階段 2：離線／mock 閉環 MVP）

岱宇國際 × 三體創新〈能理解人的無人機：基於視覺的自主人機互動系統〉。
這份程式完成「人 → 無人機理解 → 自主回應 → 持續互動」的**模擬閉環**，給組員內部測試規則、調門檻用。

> **狀態：模擬成果。** 沒有連接任何無人機，沒有實機紀錄，**不代表已通過企業驗收**。

## 快速開始

```powershell
cd hdi_demo
python run_replay.py          # 跑 19 個合成情境（不用鏡頭），更新 docs/測試結果.md
python -m unittest discover -s tests
python run_live.py            # 開筆電鏡頭玩（需要先放好骨架模型，見下方）
```

### 安裝

1. Python 3.10 以上，`pip install --user opencv-python mediapipe`（Pillow、NumPy 會一起裝好）。
2. 骨架模型（約 5.5 MB，Google 官方 MediaPipe 模型，只在即時模式需要）：

```powershell
New-Item -ItemType Directory -Force models; Invoke-WebRequest https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task -OutFile models/pose_landmarker_lite.task
```

模型下載後就完全離線執行，程式不會連網，也不會自動下載任何東西。

## 架構

```
鏡頭／影片／回放檔
  → PoseDetector（MediaPipe 骨架，最多偵測 2 人以抓「多人」）
  → GestureClassifier（規則：舉左手／舉右手／雙手 STOP／放鬆／無法判斷 + 信心）
  → SafetyGate（缺欄位、資料過期、人數、遙測、失聯、急停、操作人員）
  → GestureStabilizer（信心 ≥0.9、連續 500 ms、冷卻 1000 ms、去抖）
  → StateMachine（DISARMED / READY / RESPONDING / SAFE_STOP / MANUAL）
  → DroneAdapter（只收白名單 3 個動作）→ MockDroneAdapter（改畫面符號、模擬回執）
  → tick()：回執、回執逾時、遙測過期、鏡頭中斷、看不到人 → Logger（CSV）
```

| 檔案 | 內容 |
|---|---|
| `hdi/schema.py` | PoseEvent / Decision / Telemetry / Log（依提案建議 schema） |
| `hdi/pose_detector.py` | PoseDetector |
| `hdi/gesture_classifier.py` | GestureClassifier |
| `hdi/stabilizer.py` | 連續穩定、去抖、冷卻 |
| `hdi/safety_gate.py` | SafetyGate |
| `hdi/state_machine.py` | StateMachine 與唯一的轉移表 `TRANSITIONS` |
| `hdi/adapters.py` | 白名單、MockDroneAdapter、HardwareDroneAdapter（鎖住） |
| `hdi/logger.py`、`hdi/metrics.py` | CSV 日誌、成功／延遲統計 |
| `hdi/engine.py` | 把上面串成閉環；即時和回放共用 |
| `hdi/replay.py`、`run_replay.py` | 離線回放、可用 `--set` 改門檻 |
| `run_live.py` | 鏡頭即時預覽 |
| `make_scenarios.py` → `scenarios/` | 19 個合成情境（正常／缺漏／失敗／反例） |
| `config/policy.json` | 門檻、手勢對應、hardware 待填欄位 |
| `docs/狀態圖.md` | 由程式自動產生的狀態圖 |
| `docs/測試結果.md` | 回放實際跑出的結果與延遲 |
| `docs/操作手冊.md` | 按鍵、Demo 腳本、隱私 |

## 哪些對應實際設計、哪些只是模擬

| 項目 | 這個 Demo | 實機時 |
|---|---|---|
| 骨架辨識 | **真的跑**：MediaPipe Pose Landmarker lite，在筆電 CPU 上 | 同一套程式要移植到機上運算裝置，例如提案寫的 Raspberry Pi + Hailo-8L。fps 要在裝置上實測，模型可能要換 |
| 鏡頭 | 筆電鏡頭，人站在正前方 | 機上鏡頭，有高度、俯角、晃動，分類規則要重調 |
| 手勢分類、穩定、冷卻 | **真的跑**，邏輯和實機共用 | 門檻（0.9／500 ms／1000 ms）只是教學初值，要實測後核准 |
| 安全閘門、狀態機 | **真的跑**，邏輯和實機共用 | 同一份，但失效時的實際動作要由平台決定 |
| 無人機回應 | **模擬**：畫面上的虛擬無人機亮 A／B／! 符號 | 工程人員在 `hardware.action_whitelist` 填入受限的實機行為和速率、範圍上限 |
| `REQUEST_SAFE_STOP` | **模擬**：只顯示紅圈，代表「已請求」 | 懸停、降落或其他動作，由核准機型的失效策略決定。舊交接文件寫的「懸停」不再自行假設 |
| 遙測（電量、安全區、連線、急停） | **全部是假值**，可用按鍵注入失聯、急停、不回執 | 從飛控讀取。欄位和頻率要依 SDK 文件 |
| 回執 | **模擬**：固定 50 ms | 真實延遲要實測 |
| 指令通道 | 沒有任何 SDK 呼叫 | `HardwareDroneAdapter` 目前一定拒絕啟用，等企業提供 SDK 文件後才實作 |
| 不連網、不用雲端 | 符合，模型下載後全部本機執行 | 符合 |
| LLM | 不在即時迴路裡 | 不在即時迴路裡 |

## 「空中闖關關主」怎麼對上這版

依你的決定，第一版照提案規格先做 3 個容易分辨的手勢，把閉環和安全測完整。闖關只是**畫面上的包裝**：

- 舉左手 → 關主：挑戰開始！（`RESPONSE_A`）
- 舉右手 → 關主：下一題！（`RESPONSE_B`）
- 雙手高舉 → 暫停（STOP，優先於一切）

四個關卡（AI 反應王、一二三木頭人、平衡挑戰、拉氣球拔河）的玩法放在下一階段，會在 READY 狀態裡加一層「關卡邏輯」。安全閘門和白名單維持不變。其中一二三木頭人要判斷「靜止」，可以直接沿用現在的穩定度計算。

## 已驗證的部分（2026-12-06，本機）

- 19 個合成情境全部通過，12 個單元測試全部通過，詳見 `docs/測試結果.md`。涵蓋：正常連續閉環、只觸發一次、冷卻、規格的兩幀 E01/E02 不觸發、缺 confidence、缺遙測欄位、鏡頭中斷、不回執、失聯、遙測過期、低電量、多人、遮擋、低信心、閃爍、STOP 優先、急停不自動恢復、人工接管、事件過期。
- 用合成骨架畫出畫面，確認版面正常。

## 還沒驗證、或做不到的部分

- **還沒用真人在鏡頭前測過**：真實辨識成功率、誤觸發率、MediaPipe 的實際 fps 和延遲，都還沒有數字。要在即時模式實測後才能填，本文件不寫任何猜測值。
- 多種光線、遮擋的實拍測試（加分項）還沒做。
- 階段 1 的問題都還沒確認：機型、SDK、相機，核准場地與安全負責人，人工接管、急停、失聯、低電量的平台策略，影像同意，硬體與工程支援。在這些確認之前，`hardware` 設定全部是 null，hardware adapter 不會啟用。
- 企業驗收需要的「受控場域實機連續 Demo」：要等上述條件到齊，由操作人員執行。目前沒有任何實機紀錄。

## 階段

1. 確認設備與安全需求、定三個易分辨動作：**等企業回覆**（問題清單見交接文件第 7 節）
2. 離線視覺與 mock 閉環 MVP：**本版完成**
3. 遮擋、多人、失聯、急停回歸與人工審查：合成回歸已完成，實拍回歸和人工審查還沒做
4. 工程支援接 SDK、受控實機連續 Demo：未開始

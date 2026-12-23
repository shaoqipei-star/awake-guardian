# 防瞌睡守護者（Awake Guardian）

在 **Arduino UNO Q** 上執行的疲勞偵測系統。讀書或工作時打開它，Mac 鏡頭會持續觀察你的眼睛和嘴巴，UNO Q 在板子上即時判斷你是不是快睡著了：

- **閉眼超過 1.5 秒** → 瞌睡警報：LED 點陣由 MCU 自己以 2 Hz 閃爍「!」，RGB 燈閃紅燈，網頁發出警報聲
- **3 分鐘內打哈欠 2 次** → 疲勞提醒（黃燈）
- **頭部角度偏離超過 20 度、持續 3 秒** → 低頭提醒（黃燈）
- **3 秒沒看到臉** → 離開座位（藍燈）
- 平常 LED 點陣上的眼睛會**跟著你一起眨眼**

另外會統計眨眼頻率、打哈欠次數、警報次數，以及最近 2 分鐘的**專注分數**。

全程在本地端運算，不使用任何雲端 API，也不需要任何金鑰。

## 系統架構

```
 Mac 瀏覽器（鏡頭 + MediaPipe Face Landmarker, WebAssembly）
   │  16 個眼睛/嘴巴特徵點 + 頭部俯仰角（HTTPS + WebSocket，約 15 次/秒）
   ▼
 UNO Q Linux 端（Qualcomm QRB2210, Python）
   ├─ fatigue.py：EAR（眼睛張開比）、MAR（嘴巴張開比）
   ├─ 個人化校正：開始的 3 秒記下你清醒時的 EAR、MAR、頭部角度
   ├─ 狀態機：眨眼 / 瞌睡 / 打哈欠 / 低頭 / 離開座位
   └─ 專注分數（最近 2 分鐘專注時間比例）
   │  Bridge (RPC)
   ▼
 UNO Q MCU 端（STM32U585, Arduino）
   ├─ 8×13 LED 點陣：跟著你眨眼的眼睛、校正掃描、低頭與離開圖示
   ├─ 瞌睡警報由 MCU 自己計時閃爍（不受 Linux 端延遲影響）
   └─ RGB LED4：綠＝專注、黃＝疲勞/低頭、藍＝校正/離開、紅＝瞌睡
```

### EAR（Eye Aspect Ratio）

```
EAR = (|p2 − p6| + |p3 − p5|) / (2 × |p1 − p4|)
```

眼睛睜開時 EAR 約 0.25～0.35，閉上時趨近 0。每個人的眼睛不同，所以開始時先校正，門檻設為「你的正常 EAR × 0.72」。

## 檔案

| 路徑 | 說明 |
| --- | --- |
| `python/main.py` | Linux 端主程式：Web 伺服器、接收特徵點、控制 MCU |
| `python/fatigue.py` | EAR / MAR 計算、校正與疲勞狀態機、專注分數 |
| `python/icons.py` | LED 點陣圖示與眨眼動畫 |
| `sketch/sketch.ino` | MCU 端：LED 點陣、RGB LED、自主閃爍警報 |
| `assets/` | 網頁介面（鏡頭、狀態、EAR 即時曲線、統計、事件紀錄） |
| `assets/libs/mediapipe/` | MediaPipe Tasks Vision（WebAssembly，Apache 2.0） |
| `assets/models/face_landmarker.task` | Google MediaPipe 臉部特徵點模型（Apache 2.0） |

## 執行方式

1. 把整個資料夾複製到板子的 `~/ArduinoApps/`：
   `scp -r awake-guardian arduino@<板子名稱>.local:~/ArduinoApps/`
2. 在 Arduino App Lab 的 **My Apps** 打開 **Awake Guardian**，按 **Run**。
3. 用 Chrome 打開 `https://<板子名稱>.local:7000`，略過自簽憑證警告。
4. 按「開始守護」並允許使用鏡頭，正視鏡頭 3 秒完成校正。

## 致謝

- 臉部特徵點模型與函式庫：[MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker)（Apache 2.0）
- EAR 方法：T. Soukupová and J. Čech, “Real-Time Eye Blink Detection using Facial Landmarks,” CVWW 2016
- Socket.IO client（MIT）

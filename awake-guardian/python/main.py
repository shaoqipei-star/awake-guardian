# 防瞌睡守護者 — UNO Q Linux 端（Python）
#
# 流程：
#   Mac 瀏覽器（鏡頭 + MediaPipe Face Landmarker）
#     → WebSocket 傳 16 個眼睛/嘴巴特徵點與頭部角度（約 15 次/秒）
#   → 這裡計算 EAR / MAR、跑疲勞狀態機、算專注分數
#   → Bridge 呼叫 MCU：LED 點陣眼睛跟著你眨眼，瞌睡時由 MCU 自己閃爍警報
import sys
import threading
import time
from pathlib import Path

from arduino.app_utils import App, Bridge, Logger
from arduino.app_bricks.web_ui import WebUI

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fatigue import FatigueMonitor, features_from_points, POINT_ORDER  # noqa: E402
from icons import icon_bytes, eye_bytes, scan_bytes  # noqa: E402

logger = Logger("AwakeGuardian")

try:
    ui = WebUI(use_tls=True)  # HTTPS，瀏覽器才允許使用鏡頭
except TypeError:
    ui = WebUI()
    logger.warning("WebUI 不支援 HTTPS，請更新板子系統")

monitor = FatigueMonitor()
lock = threading.Lock()

# ---------------------------------------------------------------- MCU 輸出（只在改變時才送）
_last = {"frame": None, "rgb": None, "alarm": None}

RGB = {"off": 0, "red": 1, "green": 2, "blue": 3, "yellow": 4}


def show(frame: bytes):
    if frame != _last["frame"]:
        _last["frame"] = frame
        try:
            Bridge.call("draw", frame)
        except Exception as e:
            logger.error(f"draw 失敗: {e}")


def rgb(color: str):
    if color != _last["rgb"]:
        _last["rgb"] = color
        try:
            Bridge.call("set_rgb", RGB[color])
        except Exception as e:
            logger.error(f"set_rgb 失敗: {e}")


def alarm(on: bool):
    if on != _last["alarm"]:
        _last["alarm"] = on
        try:
            Bridge.call("set_alarm", on)
        except Exception as e:
            logger.error(f"set_alarm 失敗: {e}")


def render(state: str):
    """依照狀態更新 LED 點陣與 RGB 燈。"""
    if state == "drowsy":
        alarm(True)
        return
    alarm(False)
    if state == "calibrating":
        show(scan_bytes(int(time.time() * 8)))
        rgb("blue")
    elif state == "away":
        show(icon_bytes("away"))
        rgb("blue")
    elif state == "head_down":
        show(icon_bytes("down"))
        rgb("yellow")
    elif state == "tired":
        show(icon_bytes("tired") if int(time.time() * 2) % 2 else eye_bytes(monitor.eye_openness()))
        rgb("yellow")
    else:  # ok：LED 眼睛跟著你的眼睛開合
        show(eye_bytes(monitor.eye_openness()))
        rgb("green")


# ---------------------------------------------------------------- 接收瀏覽器資料
EVENT_TEXT = {
    "calibrated": "校正完成，開始守護",
    "blink": "眨眼",
    "yawn": "打了一個哈欠",
    "drowsy": "⚠️ 偵測到打瞌睡！",
    "head_down": "低頭太久",
    "away": "離開座位",
}


last_msg = {"t": 0.0}


def on_face(sid, data):
    last_msg["t"] = time.time()
    face = bool(data.get("face"))
    ear = mar = 0.0
    if face:
        pts = data.get("points") or []
        if len(pts) != len(POINT_ORDER):
            face = False
        else:
            ear, mar = features_from_points(pts, data.get("aspect", 4 / 3))
    pitch = float(data.get("pitch") or 0.0)

    with lock:
        events = monitor.update(face, ear, mar, pitch)
        summary = monitor.summary()
    render(summary["state"])

    for name, info in events:
        if name == "blink":
            continue  # 眨眼太頻繁，不列在事件紀錄
        ui.send_message("event", {"name": name, "text": EVENT_TEXT.get(name, name),
                                  "time": time.strftime("%H:%M:%S")})
    return summary


def on_recalibrate(sid, data):
    with lock:
        monitor.recalibrate()
    ui.send_message("event", {"name": "recalibrate", "text": "重新校正中…", "time": time.strftime("%H:%M:%S")})


def on_reset(sid, data):
    with lock:
        monitor.reset()
    ui.send_message("event", {"name": "reset", "text": "已重新開始", "time": time.strftime("%H:%M:%S")})


def on_connect(sid):
    ui.send_message("hello", {"points": POINT_ORDER})


ui.on_connect(on_connect)
ui.on_message("face", on_face)
ui.on_message("recalibrate", on_recalibrate)
ui.on_message("reset", on_reset)


# 沒有資料進來時（網頁還沒開），顯示待機的眼睛
def idle_loop():
    time.sleep(2)
    while True:
        time.sleep(0.5)
        if time.time() - last_msg["t"] > 5:
            alarm(False)
            show(eye_bytes(1.0) if int(time.time()) % 4 else icon_bytes("closed"))
            rgb("off")


threading.Thread(target=idle_loop, daemon=True).start()

App.run()

# 疲勞偵測核心（在 UNO Q 上執行）
#
# 瀏覽器每秒傳約 15 次臉部特徵點，這裡負責：
#   1. 計算 EAR（眼睛張開程度）與 MAR（嘴巴張開程度）
#   2. 個人化校正：前 3 秒記下你「正常清醒」時的數值
#   3. 狀態機：判斷眨眼、閉眼過久（瞌睡）、打哈欠、低頭、離開座位
#   4. 統計專注分數
import math
import statistics
import time
from collections import deque

# MediaPipe Face Mesh 的點編號（瀏覽器依照這個順序傳過來）
LEFT_EYE = [33, 160, 158, 133, 153, 144]    # p1..p6
RIGHT_EYE = [362, 385, 387, 263, 373, 380]
MOUTH = [13, 14, 78, 308]                   # 上唇、下唇、左嘴角、右嘴角
POINT_ORDER = LEFT_EYE + RIGHT_EYE + MOUTH

# 參數
CALIBRATION_SECONDS = 3.0
EAR_RATIO = 0.72          # 低於「你的正常 EAR × 0.72」視為閉眼
DROWSY_SECONDS = 1.5      # 連續閉眼超過 1.5 秒 → 瞌睡警報
BLINK_MAX_SECONDS = 0.5   # 0.05~0.5 秒的閉眼算一次眨眼
YAWN_SECONDS = 1.0        # 嘴巴張大超過 1 秒 → 打哈欠
HEAD_DEGREES = 20.0       # 頭部角度偏離正常超過 20 度
HEAD_SECONDS = 3.0        #   且持續 3 秒 → 低頭警告
AWAY_SECONDS = 3.0        # 超過 3 秒沒看到臉 → 離開座位
TIRED_YAWNS = 2           # 3 分鐘內打哈欠 2 次以上 → 疲勞提醒
TIRED_WINDOW = 180.0
SCORE_WINDOW = 120.0      # 專注分數看最近 2 分鐘

STATE_TEXT = {
    "calibrating": "校正中：請正視鏡頭、自然睜眼",
    "ok": "專注中",
    "tired": "有點累了：最近一直打哈欠",
    "head_down": "低頭太久了",
    "away": "沒看到你，離開座位了嗎？",
    "drowsy": "醒醒！你打瞌睡了！",
}


def _d(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def eye_aspect_ratio(p):
    """EAR = (|p2-p6| + |p3-p5|) / (2 |p1-p4|)　（Soukupová & Čech, 2016）"""
    return (_d(p[1], p[5]) + _d(p[2], p[4])) / (2.0 * _d(p[0], p[3]) + 1e-6)


def mouth_aspect_ratio(p):
    """MAR = 上下唇距離 / 左右嘴角距離"""
    return _d(p[0], p[1]) / (_d(p[2], p[3]) + 1e-6)


def features_from_points(points, aspect):
    """points: 16 個 [x, y]（0~1），依 POINT_ORDER 排列。回傳 (ear, mar)。"""
    pts = [(x * aspect, y) for x, y in points]
    left = eye_aspect_ratio(pts[0:6])
    right = eye_aspect_ratio(pts[6:12])
    mar = mouth_aspect_ratio(pts[12:16])
    return (left + right) / 2.0, mar


class FatigueMonitor:
    def __init__(self):
        self.reset()

    # ---------------------------------------------------------------- 狀態
    def reset(self):
        self.start = time.time()
        self.cal = {"ear": [], "mar": [], "pitch": []}
        self.cal_start = None
        self.base = None            # 校正後的正常值
        self.ear_thr = None
        self.yawn_thr = None
        self.closed_since = None
        self.mouth_since = None
        self.yawn_counted = False
        self.head_since = None
        self.last_face = None
        self.blinks = deque()       # 每次眨眼的時間
        self.yawns = deque()
        self.counts = {"blink": 0, "yawn": 0, "drowsy": 0, "head_down": 0, "away": 0}
        self.history = deque()      # (時間, 是否專注)
        self.state = "calibrating"
        self.prev_state = None
        self.ear = 0.0
        self.mar = 0.0
        self.pitch = 0.0
        self.closed_for = 0.0

    def recalibrate(self):
        counts = self.counts
        self.reset()
        self.counts = counts

    # ---------------------------------------------------------------- 主流程
    def update(self, face, ear=0.0, mar=0.0, pitch=0.0, now=None):
        """每收到一筆資料呼叫一次，回傳新產生的事件清單。"""
        now = now or time.time()
        events = []
        self.ear, self.mar, self.pitch = ear, mar, pitch

        if face:
            self.last_face = now

        # 1. 校正
        if self.base is None:
            if face:
                if self.cal_start is None:
                    self.cal_start = now
                self.cal["ear"].append(ear)
                self.cal["mar"].append(mar)
                self.cal["pitch"].append(pitch)
                if now - self.cal_start >= CALIBRATION_SECONDS and len(self.cal["ear"]) >= 10:
                    self.base = {k: statistics.median(v) for k, v in self.cal.items()}
                    self.ear_thr = max(0.10, self.base["ear"] * EAR_RATIO)
                    self.yawn_thr = max(0.45, self.base["mar"] + 0.35)
                    events.append(("calibrated", self.base))
            self.state = "calibrating"
            return self._finish(events, now)

        # 2. 沒看到臉
        if not face:
            self.closed_since = None
            self.mouth_since = None
            self.head_since = None
            away = self.last_face is None or now - self.last_face >= AWAY_SECONDS
            if away and self.state != "away":
                self.counts["away"] += 1
                events.append(("away", None))
            self.state = "away" if away else self.state
            return self._finish(events, now)

        # 3. 眼睛
        closed = ear < self.ear_thr
        if closed:
            if self.closed_since is None:
                self.closed_since = now
            self.closed_for = now - self.closed_since
        else:
            if self.closed_since is not None:
                dur = now - self.closed_since
                if 0.05 <= dur <= BLINK_MAX_SECONDS:
                    self.blinks.append(now)
                    self.counts["blink"] += 1
                    events.append(("blink", round(dur, 2)))
            self.closed_since = None
            self.closed_for = 0.0
        drowsy = closed and self.closed_for >= DROWSY_SECONDS

        # 4. 嘴巴（打哈欠）
        if mar > self.yawn_thr:
            if self.mouth_since is None:
                self.mouth_since = now
                self.yawn_counted = False
            if not self.yawn_counted and now - self.mouth_since >= YAWN_SECONDS:
                self.yawn_counted = True
                self.yawns.append(now)
                self.counts["yawn"] += 1
                events.append(("yawn", None))
        else:
            self.mouth_since = None

        # 5. 頭部角度
        head_off = abs(pitch - self.base["pitch"]) > HEAD_DEGREES
        if head_off:
            if self.head_since is None:
                self.head_since = now
        else:
            self.head_since = None
        head_down = self.head_since is not None and now - self.head_since >= HEAD_SECONDS

        while self.yawns and now - self.yawns[0] > TIRED_WINDOW:
            self.yawns.popleft()
        tired = len(self.yawns) >= TIRED_YAWNS

        # 6. 決定狀態（優先順序：瞌睡 > 低頭 > 疲勞 > 專注）
        if drowsy:
            new = "drowsy"
        elif head_down:
            new = "head_down"
        elif tired:
            new = "tired"
        else:
            new = "ok"
        if new != self.state and new in ("drowsy", "head_down"):
            self.counts[new] += 1
            events.append((new, None))
        self.state = new
        return self._finish(events, now)

    def _finish(self, events, now):
        if self.base is not None:
            self.history.append((now, self.state in ("ok", "tired")))
        while self.history and now - self.history[0][0] > SCORE_WINDOW:
            self.history.popleft()
        while self.blinks and now - self.blinks[0] > 60:
            self.blinks.popleft()
        return events

    # ---------------------------------------------------------------- 給網頁的摘要
    def focus_score(self):
        if not self.history:
            return 100
        return round(100 * sum(1 for _, ok in self.history if ok) / len(self.history))

    def eye_openness(self):
        """0（閉）~ 1（正常睜開），給 LED 點陣的眼睛動畫用。"""
        if self.base is None or self.ear_thr is None:
            return 1.0
        lo = self.ear_thr * 0.85
        return max(0.0, min(1.0, (self.ear - lo) / (self.base["ear"] - lo + 1e-6)))

    def summary(self):
        return {
            "state": self.state,
            "text": STATE_TEXT[self.state],
            "ear": round(self.ear, 3),
            "mar": round(self.mar, 3),
            "pitch": round(self.pitch, 1),
            "ear_thr": round(self.ear_thr, 3) if self.ear_thr else None,
            "base": {k: round(v, 3) for k, v in self.base.items()} if self.base else None,
            "closed_for": round(self.closed_for, 1),
            "blinks_per_min": len(self.blinks),
            "counts": dict(self.counts),
            "score": self.focus_score(),
            "elapsed": int(time.time() - self.start),
        }

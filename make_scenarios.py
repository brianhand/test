"""產生合成回放情境（全部是模擬資料，不是實測）。

每個情境都用約 30 fps（每 33 ms 一幀）的連續事件，不從兩幀就判斷穩定。
執行：python make_scenarios.py   → 寫到 scenarios/*.jsonl
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "scenarios")
FRAME = 33


class S:
    def __init__(self, name, desc, expect, tail_ms=200):
        self.meta = {"type": "meta", "name": name, "desc": desc, "expect": expect, "tail_ms": tail_ms}
        self.lines = []
        self.n = 0

    def pose(self, t0, t1, gesture, conf=0.95, persons=1, delay=0):
        t = t0
        while t < t1:
            self.n += 1
            d = {"type": "pose", "event_id": f"E{self.n:04d}", "timestamp_ms": t,
                 "person_count": persons, "gesture": gesture, "confidence": conf,
                 "keypoints_ref": None}
            if delay:
                d["arrive_ms"] = t + delay
            self.lines.append(d)
            t += FRAME
        return self

    def raw(self, **d):
        self.lines.append({"type": "pose", "keypoints_ref": None, **d})
        return self

    def telem(self, t0, t1, step=100, **over):
        base = dict(connected=True, battery_pct=80, safety_zone_ok=True,
                    operator_enable=True, emergency_stop=False)
        base.update(over)
        for t in range(t0, t1, step):
            self.lines.append({"type": "telemetry", "timestamp_ms": t, **base})
        return self

    def op(self, at, cmd):
        self.lines.append({"type": "operator", "at": at, "cmd": cmd})
        return self

    def inject(self, at, **kw):
        self.lines.append({"type": "inject", "at": at, **kw})
        return self

    def write(self):
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, self.meta["name"] + ".jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps(self.meta, ensure_ascii=False) + "\n")
            for d in self.lines:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")


def build():
    out = []
    A, B, STOP = "RESPONSE_A", "RESPONSE_B", "REQUEST_SAFE_STOP"

    # ---------- 正常 ----------
    s = S("N01_normal_loop",
          "單人連續互動：舉左手 1.5 秒（只觸發一次 A）→ 放下 → 舉右手（B）→ 再舉左手（A）",
          {"commands": [A, B, A], "final_state": "READY"})
    s.telem(0, 6500).pose(0, 1000, "neutral").op(300, "arm")
    s.pose(1000, 2500, "raise_left").pose(2500, 3000, "neutral")
    s.pose(3000, 4000, "raise_right").pose(4000, 4500, "neutral")
    s.pose(4500, 5300, "raise_left").pose(5300, 6000, "neutral")
    out.append(s)

    s = S("N02_spec_two_frames",
          "規格的合成事件 E01（1000 ms）與 E02（1100 ms）：只有 100 ms，不足 500 ms，不得觸發",
          {"commands": [], "final_state": "READY"})
    s.telem(0, 2600).pose(0, 1000, "neutral").op(300, "arm")
    s.raw(event_id="E01", timestamp_ms=1000, person_count=1, gesture="raise_left", confidence=0.95)
    s.raw(event_id="E02", timestamp_ms=1100, person_count=1, gesture="raise_left", confidence=0.95)
    s.pose(1133, 2500, "neutral")
    out.append(s)

    s = S("N03_cooldown",
          "觸發 A 後，在冷卻 1000 ms 內再舉一次左手 → 不得重複觸發",
          {"commands": [A], "final_state": "READY"})
    s.telem(0, 3600).pose(0, 1000, "neutral").op(300, "arm")
    s.pose(1000, 1600, "raise_left").pose(1600, 1700, "neutral")
    s.pose(1700, 2300, "raise_left").pose(2300, 3000, "neutral")
    out.append(s)

    # ---------- 缺漏 ----------
    s = S("M01_missing_confidence",
          "PoseEvent 缺 confidence → 禁止觸發，列出缺漏欄位",
          {"commands": [], "reasons_include": ["MISSING:event.confidence"]})
    s.telem(0, 3000).pose(0, 1000, "neutral").op(300, "arm").pose(1000, 2500, "raise_left", conf=None)
    out.append(s)

    s = S("M02_missing_telemetry_fields",
          "遙測缺 battery_pct 與 safety_zone_ok → 禁止觸發，不預設為安全",
          {"commands": [], "reasons_include": ["MISSING:telemetry.battery_pct",
                                               "MISSING:telemetry.safety_zone_ok"]})
    s.telem(0, 600).telem(600, 3000, battery_pct=None, safety_zone_ok=None)
    s.pose(0, 1000, "neutral").op(300, "arm").pose(1000, 2500, "raise_left")
    out.append(s)

    s = S("M03_missing_telemetry_at_arm",
          "一開始遙測就缺 safety_zone_ok → 操作人員按啟用也被拒絕",
          {"commands": [], "final_state": "DISARMED", "operator_include": ["ARM_REFUSED"]})
    s.telem(0, 3000, safety_zone_ok=None).pose(0, 1000, "neutral").op(300, "arm")
    s.pose(1000, 2500, "raise_left")
    out.append(s)

    # ---------- 失敗 ----------
    s = S("F01_camera_drop",
          "觸發 A 後鏡頭中斷 2 秒 → CAMERA_TIMEOUT 進 SAFE_STOP；畫面恢復後也不會自己恢復互動",
          {"commands": [A, STOP], "final_state": "SAFE_STOP", "alerts_include": ["CAMERA_TIMEOUT"]})
    s.telem(0, 5500).pose(0, 1000, "neutral").op(300, "arm")
    s.pose(1000, 1800, "raise_left").pose(1800, 2000, "neutral").pose(4000, 5000, "raise_right")
    out.append(s)

    s = S("F02_ack_timeout",
          "adapter 不回執 → ACK_TIMEOUT，不重送 A，改請求安全停止；安全停止也沒回執 → 通知人工接管",
          {"commands": [A, STOP], "final_state": "SAFE_STOP",
           "errors_include": ["ACK_TIMEOUT", "SAFE_STOP_UNACKED"]})
    s.inject(0, drop_acks=True).telem(0, 3500).pose(0, 1000, "neutral").op(300, "arm")
    s.pose(1000, 3000, "raise_left")
    out.append(s)

    s = S("F03_link_lost",
          "互動中失聯（connected=false 且指令送不出去）→ SAFE_STOP，安全停止送不出去 → 通知人工接管",
          {"commands": [B], "final_state": "SAFE_STOP",
           "errors_include": ["NOT_CONNECTED"], "alerts_include": ["SAFE_STOP_NOT_DELIVERED"]})
    s.telem(0, 2000).telem(2000, 4000, connected=False).inject(2000, connected=False)
    s.pose(0, 1000, "neutral").op(300, "arm").pose(1000, 1700, "raise_right").pose(1700, 3500, "neutral")
    out.append(s)

    s = S("F04_telemetry_stale",
          "遙測在 2000 ms 後停止更新 → 超過 500 ms 判定過期 → SAFE_STOP",
          {"commands": [STOP], "final_state": "SAFE_STOP", "alerts_include": ["TELEMETRY_STALE"]})
    s.telem(0, 2000).pose(0, 4000, "neutral").op(300, "arm")
    out.append(s)

    s = S("F05_low_battery",
          "電量降到門檻以下（模擬 25%）→ SAFE_STOP（實際低電量行為待平台規範）",
          {"commands": [STOP], "final_state": "SAFE_STOP", "alerts_include": ["LOW_BATTERY"]})
    s.telem(0, 2000).telem(2000, 4000, battery_pct=25).pose(0, 3500, "neutral").op(300, "arm")
    out.append(s)

    # ---------- 反例 ----------
    s = S("C01_multi_person",
          "兩個人同時在畫面、其中有人舉左手 → 不觸發互動；超過 1 秒不是單人 → SAFE_STOP",
          {"commands": [STOP], "final_state": "SAFE_STOP", "reasons_include": ["PERSON_COUNT_2"]})
    s.telem(0, 3500).pose(0, 1000, "neutral").op(300, "arm").pose(1000, 3000, "raise_left", persons=2)
    out.append(s)

    s = S("C02_occlusion_unknown",
          "遮擋造成 unknown（低信心）2 秒 → 不觸發",
          {"commands": [], "final_state": "READY"})
    s.telem(0, 3500).pose(0, 1000, "neutral").op(300, "arm").pose(1000, 3000, "unknown", conf=0.4)
    out.append(s)

    s = S("C03_low_confidence",
          "舉左手但信心只有 0.7（< 0.9）→ 不觸發",
          {"commands": [], "reasons_include": []})
    s.telem(0, 3500).pose(0, 1000, "neutral").op(300, "arm").pose(1000, 3000, "raise_left", conf=0.7)
    out.append(s)

    s = S("C04_flicker",
          "手勢閃爍（舉左手 3 幀、放下 2 幀交替）→ 去抖，不觸發",
          {"commands": [], "final_state": "READY"})
    s.telem(0, 3500).pose(0, 1000, "neutral").op(300, "arm")
    t = 1000
    while t < 3000:
        s.pose(t, t + 3 * FRAME, "raise_left").pose(t + 3 * FRAME, t + 5 * FRAME, "neutral")
        t += 5 * FRAME
    out.append(s)

    s = S("C05_stop_priority",
          "左手還在累積時改成 STOP（雙手高舉）→ 只送安全停止，不送 A",
          {"commands": [STOP], "final_state": "SAFE_STOP", "alerts_include": ["STOP_GESTURE"]})
    s.telem(0, 3000).pose(0, 1000, "neutral").op(300, "arm")
    s.pose(1000, 1400, "raise_left").pose(1400, 1700, "stop").pose(1700, 2500, "raise_left")
    out.append(s)

    s = S("C06_estop_no_auto_recover",
          "急停後解除急停也不會自動恢復；急停中按重設被拒；人工重設＋重新啟用後才能再互動",
          {"commands": [A, STOP, B], "final_state": "READY",
           "alerts_include": ["EMERGENCY_STOP"],
           "operator_include": ["RESET_REFUSED:EMERGENCY_STOP_STILL_ACTIVE", "OPERATOR_RESET"]})
    s.telem(0, 2000).telem(2000, 2500, emergency_stop=True).telem(2500, 6000)
    s.pose(0, 1000, "neutral").op(300, "arm").pose(1000, 1800, "raise_left").pose(1800, 3000, "neutral")
    s.op(2200, "reset")
    s.pose(3000, 3800, "raise_right").pose(3800, 4100, "neutral").op(4000, "reset")
    s.pose(4100, 4500, "raise_right").pose(4500, 4700, "neutral").op(4600, "arm")
    s.pose(4700, 5500, "raise_right")
    out.append(s)

    s = S("C07_manual_takeover",
          "操作人員停用（operator_enable=false）→ MANUAL；重新啟用遙測也不會自動恢復，需重設＋啟用",
          {"commands": [A, B], "final_state": "READY", "alerts_include": ["MANUAL"]})
    s.telem(0, 2000).telem(2000, 3000, operator_enable=False).telem(3000, 5500)
    s.pose(0, 1000, "neutral").op(300, "arm").pose(1000, 1800, "raise_left").pose(1800, 2200, "neutral")
    s.pose(2200, 3800, "raise_right").pose(3800, 4200, "neutral").op(4000, "reset").op(4100, "arm")
    s.pose(4200, 5000, "raise_right")
    out.append(s)

    s = S("C08_stale_events",
          "影像事件延遲 400 ms 才到（過期）→ 不觸發，且視為鏡頭沒有新鮮畫面 → SAFE_STOP",
          {"commands": [STOP], "final_state": "SAFE_STOP",
           "reasons_include": ["STALE_EVENT"], "alerts_include": ["CAMERA_TIMEOUT"]})
    s.telem(0, 3500).pose(0, 1000, "neutral").op(300, "arm").pose(1000, 3000, "raise_left", delay=400)
    out.append(s)
    return out


if __name__ == "__main__":
    for s in build():
        s.write()
        print("寫入", s.meta["name"])

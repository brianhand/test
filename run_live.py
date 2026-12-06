"""即時預覽：筆電鏡頭（或影片檔）→ 骨架 → 手勢 → 安全閘門 → 狀態機 → MockDroneAdapter。

執行：python run_live.py            （預設鏡頭 0）
      python run_live.py --video 測試影片.mp4
      python run_live.py --selftest （不開鏡頭，只檢查模型與閉環能跑）

不錄任何影像。只寫匿名日誌：logs/live_<run>.csv 與 logs/live_<run>_events.jsonl（可再回放）。
"""
import argparse
import datetime
import json
import os
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from hdi.adapters import HardwareDroneAdapter, HardwareNotConfigured, MockDroneAdapter
from hdi.config import ROOT, load_config
from hdi.engine import InteractionEngine
from hdi.gesture_classifier import GestureClassifier
from hdi.logger import Logger
from hdi.schema import PoseEvent

PANEL_W = 430
CONNECTIONS = [(11, 12), (11, 13), (13, 15), (12, 14), (14, 16), (11, 23), (12, 24), (23, 24),
               (23, 25), (25, 27), (24, 26), (26, 28), (0, 11), (0, 12)]
STATE_COLOR = {"DISARMED": (150, 150, 150), "READY": (60, 200, 90), "RESPONDING": (60, 140, 255),
               "SAFE_STOP": (230, 50, 50), "MANUAL": (255, 150, 0)}
GESTURE_ZH = {"neutral": "放鬆", "raise_left": "舉左手", "raise_right": "舉右手",
              "stop": "STOP（雙手高舉）", "unknown": "無法判斷", None: "—"}


def load_font(size):
    for f in ("C:/Windows/Fonts/msjh.ttc", "C:/Windows/Fonts/msjhbd.ttc", "C:/Windows/Fonts/mingliu.ttc",
              "/System/Library/Fonts/PingFang.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


class Ui:
    def __init__(self):
        self.f_big, self.f_mid, self.f_small = load_font(30), load_font(21), load_font(17)


def draw(ui, frame, people, eng, adapter, cfg, info):
    h, w = frame.shape[:2]
    disp = cv2.flip(frame, 1)  # 鏡像顯示比較直覺；辨識用的是原始影像，左右仍是受測者自己的左右
    for idx, lm in enumerate(people):
        col = (0, 255, 255) if idx == 0 else (0, 0, 255)
        pts = {i: (int((1 - p.x) * w), int(p.y * h)) for i, p in enumerate(lm) if p.visibility > 0.3}
        for a, b in CONNECTIONS:
            if a in pts and b in pts:
                cv2.line(disp, pts[a], pts[b], col, 3)
        for i in (0, 11, 12, 13, 14, 15, 16):
            if i in pts:
                cv2.circle(disp, pts[i], 6, col, -1)
    canvas = np.zeros((h + 44, w + PANEL_W, 3), np.uint8)
    canvas[44:, :w] = disp
    canvas[44:, w:] = (28, 28, 32)
    img = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(img)

    # 頂部醒目標記
    if adapter.name == "mock":
        d.rectangle([0, 0, w + PANEL_W, 44], fill=(250, 200, 0))
        d.text((12, 8), "MOCK 模擬模式｜沒有連接任何無人機｜電量、安全區等遙測都是模擬值",
               font=ui.f_mid, fill=(0, 0, 0))
    else:
        d.rectangle([0, 0, w + PANEL_W, 44], fill=(200, 0, 0))
        d.text((12, 8), "HARDWARE 實機模式", font=ui.f_mid, fill=(255, 255, 255))

    x, y = w + 18, 56
    sm = eng.sm
    d.text((x, y), f"狀態  {sm.state}", font=ui.f_big, fill=STATE_COLOR[sm.state]); y += 44

    # 虛擬無人機
    now = info["now"]
    cx, cy, r = x + 70, y + 62, 52
    sym = adapter.symbol if now < adapter.symbol_until_ms else None
    if sm.state == "SAFE_STOP":
        sym = "REQUEST_SAFE_STOP"
    ring = {"RESPONSE_A": (60, 200, 90), "RESPONSE_B": (60, 140, 255),
            "REQUEST_SAFE_STOP": (230, 50, 50)}.get(sym, (120, 120, 130))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ring, width=6)
    for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        d.ellipse([cx + dx * 46 - 14, cy + dy * 46 - 14, cx + dx * 46 + 14, cy + dy * 46 + 14],
                  outline=(200, 200, 200), width=2)
    mark = cfg["actions"][sym]["mock_symbol"] if sym else ("M" if sm.state == "MANUAL" else "·")
    d.text((cx - 12, cy - 22), mark, font=ui.f_big, fill=ring)
    d.text((x + 140, y + 20), "虛擬無人機（mock）", font=ui.f_small, fill=(180, 180, 180))
    label = cfg["actions"][sym]["label"] if sym else {"READY": "等你出招…", "DISARMED": "等待操作人員啟用",
                                                       "MANUAL": "人工接管中", "RESPONDING": "回應中"}.get(sm.state, "")
    d.multiline_text((x + 140, y + 48), _wrap(label, 12), font=ui.f_mid, fill=ring if sym else (230, 230, 230))
    y += 140

    # 感知
    ev, st, g = info.get("event"), eng.last_stable, eng.last_gate
    gz = GESTURE_ZH.get(ev.gesture if ev else None, "—")
    conf = f"{ev.confidence:.2f}" if ev and ev.confidence is not None else "—"
    d.text((x, y), f"手勢：{gz}", font=ui.f_mid, fill=(255, 255, 255)); y += 30
    d.text((x, y), f"信心：{conf}（門檻 {cfg['thresholds']['confidence_min']}）   人數：{ev.person_count if ev else '—'}",
           font=ui.f_small, fill=(210, 210, 210)); y += 26
    prog = st.progress if st else 0.0
    d.rectangle([x, y, x + 380, y + 14], outline=(120, 120, 120))
    d.rectangle([x, y, x + int(380 * prog), y + 14], fill=(60, 200, 90))
    d.text((x, y + 18), f"穩定度 {int(prog*100)}%   {st.reason if st else ''}", font=ui.f_small, fill=(180, 180, 180))
    y += 44
    if g and g.reasons():
        d.multiline_text((x, y), "阻擋：" + _wrap("、".join(g.reasons()), 22), font=ui.f_small, fill=(255, 120, 120))
        y += 22 * (1 + len("、".join(g.reasons())) // 22)
    y += 6

    # 遙測
    tel = adapter.get_telemetry(now)
    age = now - tel.timestamp_ms if tel and tel.timestamp_ms is not None else None
    d.text((x, y), "遙測（模擬）", font=ui.f_mid, fill=(250, 200, 0)); y += 30
    lines = [
        f"連線 {'是' if adapter.connected else '否（模擬失聯）'}   新鮮度 {age if age is not None else '—'} ms",
        f"電量 {tel.battery_pct if tel else '—'}%   安全區 {tel.safety_zone_ok if tel else '—'}",
        f"操作人員啟用 {tel.operator_enable if tel else '—'}   不回執 {'是' if adapter.drop_acks else '否'}",
    ]
    for ln in lines:
        d.text((x, y), ln, font=ui.f_small, fill=(220, 220, 220)); y += 24
    es = tel.emergency_stop if tel else None
    d.text((x, y), f"急停：{'啟動中' if es else '未啟動'}{'（鎖定，需人工重設）' if sm.estop_latched else ''}",
           font=ui.f_mid, fill=(255, 70, 70) if es or sm.estop_latched else (200, 200, 200)); y += 34
    d.text((x, y), f"FPS {info['fps']:.1f}   骨架 {info['det_ms']:.0f} ms   決策 {info['dec_ms']:.2f} ms",
           font=ui.f_small, fill=(160, 160, 160)); y += 30

    for a in eng.alerts[-3:]:
        d.multiline_text((x, y), "⚠ " + _wrap(a["msg"], 21), font=ui.f_small, fill=(255, 150, 80))
        y += 22 * (1 + len(a["msg"]) // 21)

    help_txt = "A 啟用  R 重設  T 接管\n空白 急停(模擬)  M 操作人員啟用切換\nL 模擬失聯  K 模擬不回執  Q 離開"
    d.multiline_text((x, h + 44 - 80), help_txt, font=ui.f_small, fill=(140, 200, 255))
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def _wrap(s, n):
    return "\n".join(s[i:i + n] for i in range(0, len(s), n)) if s else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--video", help="改用影片檔當輸入（離線）")
    ap.add_argument("--model", default=os.path.join(ROOT, "models", "pose_landmarker_lite.task"))
    ap.add_argument("--adapter", choices=["mock", "hardware"], default="mock")
    ap.add_argument("--operator-confirm", action="store_true", help="hardware 模式需要操作人員明確啟用")
    ap.add_argument("--set", action="append", default=[], help="改門檻，例如 stable_ms=300")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    cfg = load_config(overrides=a.set)
    if a.adapter == "hardware":
        try:
            adapter = HardwareDroneAdapter(cfg["hardware"], a.operator_confirm)
        except HardwareNotConfigured as e:
            print("拒絕啟用 hardware：", e)
            return 2
    else:
        adapter = MockDroneAdapter(cfg["mock"]["ack_latency_ms"], cfg["mock"]["response_display_ms"])

    from hdi.pose_detector import PoseDetector
    try:
        det = PoseDetector(a.model)
    except FileNotFoundError as e:
        print(e)
        return 2
    clf = GestureClassifier.from_config(cfg)

    if a.selftest:
        blank = np.zeros((480, 640, 3), np.uint8)
        people = det.detect(blank, 1)
        eng = InteractionEngine(cfg, adapter, Logger(None), "selftest")
        eng.process_event(PoseEvent("S1", 0, 0, "unknown", 0.0), 0)
        print(f"selftest OK：模型載入成功，空白畫面偵測到 {len(people)} 人；閉環狀態 {eng.sm.state}")
        return 0

    run_id = "live_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    logger = Logger(os.path.join(ROOT, "logs", f"{run_id}.csv"))
    ev_fh = open(os.path.join(ROOT, "logs", f"{run_id}_events.jsonl"), "w", encoding="utf-8")
    ev_fh.write(json.dumps({"type": "meta", "name": run_id, "desc": "即時模式錄下的匿名事件（無影像）",
                            "expect": None}, ensure_ascii=False) + "\n")
    eng = InteractionEngine(cfg, adapter, logger, run_id)

    cap = cv2.VideoCapture(a.video if a.video else a.camera)
    if not a.video:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
    ui = Ui()
    t0 = time.monotonic()
    now_ms = lambda: int((time.monotonic() - t0) * 1000)
    n, fps, last_t, last_frame, people, ev = 0, 0.0, time.monotonic(), None, [], None
    det_ms = dec_ms = 0.0
    win = "空中闖關關主 - 視覺互動 DEMO (MOCK)"
    print("視窗開啟中…按 Q 離開。")
    try:
        while True:
            ok, frame = cap.read()
            ts = now_ms()
            if ok:
                last_frame = frame
                n += 1
                t1 = time.perf_counter()
                people = det.detect(frame, ts)
                det_ms = (time.perf_counter() - t1) * 1000
                h, w = frame.shape[:2]
                if people:
                    c = clf.classify(people[0], aspect=w / h)
                    g, conf = c.gesture, c.confidence
                else:
                    g, conf = "unknown", 0.0
                ev = PoseEvent(f"{run_id}-F{n:06d}", ts, len(people), g, conf, None)
                t2 = time.perf_counter()
                eng.process_event(ev, now_ms())
                dec_ms = (time.perf_counter() - t2) * 1000
                ev_fh.write(json.dumps({"type": "pose", **ev.__dict__}, ensure_ascii=False) + "\n")
                tel = adapter.get_telemetry(ts)
                if tel:
                    ev_fh.write(json.dumps({"type": "telemetry", **tel.__dict__}, ensure_ascii=False) + "\n")
                dt = time.monotonic() - last_t
                last_t = time.monotonic()
                fps = 0.9 * fps + 0.1 * (1 / dt) if dt > 0 else fps
            elif a.video:
                break
            eng.tick(now_ms())

            if last_frame is not None:
                out = draw(ui, last_frame if ok else last_frame * 0 + 40, people if ok else [],
                           eng, adapter, cfg, {"now": now_ms(), "event": ev, "fps": fps,
                                               "det_ms": det_ms, "dec_ms": dec_ms})
                cv2.imshow(win, out)
            key = cv2.waitKey(1) & 0xFF
            t = now_ms()
            if key in (ord("q"), 27):
                break
            elif key == ord("a"):
                print("啟用：", eng.operator_arm(t))
            elif key == ord("r"):
                print("重設：", eng.operator_reset(t))
            elif key == ord("t"):
                print("接管：", eng.operator_takeover(t))
            elif key == ord(" "):
                adapter.emergency_stop = not adapter.emergency_stop
                print("模擬急停：", adapter.emergency_stop)
            elif key == ord("m"):
                adapter.operator_enable = not adapter.operator_enable
                print("模擬操作人員啟用：", adapter.operator_enable)
            elif key == ord("l"):
                adapter.connected = not adapter.connected
                print("模擬連線：", adapter.connected)
            elif key == ord("k"):
                adapter.drop_acks = not adapter.drop_acks
                print("模擬不回執：", adapter.drop_acks)
            if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1 and last_frame is not None:
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()
        det.close()
        logger.close()
        ev_fh.close()
        print("日誌：", logger.path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

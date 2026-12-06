"""離線回放（可調門檻）。

例：
  python run_replay.py                                   # 跑全部情境，寫 docs/測試結果.md
  python run_replay.py scenarios/N01_normal_loop.jsonl   # 只跑一個並印出摘要
  python run_replay.py scenarios/C03_low_confidence.jsonl --set confidence_min=0.6
  python run_replay.py logs/live_xxx_events.jsonl        # 回放即時模式錄下的匿名事件
"""
import argparse
import datetime
import glob
import json
import os
import sys

from hdi.config import ROOT, load_config
from hdi.replay import check_expectations, run_scenario


def run_one(path, overrides):
    cfg = load_config(overrides=overrides)
    name = os.path.splitext(os.path.basename(path))[0]
    log = os.path.join(ROOT, "logs", f"replay_{name}.csv")
    meta, s, _ = run_scenario(path, cfg, log, run_id=name)
    fails = check_expectations(meta, s) if meta.get("expect") is not None else []
    return name, meta, s, fails, log, cfg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", nargs="?")
    ap.add_argument("--set", action="append", default=[], help="改門檻，例如 stable_ms=300")
    a = ap.parse_args()

    if a.scenario:
        name, meta, s, fails, log, cfg = run_one(a.scenario, a.set)
        print(f"情境：{name}  policy_version={cfg['policy_version']}")
        print(meta.get("desc", ""))
        print(json.dumps(s, ensure_ascii=False, indent=2))
        if meta.get("expect"):
            print("結果：", "通過" if not fails else "未通過")
            for f in fails:
                print("  -", f)
        print("日誌：", log)
        return 0 if not fails else 1

    paths = sorted(glob.glob(os.path.join(ROOT, "scenarios", "*.jsonl")))
    rows, all_ok, normal = [], True, None
    for p in paths:
        name, meta, s, fails, log, cfg = run_one(p, a.set)
        all_ok &= not fails
        if name == "N01_normal_loop":
            normal = s
        rows.append((name, meta, s, fails))
        print(("通過  " if not fails else "未通過") + "  " + name)
        for f in fails:
            print("        -", f)

    if a.set:
        return 0 if all_ok else 1

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    md = [f"# 測試結果（離線合成回放）", "",
          f"> 產生時間：{now}；policy_version：`{cfg['policy_version']}`；adapter：**mock**。",
          "> 這些全是**合成事件**跑出來的結果，證明決策邏輯與安全路徑照設計運作；"
          "**不代表**真實鏡頭的辨識成功率，也**不是**實機驗收。", "",
          f"共 {len(rows)} 個情境，通過 {sum(1 for r in rows if not r[3])} 個。", "",
          "| 情境 | 說明 | 送出的指令 | 最終狀態 | 結果 |", "|---|---|---|---|---|"]
    for name, meta, s, fails in rows:
        cmds = "、".join(s["commands"]) or "（無）"
        res = "通過" if not fails else "未通過：" + "；".join(fails)
        md.append(f"| {name} | {meta.get('desc','')} | {cmds} | {s['final_state']} | {res} |")
    if normal:
        md += ["", "## 延遲（N01 正常閉環，合成時鐘）", "",
               "| 區段 | 次數 | 最小 | 中位數 | 最大 |", "|---|---|---|---|---|"]
        for k, v in normal["latency_ms"].items():
            if v["n"]:
                md.append(f"| {k} | {v['n']} | {v['min']} ms | {v['median']} ms | {v['max']} ms |")
        p = normal["proc_ms_per_event"]
        md.append(f"| 每幀決策處理時間（本機實測） | {p['n']} | {p['min']} ms | {p['median']} ms | {p['max']} ms |")
        md += ["", "- 「手勢開始→決策」主要是刻意設定的 500 ms 穩定等待（加上幀間隔），不是運算慢。",
               "- 「決策→回執」是 MockDroneAdapter 設定的 50 ms 假延遲，**不是**真實無人機的延遲。",
               "- 骨架辨識（MediaPipe）本身的耗時要在即時模式量，見 `logs/live_*.csv` 與畫面上的 FPS。"]
    md += ["", "各情境的完整逐幀日誌在 `logs/replay_<情境>.csv`。"]
    os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
    with open(os.path.join(ROOT, "docs", "測試結果.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("已寫入 docs/測試結果.md")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

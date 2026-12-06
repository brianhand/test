"""離線回放：讀 JSONL 情境檔，用模擬時鐘跑完整閉環（MockDroneAdapter）。

情境檔每行一個 JSON：
  {"type":"meta","name":..,"desc":..,"expect":{..}}
  {"type":"pose", PoseEvent 欄位..., "arrive_ms": 可選，模擬延遲到達}
  {"type":"telemetry", Telemetry 欄位...}
  {"type":"operator","at":ms,"cmd":"arm|reset|takeover"}
  {"type":"inject","at":ms,"connected":bool,"drop_acks":bool}
"""
from __future__ import annotations

import json
from typing import Optional

from .adapters import MockDroneAdapter
from .engine import InteractionEngine
from .logger import Logger
from .metrics import summarize
from .schema import PoseEvent, Telemetry

TICK_MS = 10


def load_scenario(path: str) -> tuple[dict, list[dict]]:
    meta, items = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            if d["type"] == "meta":
                meta = d
            else:
                items.append(d)
    return meta, items


def _at(d: dict) -> int:
    if "arrive_ms" in d:
        return d["arrive_ms"]
    if "at" in d:
        return d["at"]
    return d.get("timestamp_ms") or 0


def run_scenario(path: str, cfg: dict, log_path: Optional[str] = None, run_id: str = "R"):
    meta, items = load_scenario(path)
    order = {"telemetry": 0, "inject": 0, "pose": 1, "operator": 2}
    items.sort(key=lambda d: (_at(d), order.get(d["type"], 3)))
    adapter = MockDroneAdapter(cfg["mock"]["ack_latency_ms"], cfg["mock"]["response_display_ms"],
                               auto_telemetry=False)
    logger = Logger(log_path)
    eng = InteractionEngine(cfg, adapter, logger, run_id)
    end = (_at(items[-1]) if items else 0) + meta.get("tail_ms", 200)
    i, t = 0, 0
    while t <= end:
        while i < len(items) and _at(items[i]) <= t:
            d = items[i]
            now = _at(d)
            kind = d["type"]
            if kind == "pose":
                eng.process_event(PoseEvent.from_dict(d), now)
            elif kind == "telemetry":
                adapter.set_telemetry(Telemetry.from_dict(d))
            elif kind == "operator":
                {"arm": eng.operator_arm, "reset": eng.operator_reset,
                 "takeover": eng.operator_takeover}[d["cmd"]](now)
            elif kind == "inject":
                if "connected" in d:
                    adapter.connected = d["connected"]
                if "drop_acks" in d:
                    adapter.drop_acks = d["drop_acks"]
            i += 1
        eng.tick(t)
        t += TICK_MS
    logger.close()
    return meta, summarize(logger.records), logger.records


def check_expectations(meta: dict, s: dict) -> list[str]:
    exp = meta.get("expect", {})
    fails = []
    if "commands" in exp and s["commands"] != exp["commands"]:
        fails.append(f"送出指令應為 {exp['commands']}，實際 {s['commands']}")
    if "final_state" in exp and s["final_state"] != exp["final_state"]:
        fails.append(f"最終狀態應為 {exp['final_state']}，實際 {s['final_state']}")
    for e in exp.get("errors_include", []):
        if e not in s["errors"]:
            fails.append(f"日誌應出現錯誤碼 {e}")
    for a in exp.get("alerts_include", []):
        if a not in s["alerts"]:
            fails.append(f"應通知操作人員 {a}")
    for r in exp.get("reasons_include", []):
        if r not in s["blocked_reasons"]:
            fails.append(f"阻擋原因應包含 {r}")
    for r in exp.get("operator_include", []):
        if not any(r in o for o in s["operator"]):
            fails.append(f"操作紀錄應包含 {r}")
    return fails

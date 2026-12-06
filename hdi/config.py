from __future__ import annotations

import copy
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG = os.path.join(ROOT, "config", "policy.json")


def load_config(path: str | None = None, overrides: list[str] | None = None) -> dict:
    """overrides 形如 ["confidence_min=0.8", "stable_ms=300"]，只能改 thresholds。
    有改門檻時 policy_version 會加上 +override，日誌裡看得出不是原設定。"""
    with open(path or DEFAULT_CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg = copy.deepcopy(cfg)
    if overrides:
        for item in overrides:
            k, v = item.split("=", 1)
            if k not in cfg["thresholds"]:
                raise KeyError(f"沒有這個門檻：{k}（可用：{', '.join(cfg['thresholds'])}）")
            cfg["thresholds"][k] = None if v.lower() == "null" else float(v) if "." in v else int(v)
        cfg["policy_version"] += "+override(" + ",".join(overrides) + ")"
    return cfg

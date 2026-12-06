"""從日誌算出摘要與延遲。只用實際記錄到的數字，沒有資料就回報「無」。"""
from __future__ import annotations

import re
import statistics
from collections import Counter

from .schema import LogRecord


def _stats(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    xs = sorted(xs)
    return {"n": len(xs), "min": round(xs[0], 2), "median": round(statistics.median(xs), 2),
            "max": round(xs[-1], 2)}


def summarize(records: list[LogRecord]) -> dict:
    sent = [r for r in records if r.status == "SENT"]
    acked = [r for r in records if r.status == "ACKED"]
    onset_to_decide, recog_to_decide, decide_to_ack, recog_to_ack = [], [], [], []
    for r in acked:
        if r.action == "REQUEST_SAFE_STOP" or r.recognized_at_ms is None:
            continue
        m = re.search(r"onset_ms=(\d+)", r.reason or "")
        if m:
            onset_to_decide.append(r.decided_at_ms - int(m.group(1)))
        recog_to_decide.append(r.decided_at_ms - r.recognized_at_ms)
        decide_to_ack.append(r.ack_at_ms - r.decided_at_ms)
        recog_to_ack.append(r.ack_at_ms - r.recognized_at_ms)
    proc = [r.proc_ms for r in records if r.proc_ms is not None]
    blocked = Counter()
    for r in records:
        if r.status == "BLOCKED":
            for part in r.reason.replace("BLOCKED:", "").split(","):
                blocked[part] += 1
    return {
        "commands": [r.action for r in sent],
        "send_failed": [(r.action, r.error_code) for r in records if r.status == "SEND_FAILED"],
        "ack_timeouts": [r.action for r in records if r.status == "ACK_TIMEOUT"],
        "alerts": [r.error_code for r in records if r.status == "ALERT"],
        "errors": sorted({r.error_code for r in records if r.error_code}),
        "operator": [r.reason for r in records if r.status == "OPERATOR"],
        "final_state": records[-1].state if records else None,
        "blocked_reasons": dict(blocked),
        "events": sum(1 for r in records if r.status in ("OBSERVED", "BLOCKED", "TRIGGERED")),
        "latency_ms": {
            "手勢開始→決策（含穩定等待）": _stats(onset_to_decide),
            "觸發幀→決策（處理時間）": _stats(recog_to_decide),
            "決策→回執（mock 模擬延遲）": _stats(decide_to_ack),
            "觸發幀→回執": _stats(recog_to_ack),
        },
        "proc_ms_per_event": _stats(proc),
    }

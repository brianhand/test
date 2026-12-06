"""連續穩定／去抖／冷卻。

規則：
- 同一手勢、信心 >= confidence_min、幀與幀間隔 <= max_gap_ms，連續維持 stable_ms 才觸發一次。
- stop 只需 stop_stable_ms，且不受冷卻限制（stop 優先）。
- 觸發後「鎖住」：同一次持續舉手只算一次，要先放下（換成別的手勢）才能再觸發。
- 冷卻：觸發後 cooldown_ms 內不觸發其他互動手勢。
- 任何不合格的幀（低信心、unknown、被安全閘門擋下）都會讓計時歸零。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

INTERACTIVE = ("raise_left", "raise_right", "stop")


@dataclass
class StableResult:
    trigger: Optional[str]          # 這一幀觸發的手勢，沒有就是 None
    candidate: Optional[str]        # 正在累積的手勢
    progress: float                 # 0–1，給畫面畫進度條
    onset_ms: Optional[int]         # 這次手勢開始的時間（算端到端延遲用）
    reason: str                     # 沒觸發的原因


class GestureStabilizer:
    def __init__(self, confidence_min=0.9, stable_ms=500, stop_stable_ms=200,
                 cooldown_ms=1000, max_gap_ms=150):
        self.confidence_min = confidence_min
        self.stable_ms = stable_ms
        self.stop_stable_ms = stop_stable_ms
        self.cooldown_ms = cooldown_ms
        self.max_gap_ms = max_gap_ms
        self.reset_all()

    @classmethod
    def from_config(cls, cfg: dict) -> "GestureStabilizer":
        t = cfg["thresholds"]
        return cls(t["confidence_min"], t["stable_ms"], t["stop_stable_ms"],
                   t["cooldown_ms"], t["max_gap_ms"])

    def reset_all(self):
        self.candidate: Optional[str] = None
        self.start_ms: Optional[int] = None
        self.last_ms: Optional[int] = None
        self.latched: Optional[str] = None
        self.last_trigger_ms: Optional[int] = None

    def _clear_candidate(self):
        self.candidate, self.start_ms = None, None

    def block(self, ts: Optional[int], reason: str) -> StableResult:
        """安全閘門擋下的幀：計時歸零，但不解除鎖定（避免人一被擋就重複觸發）。"""
        self._clear_candidate()
        if ts is not None:
            self.last_ms = ts
        return StableResult(None, None, 0.0, None, reason)

    def update(self, gesture: str, confidence: float, ts: int) -> StableResult:
        gap_ok = self.last_ms is None or (ts - self.last_ms) <= self.max_gap_ms
        self.last_ms = ts

        if gesture != self.latched:
            self.latched = None  # 手勢換了（含放下），解除鎖定

        if gesture not in INTERACTIVE:
            self._clear_candidate()
            return StableResult(None, None, 0.0, None,
                                "UNKNOWN_GESTURE" if gesture == "unknown" else "NEUTRAL")
        if confidence < self.confidence_min:
            self._clear_candidate()
            return StableResult(None, None, 0.0, None, "LOW_CONFIDENCE")

        if gesture != self.candidate or not gap_ok:
            self.candidate, self.start_ms = gesture, ts

        need = self.stop_stable_ms if gesture == "stop" else self.stable_ms
        held = ts - self.start_ms
        progress = min(1.0, held / need) if need > 0 else 1.0
        if held < need:
            return StableResult(None, gesture, progress, self.start_ms, "STABILIZING")
        if self.latched == gesture:
            return StableResult(None, gesture, 1.0, self.start_ms, "ALREADY_TRIGGERED")
        if (gesture != "stop" and self.last_trigger_ms is not None
                and ts - self.last_trigger_ms < self.cooldown_ms):
            return StableResult(None, gesture, 1.0, self.start_ms, "COOLDOWN")

        self.latched, self.last_trigger_ms = gesture, ts
        return StableResult(gesture, gesture, 1.0, self.start_ms, "STABLE_TRIGGER")

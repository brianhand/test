"""資料結構（依提案規格的建議 schema）。欄位缺漏一律保留為 None，不補預設值。"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional

GESTURES = ("neutral", "raise_left", "raise_right", "stop", "unknown")
STATES = ("DISARMED", "READY", "RESPONDING", "SAFE_STOP", "MANUAL")
ACTIONS = ("NONE", "RESPONSE_A", "RESPONSE_B", "REQUEST_SAFE_STOP")
ADAPTERS = ("mock", "hardware")


@dataclass
class PoseEvent:
    event_id: str
    timestamp_ms: Optional[int]
    person_count: Optional[int]
    gesture: Optional[str]
    confidence: Optional[float]
    keypoints_ref: Optional[str] = None

    def missing_fields(self) -> list[str]:
        return [k for k in ("timestamp_ms", "person_count", "gesture", "confidence")
                if getattr(self, k) is None]

    @staticmethod
    def from_dict(d: dict) -> "PoseEvent":
        g = d.get("gesture")
        if g is not None and g not in GESTURES:
            g = "unknown"
        return PoseEvent(
            event_id=str(d.get("event_id", "")),
            timestamp_ms=d.get("timestamp_ms"),
            person_count=d.get("person_count"),
            gesture=g,
            confidence=d.get("confidence"),
            keypoints_ref=d.get("keypoints_ref"),
        )


@dataclass
class Decision:
    event_id: str
    state: str
    action: str
    reason: str
    policy_version: str


@dataclass
class Telemetry:
    timestamp_ms: Optional[int]
    connected: Optional[bool]
    battery_pct: Optional[float]
    safety_zone_ok: Optional[bool]
    operator_enable: Optional[bool]
    emergency_stop: Optional[bool]

    @staticmethod
    def from_dict(d: dict) -> "Telemetry":
        return Telemetry(
            timestamp_ms=d.get("timestamp_ms"),
            connected=d.get("connected"),
            battery_pct=d.get("battery_pct"),
            safety_zone_ok=d.get("safety_zone_ok"),
            operator_enable=d.get("operator_enable"),
            emergency_stop=d.get("emergency_stop"),
        )


@dataclass
class Command:
    command_id: str
    event_id: str
    action: str
    policy_version: str
    issued_at_ms: int


@dataclass
class LogRecord:
    run_id: str
    event_id: str
    recognized_at_ms: Optional[int]
    decided_at_ms: Optional[int]
    ack_at_ms: Optional[int]
    adapter: str
    status: str
    error_code: Optional[str]
    # 以下為追溯用擴充欄位
    state: str = ""
    action: str = "NONE"
    gesture: Optional[str] = None
    confidence: Optional[float] = None
    person_count: Optional[int] = None
    reason: str = ""
    policy_version: str = ""
    command_id: Optional[str] = None
    proc_ms: Optional[float] = None

    def as_row(self) -> dict:
        return asdict(self)


LOG_COLUMNS = list(LogRecord.__dataclass_fields__.keys())

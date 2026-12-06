"""SafetyGate：在狀態機之前擋下所有不安全或資料不完整的情況。

結果分三類：
- hard ：硬性故障，正在互動時要進 SAFE_STOP（失聯、遙測過期、安全區異常、低電量）
- soft ：這一幀不准觸發互動，但不是故障（多人、資料過期、缺欄位）
- missing：缺漏的欄位清單；缺漏一律不准觸發，不預設為安全
另外兩個旗標：estop（急停）與 manual（操作人員未啟用／接管）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .schema import PoseEvent, Telemetry


@dataclass
class GateResult:
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    estop: bool = False
    manual: bool = False

    @property
    def allow_interaction(self) -> bool:
        return not (self.hard or self.soft or self.missing or self.estop or self.manual)

    def reasons(self) -> list[str]:
        r = list(self.hard) + list(self.soft) + [f"MISSING:{m}" for m in self.missing]
        if self.estop:
            r.insert(0, "EMERGENCY_STOP")
        if self.manual:
            r.insert(0, "OPERATOR_DISABLED")
        return r


class SafetyGate:
    def __init__(self, thresholds: dict):
        self.t = thresholds

    def check_telemetry(self, tel: Optional[Telemetry], now_ms: int) -> GateResult:
        g = GateResult()
        if tel is None:
            g.missing.append("telemetry")
            return g
        for name in ("timestamp_ms", "connected", "battery_pct", "safety_zone_ok",
                     "operator_enable", "emergency_stop"):
            if getattr(tel, name) is None:
                g.missing.append(f"telemetry.{name}")
        if tel.emergency_stop is True:
            g.estop = True
        if tel.operator_enable is False:
            g.manual = True
        if tel.timestamp_ms is not None and now_ms - tel.timestamp_ms > self.t["telemetry_max_age_ms"]:
            g.hard.append("TELEMETRY_STALE")
        if tel.connected is False:
            g.hard.append("LINK_LOST")
        if tel.safety_zone_ok is False:
            g.hard.append("SAFETY_ZONE_VIOLATION")
        bmin = self.t.get("battery_min_pct")
        if tel.battery_pct is not None and bmin is not None and tel.battery_pct < bmin:
            g.hard.append("LOW_BATTERY")
        return g

    def check(self, ev: PoseEvent, tel: Optional[Telemetry], now_ms: int) -> GateResult:
        g = self.check_telemetry(tel, now_ms)
        g.missing.extend(f"event.{m}" for m in ev.missing_fields())
        if ev.timestamp_ms is not None and now_ms - ev.timestamp_ms > self.t["event_max_age_ms"]:
            g.soft.append("STALE_EVENT")
        if ev.person_count is not None and ev.person_count != 1:
            g.soft.append(f"PERSON_COUNT_{ev.person_count}")
        return g

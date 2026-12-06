"""StateMachine：確定性有限狀態機。相同輸入一定得到相同輸出，不含任何隨機或 LLM。

TRANSITIONS 是唯一的轉移定義，docs/狀態圖.md 由它自動產生，避免圖和程式不一致。
"""
from __future__ import annotations

from typing import Optional

# (起點, 事件, 條件, 終點, 送出的動作)
TRANSITIONS = [
    ("DISARMED", "operator_arm", "遙測完整新鮮、未急停、操作人員啟用、鏡頭有畫面", "READY", "NONE"),
    ("READY", "stable raise_left", "通過安全閘門、不在冷卻", "RESPONDING", "RESPONSE_A"),
    ("READY", "stable raise_right", "通過安全閘門、不在冷卻", "RESPONDING", "RESPONSE_B"),
    ("RESPONDING", "ack", "收到 adapter 回執", "READY", "NONE"),
    ("READY", "stable stop", "stop 優先，不受冷卻限制", "SAFE_STOP", "REQUEST_SAFE_STOP"),
    ("RESPONDING", "stable stop", "stop 優先", "SAFE_STOP", "REQUEST_SAFE_STOP"),
    ("READY", "fault", "失聯／遙測過期／鏡頭中斷／看不到人或多人超時／安全區／低電量", "SAFE_STOP", "REQUEST_SAFE_STOP"),
    ("RESPONDING", "fault", "同上，或回執逾時（不重送原指令）", "SAFE_STOP", "REQUEST_SAFE_STOP"),
    ("READY", "emergency_stop", "急停（鎖定，不會自動恢復）", "SAFE_STOP", "REQUEST_SAFE_STOP"),
    ("RESPONDING", "emergency_stop", "急停（鎖定，不會自動恢復）", "SAFE_STOP", "REQUEST_SAFE_STOP"),
    ("DISARMED", "emergency_stop", "急停（鎖定）", "SAFE_STOP", "NONE"),
    ("DISARMED", "operator_takeover", "操作人員接管或停用", "MANUAL", "NONE"),
    ("READY", "operator_takeover", "操作人員接管或停用", "MANUAL", "NONE"),
    ("RESPONDING", "operator_takeover", "操作人員接管或停用", "MANUAL", "NONE"),
    ("SAFE_STOP", "operator_takeover", "操作人員接管或停用", "MANUAL", "NONE"),
    ("SAFE_STOP", "operator_reset", "急停已解除、操作人員啟用（人工重新啟用）", "DISARMED", "NONE"),
    ("MANUAL", "operator_reset", "急停已解除、操作人員啟用（人工重新啟用）", "DISARMED", "NONE"),
]

ACTIVE = ("READY", "RESPONDING")


class StateMachine:
    def __init__(self, gesture_map: dict):
        self.gesture_map = gesture_map
        self.state = "DISARMED"
        self.estop_latched = False

    def _go(self, new_state: str, action: str, reason: str):
        self.state = new_state
        return action, reason

    # ---- 操作人員 ----
    def operator_arm(self, ok: bool, why_not: str = "") -> tuple[str, str]:
        if self.state != "DISARMED":
            return "NONE", f"ARM_IGNORED_IN_{self.state}"
        if not ok:
            return "NONE", f"ARM_REFUSED:{why_not}"
        return self._go("READY", "NONE", "OPERATOR_ARM")

    def operator_reset(self, estop_active: bool, operator_enable: Optional[bool]) -> tuple[str, str]:
        if self.state not in ("SAFE_STOP", "MANUAL"):
            return "NONE", f"RESET_IGNORED_IN_{self.state}"
        if estop_active:
            return "NONE", "RESET_REFUSED:EMERGENCY_STOP_STILL_ACTIVE"
        if operator_enable is not True:
            return "NONE", "RESET_REFUSED:OPERATOR_NOT_ENABLED"
        self.estop_latched = False
        return self._go("DISARMED", "NONE", "OPERATOR_RESET")

    def operator_takeover(self, reason: str = "OPERATOR_TAKEOVER") -> tuple[str, str]:
        if self.state == "MANUAL":
            return "NONE", reason
        return self._go("MANUAL", "NONE", reason)

    # ---- 安全 ----
    def emergency_stop(self) -> tuple[str, str]:
        self.estop_latched = True
        if self.state in ACTIVE:
            return self._go("SAFE_STOP", "REQUEST_SAFE_STOP", "EMERGENCY_STOP")
        if self.state == "DISARMED":
            return self._go("SAFE_STOP", "NONE", "EMERGENCY_STOP_WHILE_DISARMED")
        return "NONE", "EMERGENCY_STOP"

    def fault(self, reason: str) -> tuple[str, str]:
        if self.state in ACTIVE:
            return self._go("SAFE_STOP", "REQUEST_SAFE_STOP", reason)
        return "NONE", reason

    # ---- 互動 ----
    def stable_gesture(self, gesture: str) -> tuple[str, str]:
        if gesture == "stop":
            if self.state in ACTIVE:
                return self._go("SAFE_STOP", "REQUEST_SAFE_STOP", "STOP_GESTURE")
            return "NONE", f"STOP_GESTURE_IN_{self.state}"
        action = self.gesture_map.get(gesture)
        if action is None:
            return "NONE", f"NOT_MAPPED:{gesture}"
        if self.state == "READY":
            return self._go("RESPONDING", action, f"STABLE_{gesture}")
        return "NONE", f"IGNORED_IN_{self.state}:{gesture}"

    def ack(self, action: str) -> tuple[str, str]:
        if self.state == "RESPONDING" and action != "REQUEST_SAFE_STOP":
            return self._go("READY", "NONE", f"ACK_{action}")
        return "NONE", f"ACK_{action}"

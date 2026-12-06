"""DroneAdapter：狀態機和無人機之間唯一的出口。

- 只接受白名單動作（RESPONSE_A / RESPONSE_B / REQUEST_SAFE_STOP），其他一律拒絕。
- 不接受任何文字或自由格式指令，也不會把文字轉成 SDK 命令。
- MockDroneAdapter：只改畫面符號、模擬回執與遙測，可注入失聯／不回執。
- HardwareDroneAdapter：在企業提供機型、SDK 文件、核准的失效策略與白名單之前，一律拒絕啟用。
  這裡刻意不寫任何 SDK 呼叫，避免杜撰 API。
"""
from __future__ import annotations

from typing import Optional

from .schema import Command, Telemetry

WHITELIST = ("RESPONSE_A", "RESPONSE_B", "REQUEST_SAFE_STOP")


class AdapterError(Exception):
    pass


class DroneAdapter:
    name = "base"

    def send(self, cmd: Command) -> tuple[bool, Optional[str]]:
        if cmd.action not in WHITELIST:
            return False, "ACTION_NOT_WHITELISTED"
        return self._send(cmd)

    def _send(self, cmd: Command) -> tuple[bool, Optional[str]]:
        raise NotImplementedError

    def poll_acks(self, now_ms: int) -> list[tuple[str, int]]:
        raise NotImplementedError

    def get_telemetry(self, now_ms: int) -> Optional[Telemetry]:
        raise NotImplementedError


class MockDroneAdapter(DroneAdapter):
    """模擬用。所有遙測數值都是假的，畫面上必須標示 MOCK。"""
    name = "mock"

    def __init__(self, ack_latency_ms: int = 50, response_display_ms: int = 900,
                 auto_telemetry: bool = True):
        self.ack_latency_ms = ack_latency_ms
        self.response_display_ms = response_display_ms
        self.auto_telemetry = auto_telemetry
        # 可注入的模擬狀態
        self.connected = True
        self.drop_acks = False
        self.battery_pct: Optional[float] = 80.0
        self.safety_zone_ok: Optional[bool] = True
        self.operator_enable: Optional[bool] = True
        self.emergency_stop: Optional[bool] = False
        self._telemetry: Optional[Telemetry] = None  # 回放時由情境檔直接指定
        self._pending: list[tuple[str, int]] = []
        self.sent: list[Command] = []
        # 給畫面用
        self.symbol: Optional[str] = None
        self.symbol_until_ms = 0

    def _send(self, cmd: Command) -> tuple[bool, Optional[str]]:
        if not self.connected:
            return False, "NOT_CONNECTED"
        self.sent.append(cmd)
        self.symbol = cmd.action
        self.symbol_until_ms = cmd.issued_at_ms + self.response_display_ms
        if not self.drop_acks:
            self._pending.append((cmd.command_id, cmd.issued_at_ms + self.ack_latency_ms))
        return True, None

    def poll_acks(self, now_ms: int) -> list[tuple[str, int]]:
        if not self.connected:
            return []
        ready = [p for p in self._pending if p[1] <= now_ms]
        self._pending = [p for p in self._pending if p[1] > now_ms]
        return ready

    def set_telemetry(self, tel: Telemetry):
        self.auto_telemetry = False
        self._telemetry = tel

    def get_telemetry(self, now_ms: int) -> Optional[Telemetry]:
        if not self.auto_telemetry:
            return self._telemetry
        if not self.connected:
            # 失聯時不會有新的遙測：沿用最後一筆，讓「過期」檢查自然觸發
            return self._telemetry
        self._telemetry = Telemetry(now_ms, True, self.battery_pct, self.safety_zone_ok,
                                    self.operator_enable, self.emergency_stop)
        return self._telemetry


class HardwareNotConfigured(AdapterError):
    pass


class HardwareDroneAdapter(DroneAdapter):
    """實機 adapter 的佔位。條件不齊就拒絕啟用；條件齊了也還沒有實作（SDK 未確認）。"""
    name = "hardware"
    REQUIRED = ("platform_model", "sdk_name_and_version", "approved_failsafe_policy",
                "safety_officer", "approved_venue", "rate_and_range_limits")

    def __init__(self, hw_cfg: dict, operator_confirmed: bool):
        missing = [k for k in self.REQUIRED if not hw_cfg.get(k)]
        if not hw_cfg.get("enabled"):
            missing.insert(0, "enabled=true")
        wl = hw_cfg.get("action_whitelist") or {}
        if not all(a in wl and wl[a] for a in WHITELIST):
            missing.append("action_whitelist（三個動作都要由工程人員填入受限的實機行為）")
        if not operator_confirmed:
            missing.append("操作人員以 --operator-confirm 明確啟用")
        if missing:
            raise HardwareNotConfigured("hardware adapter 不可啟用，缺：" + "、".join(missing))
        raise HardwareNotConfigured(
            "設定已填，但尚未取得企業 SDK 文件與實機，HardwareDroneAdapter 尚未實作。"
            "請由工程人員依核准文件實作 _send / poll_acks / get_telemetry。")

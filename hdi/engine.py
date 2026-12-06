"""InteractionEngine：感知 → 理解 → 自主回應 → 持續互動 的閉環。

PoseEvent → SafetyGate → GestureStabilizer → StateMachine → DroneAdapter（白名單）
          ↑                                                    ↓
          └──── tick()：回執、回執逾時、遙測、鏡頭中斷、看不到人 ←──┘

即時模式和離線回放共用這一份邏輯，所以回放測過的行為就是即時模式的行為。
"""
from __future__ import annotations

import time
from typing import Optional

from .adapters import DroneAdapter
from .logger import Logger
from .safety_gate import GateResult, SafetyGate
from .schema import Command, Decision, LogRecord, PoseEvent
from .stabilizer import GestureStabilizer, StableResult
from .state_machine import ACTIVE, StateMachine


class InteractionEngine:
    def __init__(self, cfg: dict, adapter: DroneAdapter, logger: Logger, run_id: str):
        self.cfg = cfg
        self.t = cfg["thresholds"]
        self.policy_version = cfg["policy_version"]
        self.adapter = adapter
        self.logger = logger
        self.run_id = run_id
        self.sm = StateMachine(cfg["gesture_map"])
        self.gate = SafetyGate(self.t)
        self.stab = GestureStabilizer.from_config(cfg)
        self.pending: Optional[dict] = None
        self.last_event_ms: Optional[int] = None
        self.last_valid_person_ms: Optional[int] = None
        self.alerts: list[dict] = []
        self._cmd_n = 0
        # 給畫面顯示
        self.last_gate: Optional[GateResult] = None
        self.last_stable: Optional[StableResult] = None
        self.last_decision: Optional[Decision] = None

    # ------------------------------------------------------------ 共用
    def _log(self, status: str, event_id: str = "", error: Optional[str] = None, **kw):
        self.logger.write(LogRecord(
            run_id=self.run_id, event_id=event_id,
            recognized_at_ms=kw.pop("recognized_at_ms", None),
            decided_at_ms=kw.pop("decided_at_ms", None),
            ack_at_ms=kw.pop("ack_at_ms", None),
            adapter=self.adapter.name, status=status, error_code=error,
            state=self.sm.state, policy_version=self.policy_version, **kw))

    def _alert(self, now: int, code: str, msg: str, event_id: str = ""):
        self.alerts.append({"t": now, "code": code, "msg": msg})
        self._log("ALERT", event_id, error=code, reason=msg)

    def _send(self, action: str, event_id: str, now: int, recognized_at=None,
              decided_at=None, onset=None, depth: int = 0):
        self._cmd_n += 1
        cmd = Command(f"{self.run_id}-C{self._cmd_n:04d}", event_id, action,
                      self.policy_version, now)
        ok, err = self.adapter.send(cmd)
        decided_at = now if decided_at is None else decided_at
        if ok:
            self.pending = {"cmd": cmd, "sent_at": now, "recognized_at": recognized_at,
                            "decided_at": decided_at, "onset": onset}
            self._log("SENT", event_id, action=action, command_id=cmd.command_id,
                      recognized_at_ms=recognized_at, decided_at_ms=decided_at,
                      reason=f"onset_ms={onset}" if onset is not None else "")
            return
        self._log("SEND_FAILED", event_id, error=err, action=action, command_id=cmd.command_id,
                  recognized_at_ms=recognized_at, decided_at_ms=decided_at)
        if action == "REQUEST_SAFE_STOP":
            self._alert(now, "SAFE_STOP_NOT_DELIVERED",
                        f"安全停止請求送不出去（{err}），需人工接管，系統不自動重送", event_id)
        else:
            self._alert(now, "SEND_FAILED", f"{action} 送出失敗（{err}），停用互動，不重送", event_id)
            self._enter_safe("SEND_FAILED", now, event_id, depth + 1)

    def _enter_safe(self, reason: str, now: int, event_id: str = "", depth: int = 0):
        action, r = self.sm.fault(reason)
        if action == "REQUEST_SAFE_STOP":
            extra = "（前一個指令結果未知，不重送）" if reason == "ACK_TIMEOUT" else ""
            self._alert(now, reason, f"進入 SAFE_STOP：{reason}{extra}，已通知操作人員", event_id)
            if depth < 2:
                self._send(action, event_id, now, depth=depth)

    def _apply_safety(self, g: GateResult, now: int, event_id: str = ""):
        if g.estop and not self.sm.estop_latched:
            action, _ = self.sm.emergency_stop()
            self._alert(now, "EMERGENCY_STOP", "急停觸發：鎖定，必須人工解除並重新啟用", event_id)
            if action == "REQUEST_SAFE_STOP":
                self._send(action, event_id, now)
        if g.manual and self.sm.state != "MANUAL":
            self.sm.operator_takeover("OPERATOR_DISABLED")
            self._alert(now, "MANUAL", "操作人員停用／接管：系統不再送出任何互動指令", event_id)
        if g.hard and self.sm.state in ACTIVE:
            self._enter_safe("+".join(g.hard), now, event_id)

    # ------------------------------------------------------------ 主流程
    def process_event(self, ev: PoseEvent, now: int) -> Decision:
        t0 = time.perf_counter()
        tel = self.adapter.get_telemetry(now)
        g = self.gate.check(ev, tel, now)
        self.last_gate = g
        stale = "STALE_EVENT" in g.soft
        if ev.timestamp_ms is not None and not stale:
            self.last_event_ms = now
            if ev.person_count == 1:
                self.last_valid_person_ms = now

        self._apply_safety(g, now, ev.event_id)

        action, reason = "NONE", ""
        if not g.allow_interaction:
            st = self.stab.block(ev.timestamp_ms, "BLOCKED")
            reason = "BLOCKED:" + ",".join(g.reasons())
            status = "BLOCKED"
        else:
            st = self.stab.update(ev.gesture, ev.confidence, ev.timestamp_ms)
            reason, status = st.reason, "OBSERVED"
            if st.trigger:
                action, reason = self.sm.stable_gesture(st.trigger)
                if action != "NONE":
                    status = "TRIGGERED"
                    decided = now + int(round((time.perf_counter() - t0) * 1000))
                    if action == "REQUEST_SAFE_STOP":
                        self._alert(now, "STOP_GESTURE", "偵測到 STOP 手勢：進入 SAFE_STOP", ev.event_id)
                    self._send(action, ev.event_id, now, recognized_at=ev.timestamp_ms,
                               decided_at=decided, onset=st.onset_ms)
        self.last_stable = st
        proc = (time.perf_counter() - t0) * 1000
        d = Decision(ev.event_id, self.sm.state, action, reason, self.policy_version)
        self.last_decision = d
        self._log(status, ev.event_id, recognized_at_ms=ev.timestamp_ms,
                  decided_at_ms=now + int(round(proc)), action=action, gesture=ev.gesture,
                  confidence=ev.confidence, person_count=ev.person_count, reason=reason,
                  proc_ms=round(proc, 3))
        return d

    def tick(self, now: int):
        for cid, ack_at in self.adapter.poll_acks(now):
            if self.pending and self.pending["cmd"].command_id == cid:
                p = self.pending
                self.pending = None
                act = p["cmd"].action
                self.sm.ack(act)
                self._log("ACKED", p["cmd"].event_id, action=act, command_id=cid,
                          recognized_at_ms=p["recognized_at"], decided_at_ms=p["decided_at"],
                          ack_at_ms=ack_at, reason=f"onset_ms={p['onset']}")
            else:
                self._log("LATE_OR_UNKNOWN_ACK", "", error="UNEXPECTED_ACK", command_id=cid,
                          ack_at_ms=ack_at, reason="忽略：不是目前等待的指令")

        if self.pending and now - self.pending["sent_at"] > self.t["ack_timeout_ms"]:
            p = self.pending
            self.pending = None
            act = p["cmd"].action
            self._log("ACK_TIMEOUT", p["cmd"].event_id, error="ACK_TIMEOUT", action=act,
                      command_id=p["cmd"].command_id, recognized_at_ms=p["recognized_at"],
                      decided_at_ms=p["decided_at"])
            if act == "REQUEST_SAFE_STOP":
                self._alert(now, "SAFE_STOP_UNACKED",
                            "安全停止請求沒有回執：結果未知，不重送，需人工接管", p["cmd"].event_id)
            elif self.sm.state in ACTIVE:
                # _enter_safe 會發出 ACK_TIMEOUT 通知；結果未知，不重送原指令
                self._enter_safe("ACK_TIMEOUT", now, p["cmd"].event_id)
            else:
                self._alert(now, "ACK_TIMEOUT",
                            f"{act} 沒有回執：結果未知，不重送", p["cmd"].event_id)

        g = self.gate.check_telemetry(self.adapter.get_telemetry(now), now)
        self._apply_safety(g, now)

        if self.sm.state in ACTIVE:
            if self.last_event_ms is None or now - self.last_event_ms > self.t["camera_timeout_ms"]:
                self._enter_safe("CAMERA_TIMEOUT", now)
            elif (self.last_valid_person_ms is None
                  or now - self.last_valid_person_ms > self.t["person_absent_timeout_ms"]):
                self._enter_safe("PERSON_LOST_OR_NOT_SINGLE", now)

    # ------------------------------------------------------------ 操作人員
    def operator_arm(self, now: int) -> str:
        g = self.gate.check_telemetry(self.adapter.get_telemetry(now), now)
        why = g.reasons()
        if self.last_event_ms is None or now - self.last_event_ms > self.t["camera_timeout_ms"]:
            why.append("NO_CAMERA_FRAMES")
        if self.sm.estop_latched:
            why.append("ESTOP_LATCHED")
        _, reason = self.sm.operator_arm(not why, ",".join(why))
        if reason == "OPERATOR_ARM":
            self.stab.reset_all()
            self.last_valid_person_ms = now  # 給受測者 person_absent_timeout_ms 的寬限
        self._log("OPERATOR", reason=reason)
        return reason

    def operator_reset(self, now: int) -> str:
        tel = self.adapter.get_telemetry(now)
        estop_active = tel is None or tel.emergency_stop is not False  # 不知道 = 視為仍在急停
        _, reason = self.sm.operator_reset(estop_active, tel.operator_enable if tel else None)
        if reason == "OPERATOR_RESET":
            self.pending = None
            self.stab.reset_all()
        self._log("OPERATOR", reason=reason)
        return reason

    def operator_takeover(self, now: int) -> str:
        _, reason = self.sm.operator_takeover("OPERATOR_TAKEOVER")
        self._log("OPERATOR", reason=reason)
        return reason

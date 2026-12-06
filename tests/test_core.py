"""單元與驗收測試：python -m unittest -v（在 hdi_demo 資料夾執行）。"""
import glob
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from hdi.adapters import HardwareDroneAdapter, HardwareNotConfigured, MockDroneAdapter
from hdi.config import ROOT, load_config
from hdi.gesture_classifier import GestureClassifier, Landmark
from hdi.replay import check_expectations, run_scenario
from hdi.schema import Command
from hdi.stabilizer import GestureStabilizer
from hdi.state_machine import StateMachine


def body(left_up=False, right_up=False, vis=0.99, half=False):
    """合成一組 33 點骨架。y 向下；肩膀 y=0.4，手放下 y=0.6，舉起 y=0.1。"""
    lm = [Landmark(0.5, 0.5, vis) for _ in range(33)]
    lm[0] = Landmark(0.5, 0.25, vis)
    lm[11], lm[12] = Landmark(0.6, 0.4, vis), Landmark(0.4, 0.4, vis)  # 受測者左肩在畫面右側
    lm[15] = Landmark(0.65, 0.1 if left_up else (0.39 if half else 0.6), vis)
    lm[16] = Landmark(0.35, 0.1 if right_up else 0.6, vis)
    return lm


class TestClassifier(unittest.TestCase):
    def setUp(self):
        self.c = GestureClassifier()

    def test_basic(self):
        self.assertEqual(self.c.classify(body()).gesture, "neutral")
        self.assertEqual(self.c.classify(body(left_up=True)).gesture, "raise_left")
        self.assertEqual(self.c.classify(body(right_up=True)).gesture, "raise_right")

    def test_both_hands_is_stop(self):
        r = self.c.classify(body(True, True))
        self.assertEqual(r.gesture, "stop")
        self.assertGreaterEqual(r.confidence, 0.9)

    def test_occluded_is_unknown(self):
        r = self.c.classify(body(left_up=True, vis=0.3))
        self.assertEqual((r.gesture, r.quality), ("unknown", ["OCCLUDED"]))

    def test_half_raise_is_unknown(self):
        self.assertEqual(self.c.classify(body(half=True)).gesture, "unknown")


class TestStabilizer(unittest.TestCase):
    def test_needs_500ms(self):
        s = GestureStabilizer()
        trig = [s.update("raise_left", 0.95, t).trigger for t in range(1000, 1500, 33)]
        self.assertEqual([x for x in trig if x], [])
        self.assertEqual(s.update("raise_left", 0.95, 1518).trigger, "raise_left")

    def test_gap_resets(self):
        s = GestureStabilizer()
        s.update("raise_left", 0.95, 1000)
        self.assertIsNone(s.update("raise_left", 0.95, 1600).trigger)  # 間隔 600 ms，重新計時

    def test_stop_ignores_cooldown(self):
        s = GestureStabilizer()
        for t in range(0, 600, 33):
            s.update("raise_left", 0.95, t)
        got = [s.update("stop", 0.95, t).trigger for t in range(600, 900, 33)]
        self.assertIn("stop", got)


class TestStateMachine(unittest.TestCase):
    def test_stop_during_responding(self):
        sm = StateMachine({"raise_left": "RESPONSE_A"})
        sm.operator_arm(True)
        self.assertEqual(sm.stable_gesture("raise_left")[0], "RESPONSE_A")
        self.assertEqual(sm.state, "RESPONDING")
        self.assertEqual(sm.stable_gesture("stop")[0], "REQUEST_SAFE_STOP")
        self.assertEqual(sm.state, "SAFE_STOP")

    def test_no_auto_recover(self):
        sm = StateMachine({})
        sm.operator_arm(True)
        sm.emergency_stop()
        self.assertEqual(sm.operator_arm(True)[1], "ARM_IGNORED_IN_SAFE_STOP")
        self.assertIn("RESET_REFUSED", sm.operator_reset(True, True)[1])
        self.assertEqual(sm.operator_reset(False, True)[1], "OPERATOR_RESET")
        self.assertEqual(sm.state, "DISARMED")


class TestAdapters(unittest.TestCase):
    def test_whitelist(self):
        m = MockDroneAdapter()
        ok, err = m.send(Command("c1", "e1", "TAKEOFF", "v", 0))
        self.assertFalse(ok)
        self.assertEqual(err, "ACTION_NOT_WHITELISTED")

    def test_hardware_locked(self):
        cfg = load_config()
        with self.assertRaises(HardwareNotConfigured):
            HardwareDroneAdapter(cfg["hardware"], operator_confirmed=True)


class TestAcceptanceScenarios(unittest.TestCase):
    def test_all(self):
        paths = sorted(glob.glob(os.path.join(ROOT, "scenarios", "*.jsonl")))
        self.assertGreater(len(paths), 10, "先執行 python make_scenarios.py")
        for p in paths:
            with self.subTest(os.path.basename(p)):
                meta, s, _ = run_scenario(p, load_config())
                self.assertEqual(check_expectations(meta, s), [])
                # 共通規則：RESPONSE 指令絕不重送（同一事件不會出現兩次）
                self.assertLessEqual(s["commands"].count("RESPONSE_A"), 2)


if __name__ == "__main__":
    unittest.main()

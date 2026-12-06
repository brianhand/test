"""視覺自主人機互動 Demo（空中闖關關主）核心套件。

模組分工：
- schema.py           資料結構 PoseEvent / Decision / Telemetry / Log
- pose_detector.py    PoseDetector：MediaPipe 骨架關鍵點（只有即時模式需要）
- gesture_classifier.py GestureClassifier：關鍵點 -> 手勢 + 信心 + 品質
- stabilizer.py       連續穩定／去抖／冷卻
- safety_gate.py      SafetyGate：資料完整、新鮮、單人、遙測、急停
- state_machine.py    StateMachine：確定性有限狀態機
- adapters.py         DroneAdapter：白名單；MockDroneAdapter；HardwareDroneAdapter（鎖住）
- logger.py           Logger：CSV 連續互動記錄
- engine.py           InteractionEngine：把上面串成閉環
"""

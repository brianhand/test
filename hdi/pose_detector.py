"""PoseDetector：MediaPipe Pose Landmarker（Tasks API）。只有即時模式用到。

- 完全在本機執行，不連網、不上雲端。
- 模型檔需事先放在 models/（見 README），程式不會自動下載。
- num_poses=2：為了偵測「畫面裡不只一個人」，不是為了同時跟兩個人互動。
"""
from __future__ import annotations

import os

from .gesture_classifier import Landmark


class PoseDetector:
    def __init__(self, model_path: str, num_poses: int = 2):
        if not os.path.exists(model_path):
            raise FileNotFoundError(
                f"找不到骨架模型：{model_path}\n請依 README『安裝』一節下載 pose_landmarker_lite.task 放到 models/。")
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision
        self._mp = mp
        opts = vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=model_path),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=num_poses,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self._lm = vision.PoseLandmarker.create_from_options(opts)
        self._last_ts = -1

    def detect(self, frame_bgr, ts_ms: int) -> list[list[Landmark]]:
        import cv2
        ts_ms = max(ts_ms, self._last_ts + 1)  # VIDEO 模式要求時間戳嚴格遞增
        self._last_ts = ts_ms
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        res = self._lm.detect_for_video(img, ts_ms)
        people = []
        for pose in res.pose_landmarks or []:
            people.append([Landmark(p.x, p.y, p.visibility if p.visibility is not None else 0.0)
                           for p in pose])
        return people

    def close(self):
        self._lm.close()

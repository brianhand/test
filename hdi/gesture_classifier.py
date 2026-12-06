"""GestureClassifier：用規則把一個人的骨架關鍵點分成手勢。

輸入是 MediaPipe Pose 的 33 個關鍵點（x, y 為 0–1 正規化，y 向下；visibility 0–1）。
「左／右」指受測者自己的左右手，不是畫面左右。

手勢定義（建議，需工程與操作人員確認）：
- raise_left ：左手腕明顯高於左肩，右手腕低於右肩
- raise_right：右手腕明顯高於右肩，左手腕低於左肩
- stop       ：雙手腕都明顯高於肩（雙手高舉 = 暫停）。同時符合兩手舉起時一律判 stop，所以 stop 天生優先。
- neutral    ：雙手腕都低於肩
- unknown    ：關鍵點被遮擋、人太遠／側身、或介於兩者之間的模糊姿勢
"""
from __future__ import annotations

from dataclasses import dataclass, field

NOSE, L_SHOULDER, R_SHOULDER, L_WRIST, R_WRIST = 0, 11, 12, 15, 16
REQUIRED = (L_SHOULDER, R_SHOULDER, L_WRIST, R_WRIST)


@dataclass
class Landmark:
    x: float
    y: float
    visibility: float = 1.0


@dataclass
class Classification:
    gesture: str
    confidence: float
    quality: list[str] = field(default_factory=list)  # 例如 OCCLUDED、TOO_FAR、AMBIGUOUS


class GestureClassifier:
    def __init__(self, visibility_min: float = 0.5, raise_ratio: float = 0.6,
                 min_shoulder_width: float = 0.04):
        self.visibility_min = visibility_min
        self.raise_ratio = raise_ratio
        self.min_shoulder_width = min_shoulder_width

    @classmethod
    def from_config(cls, cfg: dict) -> "GestureClassifier":
        c = cfg.get("classifier", {})
        return cls(c.get("visibility_min", 0.5), c.get("raise_ratio", 0.6),
                   c.get("min_shoulder_width", 0.04))

    def classify(self, landmarks: list[Landmark], aspect: float = 4 / 3) -> Classification:
        """aspect = 影像寬/高，用來把 x、y 換成同一個尺度。"""
        if landmarks is None or len(landmarks) < 17:
            return Classification("unknown", 0.0, ["NO_LANDMARKS"])

        vis = min(landmarks[i].visibility for i in REQUIRED)
        if vis < self.visibility_min:
            return Classification("unknown", round(vis, 3), ["OCCLUDED"])

        def X(i):
            return landmarks[i].x * aspect

        def Y(i):
            return landmarks[i].y

        sw = abs(X(L_SHOULDER) - X(R_SHOULDER))
        if sw < self.min_shoulder_width:
            return Classification("unknown", round(vis, 3), ["TOO_FAR_OR_SIDEWAYS"])

        # 手腕高出肩膀多少（以肩寬為單位，正數 = 高於肩）
        lift_l = (Y(L_SHOULDER) - Y(L_WRIST)) / sw
        lift_r = (Y(R_SHOULDER) - Y(R_WRIST)) / sw
        up_l, up_r = lift_l >= self.raise_ratio, lift_r >= self.raise_ratio
        down_l, down_r = lift_l < 0, lift_r < 0

        def clarity(lift: float) -> float:
            # 舉越高越明確；剛好過門檻 = 0.85，高出 0.3 肩寬以上 = 1.0
            return max(0.0, min(1.0, 0.85 + (lift - self.raise_ratio) * 0.5))

        if up_l and up_r:
            g, geo = "stop", min(clarity(lift_l), clarity(lift_r))
        elif up_l and down_r:
            g, geo = "raise_left", clarity(lift_l)
        elif up_r and down_l:
            g, geo = "raise_right", clarity(lift_r)
        elif down_l and down_r:
            g, geo = "neutral", 1.0
        else:
            return Classification("unknown", round(vis, 3), ["AMBIGUOUS"])
        return Classification(g, round(min(vis, geo), 3), [])

"""由 hdi/state_machine.py 的 TRANSITIONS 自動產生 docs/狀態圖.md（Mermaid），確保圖和程式一致。"""
import os

from hdi.config import ROOT
from hdi.state_machine import TRANSITIONS

lines = ["# 狀態圖（由程式自動產生，請勿手改）", "",
         "來源：`hdi/state_machine.py` 的 `TRANSITIONS`。執行 `python make_state_diagram.py` 重新產生。", "",
         "```mermaid", "stateDiagram-v2", "    [*] --> DISARMED"]
seen = set()
for src, ev, cond, dst, act in TRANSITIONS:
    key = (src, ev, dst)
    if key in seen:
        continue
    seen.add(key)
    label = ev if act == "NONE" else f"{ev} / {act}"
    lines.append(f"    {src} --> {dst} : {label}")
lines += ["```", "", "## 轉移表", "", "| 起點 | 事件 | 條件 | 終點 | 送出動作 |", "|---|---|---|---|---|"]
for src, ev, cond, dst, act in TRANSITIONS:
    lines.append(f"| {src} | {ev} | {cond} | {dst} | {act} |")
lines += ["", "## 重點", "",
          "- 只有 READY 會接受互動手勢；RESPONDING 等回執時不接受新互動，只接受 stop。",
          "- SAFE_STOP 和 MANUAL **沒有任何自動離開的路徑**，一定要操作人員重設（→ DISARMED），再啟用（→ READY）。",
          "- `REQUEST_SAFE_STOP` 只是『請求』。實機上要做懸停、降落或其他動作，由核准機型的失效策略決定，本程式不自行選擇。"]
os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
with open(os.path.join(ROOT, "docs", "狀態圖.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print("已寫入 docs/狀態圖.md")

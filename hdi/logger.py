"""Logger：CSV 連續互動記錄。只記匿名事件與指標，不存影像。"""
from __future__ import annotations

import csv
import os
from typing import Optional

from .schema import LOG_COLUMNS, LogRecord


class Logger:
    def __init__(self, path: Optional[str] = None):
        self.records: list[LogRecord] = []
        self.path = path
        self._fh = None
        self._writer = None
        if path:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            self._fh = open(path, "w", newline="", encoding="utf-8-sig")
            self._writer = csv.DictWriter(self._fh, fieldnames=LOG_COLUMNS)
            self._writer.writeheader()

    def write(self, rec: LogRecord):
        self.records.append(rec)
        if self._writer:
            self._writer.writerow(rec.as_row())
            self._fh.flush()

    def close(self):
        if self._fh:
            self._fh.close()
            self._fh = None

"""进度记录：把已完成的跑步写进 ``state.json``，支持断点续跑。

原版没有任何进度记录，脚本中途挂了以后只能靠人肉数周数——这也是
「记得周数要 -1」这种坑的来源之一。
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

from .schedule import RunSlot

STATE_VERSION = 1


class RunState:
    """已完成场次的持久化记录。"""

    def __init__(self, path):
        self.path = Path(path)
        self._completed: set[str] = set()
        self.load()

    # ------------------------------------------------------------------ 读写

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            with self.path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            return
        completed = data.get("completed")
        if isinstance(completed, list):
            self._completed = {str(item) for item in completed}

    def save(self) -> None:
        payload = {
            "version": STATE_VERSION,
            "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "completed": sorted(self._completed),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(".json.tmp")
        with temp_path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(temp_path, self.path)

    # ------------------------------------------------------------------ 查询

    @property
    def completed(self) -> set[str]:
        return set(self._completed)

    def is_completed(self, slot: RunSlot) -> bool:
        return slot.key in self._completed

    def mark_completed(self, slot: RunSlot) -> None:
        self._completed.add(slot.key)

    def unmark(self, slot: RunSlot) -> None:
        self._completed.discard(slot.key)

    def clear(self) -> None:
        self._completed.clear()


__all__ = ["RunState", "STATE_VERSION"]

"""自动获取「本学期开始日」。

默认配置里的「第 1 周起始日」不再写死，而是启动时实时查询上海交通大学
开放平台的校历接口（见 :mod:`autorun_app.sjtu_semester`）：

* 检测成功 → 用它作为**默认配置**的起始日；
* 检测失败（没网 / 校历未发布 / 接口变动）→ 依次退回
  「上次配置里的日期」→「兜底常量」，并把失败原因说清楚。

注意：为了让启动不至于卡在网络上，`sjtu_semester._http_json` 的重试次数与
超时被调小为 2 次 / 6 秒（原脚本是 3 次 / 20 秒）。
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass

from . import sjtu_semester

#: 兜底日期：只在「自动检测失败 + 没有任何历史配置」时用到
FALLBACK_SEMESTER_START = datetime.date(2026, 9, 14)


@dataclass(frozen=True)
class SemesterInfo:
    """本学期信息（检测失败时只有 ``reason`` 有意义）。"""

    start: datetime.date | None = None
    name: str | None = None
    end: datetime.date | None = None
    first_class_day: datetime.date | None = None
    on_vacation: bool = False
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.start is not None

    def describe(self) -> str:
        """一句话描述，用于控制台提示。"""
        if not self.ok:
            return f"没能自动识别本学期开始日（{self.reason}）"
        parts = [self.name or "本学期"]
        if self.on_vacation:
            parts.append("当前是假期，按下一学期计算")
        parts.append(f"第 1 周从 {self.start.isoformat()}（周一）起")
        if self.end:
            parts.append(f"学期结束 {self.end.isoformat()}")
        return "，".join(parts)


def detect_semester(when: datetime.date | str | None = None, *, enabled: bool = True) -> SemesterInfo:
    """查询校历，返回本学期信息；任何异常都会被翻译成 ``reason``。"""
    if not enabled:
        return SemesterInfo(reason="已关闭自动检测")

    try:
        semester = sjtu_semester.get_semester(when)
        start = sjtu_semester.get_semester_start(when)
    except Exception as exc:  # noqa: BLE001 - 网络、JSON、接口变动都兜住
        return SemesterInfo(reason=f"{type(exc).__name__}: {exc}")

    if start is None:  # pragma: no cover - get_semester_start 保证非 None
        return SemesterInfo(reason="校历没有返回可用的学期")

    if semester is None:
        return SemesterInfo(start=start, on_vacation=True, reason="当前日期处于假期")

    return SemesterInfo(
        start=semester.start,
        name=semester.name,
        end=semester.end,
        first_class_day=semester.first_class_day,
        on_vacation=False,
    )


__all__ = ["FALLBACK_SEMESTER_START", "SemesterInfo", "detect_semester"]

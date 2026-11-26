"""学期日期表：把「第几周、周几」翻译成具体日期。

原版逻辑写在 ``calculate_dates.py`` 里，用 0 基的周数 + 手写 5 天循环，
README 还得叮嘱用户「记得周数 -1」。这里改成 1 基周数 + 显式 weekday 列表，
并且去重排序，保证每场跑步的时间顺序。
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass

from .settings import WEEKDAY_NAMES, ScheduleSettings

_MONDAY = 0


@dataclass(frozen=True, order=True)
class RunSlot:
    """一次计划中的跑步。"""

    date: datetime.date
    time: datetime.time

    @property
    def moment(self) -> datetime.datetime:
        """日期 + 时刻。"""
        return datetime.datetime.combine(self.date, self.time)

    @property
    def key(self) -> str:
        """用于进度记录的稳定标识。"""
        return f"{self.date.isoformat()} {self.time.strftime('%H:%M:%S')}"

    @property
    def weekday_name(self) -> str:
        return WEEKDAY_NAMES[self.date.weekday()]

    def label(self) -> str:
        """人类可读的一行描述。"""
        return f"{self.date.isoformat()} {self.weekday_name} {self.time.strftime('%H:%M:%S')}"


def build_schedule(schedule: ScheduleSettings) -> list[RunSlot]:
    """生成并按时间排序的跑步时间表。

    ``semester_start`` 所在的那一周被当作第 1 周（自动对齐到该周周一），
    ``weeks`` 从 1 开始计数，因此第 N 周的第 D 天（``weekdays`` 里 D=0 表示周一）
    等于 ``该周周一 + 7*(N-1) + D`` 天。
    """
    monday = first_week_monday(schedule)
    slots: set[RunSlot] = set()
    for week in schedule.weeks:
        for weekday in schedule.weekdays:
            date = monday + datetime.timedelta(weeks=week - 1, days=weekday)
            slots.add(RunSlot(date=date, time=schedule.run_time))
    return sorted(slots)


def first_week_monday(schedule: ScheduleSettings) -> datetime.date:
    """第 1 周的周一（``semester_start`` 不在周一时自动向前对齐）。"""
    return schedule.semester_start - datetime.timedelta(days=schedule.semester_start.weekday())


def semester_start_is_monday(schedule: ScheduleSettings) -> bool:
    """``semester_start`` 是否真的是周一。"""
    return schedule.semester_start.weekday() == _MONDAY


def format_table(slots: list[RunSlot], plan: str | None = None) -> str:
    """把时间表格式化成等宽表格文本。"""
    if not slots:
        return "（时间表为空）"
    header = f"{'#':>3}  {'日期':<10}  {'星期':<4}  {'时刻':<8}"
    if plan:
        header += f"  {'计划':<6}"
    lines = [header, "-" * len(header)]
    for index, slot in enumerate(slots, 1):
        line = f"{index:>3}  {slot.date.isoformat():<10}  {slot.weekday_name:<4}  {slot.time.strftime('%H:%M:%S'):<8}"
        if plan:
            line += f"  {plan:<6}"
        lines.append(line)
    return "\n".join(lines)


__all__ = [
    "RunSlot",
    "build_schedule",
    "first_week_monday",
    "format_table",
    "semester_start_is_monday",
]

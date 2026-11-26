"""「跑步配置」——向导管理的全部内容。

一个 :class:`Profile` 就是一份可以存进 ``settings.yaml`` 的配置快照：

* ``weeks`` 教学周（从 1 开始）
* ``semester_start`` 第 1 周起始日（会自动对齐到该周周一）
* ``weekdays`` 一周内跑哪几天（0=周一）
* ``run_time`` 每场把模拟器时间设置成当天的哪个时刻
* ``plan`` 跑步路线（``plans/`` 下的 yaml 文件名）

默认配置写在代码里（:data:`DEFAULT_PROFILE` 的取值），上次使用的配置就是
``settings.yaml`` 里当前的内容——两者相同的话界面上只展示一次。
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from sjtuautorun.config import available_plans
from sjtuautorun.constants.custom_exceptions import ConfigError

from .plans import load_plan_summary
from .semester import FALLBACK_SEMESTER_START
from .settings import WEEKDAY_NAMES, ScheduleSettings

#: 默认配置（第 1 周起始日不写死，由校历自动检测后传入）
DEFAULT_WEEKS: tuple[int, ...] = (1, 2, 3, 4)
DEFAULT_WEEKDAYS: tuple[int, ...] = (0, 1, 2, 3, 4)
DEFAULT_RUN_TIME = datetime.time(10, 30, 0)
PREFERRED_PLAN = "光体"

#: 一个学期至少要跑多少场（20 场 × 约 4 km ≈ 80 km）
MIN_RUNS = 20

#: 向导里可选择的教学周上限
MAX_WEEKS = 20


def format_number_runs(values: Iterable[int]) -> str:
    """把 ``[1,2,3,4,7]`` 格式化成 ``1~4,7``（连续区间用 ~ 合并）。"""
    numbers = sorted(set(values))
    if not numbers:
        return "（无）"
    parts: list[str] = []
    start = previous = numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number
            continue
        parts.append(f"{start}" if start == previous else f"{start}~{previous}")
        start = previous = number
    parts.append(f"{start}" if start == previous else f"{start}~{previous}")
    return ",".join(parts)


@dataclass(frozen=True)
class Profile:
    """一份完整的跑步配置。"""

    weeks: tuple[int, ...]
    semester_start: datetime.date
    weekdays: tuple[int, ...]
    run_time: datetime.time
    plan: str

    def __post_init__(self) -> None:
        # 归一化：去重 + 排序，保证同样的选择得到相等的 Profile
        object.__setattr__(self, "weeks", tuple(sorted({int(week) for week in self.weeks})))
        object.__setattr__(self, "weekdays", tuple(sorted({int(day) for day in self.weekdays})))

    # ------------------------------------------------------------------ 派生

    @property
    def run_count(self) -> int:
        """总场次 = 周数 × 每周天数。"""
        return len(self.weeks) * len(self.weekdays)

    @property
    def schedule(self) -> ScheduleSettings:
        """转成日期表需要的结构。"""
        return ScheduleSettings(
            weeks=tuple(sorted(self.weeks)),
            semester_start=self.semester_start,
            weekdays=tuple(sorted(self.weekdays)),
            run_time=self.run_time,
        )

    @property
    def monday(self) -> datetime.date:
        """第 1 周的周一。"""
        return self.semester_start - datetime.timedelta(days=self.semester_start.weekday())

    # ------------------------------------------------------------------ 读写

    def to_config(self) -> dict[str, Any]:
        """转成可以合并进配置字典的结构。"""
        return {
            "plan": self.plan,
            "schedule": {
                "weeks": list(self.weeks),
                "semester_start": self.semester_start.isoformat(),
                "weekdays": list(self.weekdays),
                "run_time": self.run_time.strftime("%H:%M:%S"),
            },
        }

    @classmethod
    def try_from_config(cls, config: dict) -> "Profile | None":
        """从配置字典里读出 Profile；配置不完整/非法时返回 None。"""
        try:
            schedule = ScheduleSettings.from_config(config)
        except ConfigError:
            return None
        plan = config.get("plan") or "default"
        return cls(
            weeks=schedule.weeks,
            semester_start=schedule.semester_start,
            weekdays=schedule.weekdays,
            run_time=schedule.run_time,
            plan=str(plan),
        )

    def apply_to(self, config: dict) -> dict:
        """把本配置写入配置字典（就地修改并返回）。"""
        config.update(self.to_config())
        return config

    # ------------------------------------------------------------------ 展示

    def describe(self, plan_root: Path | str | None = None) -> list[str]:
        """用于向用户展示的多行描述。"""
        lines = [
            f"教学周    : 第 {format_number_runs(self.weeks)} 周",
            f"第 1 周   : {self.monday.isoformat()}（周一）起",
            f"星期      : {'、'.join(WEEKDAY_NAMES[day] for day in sorted(self.weekdays))}",
            f"开跑时刻  : {self.run_time.strftime('%H:%M:%S')}",
        ]

        plan_text = self.plan
        distance_km = None
        if plan_root:
            try:
                summary = load_plan_summary(plan_root, self.plan)
            except (ConfigError, FileNotFoundError, OSError):
                lines.append(f"跑步路线  : {plan_text}")
                return lines
            plan_text = (
                f"{summary.name}（{summary.mode}，{summary.distance:.0f} m/次，"
                f"约 {summary.estimated_seconds / 60:.0f} 分钟）"
            )
            distance_km = summary.distance / 1000
        lines.append(f"跑步路线  : {plan_text}")

        total = f"合计      : {self.run_count} 场"
        if distance_km:
            total += f"，约 {self.run_count * distance_km:.1f} km"
        lines.append(total)
        return lines


def default_profile(
    plan_root: Path | str | None,
    semester_start: datetime.date | None = None,
) -> Profile:
    """内置默认配置。

    Args:
        plan_root: 跑步计划目录，用于挑选默认路线
        semester_start: 第 1 周起始日，通常传入校历自动检测的结果；
            为空时退回 :data:`~autorun_app.semester.FALLBACK_SEMESTER_START`
    """
    plans = available_plans(plan_root) if plan_root else []
    if PREFERRED_PLAN in plans:
        plan = PREFERRED_PLAN
    elif plans:
        plan = plans[0]
    else:
        plan = "default"
    return Profile(
        weeks=DEFAULT_WEEKS,
        semester_start=semester_start or FALLBACK_SEMESTER_START,
        weekdays=DEFAULT_WEEKDAYS,
        run_time=DEFAULT_RUN_TIME,
        plan=plan,
    )


def check_min_runs(profile: Profile, plan_root: Path | str | None) -> str | None:
    """检查场次是否达标。

    Returns:
        达标返回 None，否则返回给用户看的错误提示
    """
    if profile.run_count >= MIN_RUNS:
        return None

    distance_km = None
    if plan_root:
        try:
            distance_km = load_plan_summary(plan_root, profile.plan).distance / 1000
        except (ConfigError, FileNotFoundError, OSError):
            distance_km = None

    detail = f"{len(profile.weeks)} 周 × {len(profile.weekdays)} 天 = {profile.run_count} 场"
    if distance_km:
        detail += f"，约 {profile.run_count * distance_km:.1f} km"
    return (
        f"{detail}，总长度小于 80 公里（至少需要 {MIN_RUNS} 场）"
        "；只想补跑其中几周的话，用命令行 python main.py --weeks 3,4（不受此限制）"
    )


__all__ = [
    "DEFAULT_RUN_TIME",
    "DEFAULT_WEEKDAYS",
    "DEFAULT_WEEKS",
    "MAX_WEEKS",
    "MIN_RUNS",
    "PREFERRED_PLAN",
    "Profile",
    "check_min_runs",
    "default_profile",
    "format_number_runs",
]

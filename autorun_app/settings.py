"""项目配置：把 yaml 里杂乱的字段解析成有校验的强类型对象。

原版把这些参数写在 ``calculate_dates.py`` 里（``runweeks`` / ``str_SemesterStartTime``
两个全局变量，还要「记得周数要 -1」），既容易写错也难以校验。现在统一放在
``settings.yaml`` 的 ``schedule`` 段，并在这里做校验。
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from pathlib import Path

from sjtuautorun.config import available_plans, load_settings, resolve_plan_path
from sjtuautorun.constants.custom_exceptions import ConfigError

#: weekday 的数字含义与 ``datetime.date.weekday()`` 一致：0=周一 ... 6=周日
WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _parse_date(value, field_name: str) -> datetime.date:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        text = value.strip()
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
            try:
                return datetime.datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    raise ConfigError(
        f"配置项 {field_name} 必须是日期（如 2026-03-03），当前为 {value!r}"
    )


def _parse_time(value, field_name: str) -> datetime.time:
    if isinstance(value, datetime.datetime):
        return value.time().replace(microsecond=0)
    if isinstance(value, datetime.time):
        return value
    if isinstance(value, str):
        text = value.strip()
        for fmt in ("%H:%M:%S", "%H:%M", "%H点%M分"):
            try:
                return datetime.datetime.strptime(text, fmt).time()
            except ValueError:
                continue
    raise ConfigError(
        f"配置项 {field_name} 必须是时间（如 10:30:00），当前为 {value!r}"
    )


def _parse_int_list(value, field_name: str, minimum: int, maximum: int) -> tuple[int, ...]:
    if isinstance(value, str):
        value = [item for item in value.replace("，", ",").split(",") if item.strip()]
    if not isinstance(value, (list, tuple)):
        raise ConfigError(f"配置项 {field_name} 必须是列表，当前为 {value!r}")

    result: list[int] = []
    for item in value:
        try:
            number = int(item)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"配置项 {field_name} 中 {item!r} 不是整数") from exc
        if not minimum <= number <= maximum:
            raise ConfigError(
                f"配置项 {field_name} 中 {number} 超出范围 [{minimum}, {maximum}]"
            )
        if number not in result:
            result.append(number)
    return tuple(result)


@dataclass(frozen=True)
class ScheduleSettings:
    """学期内的跑步安排。"""

    weeks: tuple[int, ...]
    semester_start: datetime.date
    weekdays: tuple[int, ...]
    run_time: datetime.time

    @classmethod
    def from_config(cls, config: dict) -> "ScheduleSettings":
        section = config.get("schedule") or {}
        if not isinstance(section, dict):
            raise ConfigError("配置项 schedule 必须是映射(dict)")

        weeks = _parse_int_list(section.get("weeks") or [], "schedule.weeks", 1, 30)
        if not weeks:
            raise ConfigError(
                "配置项 schedule.weeks 不能为空：请填写需要跑步的教学周（从 1 开始计数），"
                "例如 weeks: [1, 2, 3, 4]"
            )

        raw_start = section.get("semester_start")
        if not raw_start:
            raise ConfigError(
                "配置项 schedule.semester_start 不能为空：请填写学期第 1 周周一的日期，"
                "例如 semester_start: 2026-03-03"
            )
        semester_start = _parse_date(raw_start, "schedule.semester_start")

        weekdays = _parse_int_list(
            section.get("weekdays") or [0, 1, 2, 3, 4], "schedule.weekdays", 0, 6
        )
        if not weekdays:
            raise ConfigError("配置项 schedule.weekdays 不能为空")

        run_time = _parse_time(section.get("run_time") or "10:30:00", "schedule.run_time")

        return cls(
            weeks=tuple(sorted(weeks)),
            semester_start=semester_start,
            weekdays=tuple(sorted(weekdays)),
            run_time=run_time,
        )


@dataclass(frozen=True)
class AppSettings:
    """一次运行所需的全部项目配置。"""

    project_root: Path
    settings_path: Path
    plan: str | None
    plan_root: Path
    log_level: str
    emulator_dir: str
    emulator_index: int
    schedule: ScheduleSettings
    #: 原始配置字典（传给 sjtuautorun），不参与比较与展示
    raw: dict = field(repr=False, compare=False)

    # ------------------------------------------------------------------ 构造

    @classmethod
    def load(cls, settings_path, project_root) -> "AppSettings":
        config = load_settings(settings_path, base_dir=project_root)
        return cls.from_config(config, settings_path=settings_path, project_root=project_root)

    @classmethod
    def from_config(cls, config: dict, settings_path, project_root) -> "AppSettings":
        project_root = Path(project_root)
        plan_root = Path(config["PLAN_ROOT"])
        plan = config.get("plan")

        # 提前校验计划文件存在，避免跑到一半才发现名字写错
        resolve_plan_path(plan_root, plan)

        emulator = config.get("emulator") or {}
        return cls(
            project_root=project_root,
            settings_path=Path(settings_path),
            plan=plan,
            plan_root=plan_root,
            log_level=str(config.get("log_level") or "INFO"),
            emulator_dir=str(emulator.get("emulator_dir") or ""),
            emulator_index=int(emulator.get("emulator_index", 0) or 0),
            schedule=ScheduleSettings.from_config(config),
            raw=config,
        )

    # ------------------------------------------------------------------ 展示

    def describe(self) -> list[str]:
        """"返回用于 dry-run 展示的配置摘要。"""
        plan_names = available_plans(self.plan_root)
        return [
            f"项目目录      : {self.project_root}",
            f"配置文件      : {self.settings_path}",
            f"模拟器目录    : {self.emulator_dir or '（自动检测）'}",
            f"模拟器实例    : {self.emulator_index}",
            f"跑步路线      : {self.plan or 'default'}（可选: {', '.join(plan_names) or '无'}）",
            f"日志级别      : {self.log_level}",
            f"教学周        : {list(self.schedule.weeks)}",
            f"第 1 周起始日 : {self.schedule.semester_start}",
            f"星期          : {[WEEKDAY_NAMES[day] for day in self.schedule.weekdays]}",
            f"开跑时刻      : {self.schedule.run_time.strftime('%H:%M:%S')}",
            f"合计场次      : {len(self.schedule.weeks) * len(self.schedule.weekdays)} 场",
        ]


__all__ = ["AppSettings", "ScheduleSettings", "WEEKDAY_NAMES"]

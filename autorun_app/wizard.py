"""配置向导：运行 ``python main.py`` 时引导用户确定跑步配置。

流程：

1. 展示「上次配置」与「默认配置」（两者一致时只展示一次）；
2. 让用户选择「直接使用」还是「重新配置」；
3. 重新配置时依次询问：教学周 → 第 1 周起始日 → 星期 → 开跑时刻 → 跑步路线；
4. 校验「周数 × 星期数 >= 20」（约 80 公里），不达标就提示并回到第 3 步重来。
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path

from sjtuautorun.config import available_plans
from sjtuautorun.constants.custom_exceptions import ConfigError

from .plans import load_plan_summary
from .profile import MAX_WEEKS, Profile, check_min_runs
from .prompt import Choice, Prompter
from .settings import WEEKDAY_NAMES

WEEKDAY_LABELS = tuple(WEEKDAY_NAMES)


@dataclass(frozen=True)
class WizardResult:
    """向导的结果。"""

    profile: Profile
    #: ``last`` 使用上次配置 / ``default`` 使用默认配置 / ``edited`` 重新配置
    source: str

    @property
    def edited(self) -> bool:
        return self.source == "edited"


# --------------------------------------------------------------------------- 解析


def parse_date_text(text: str) -> datetime.date | None:
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return datetime.datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def parse_time_text(text: str) -> datetime.time | None:
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.datetime.strptime(text.strip(), fmt).time()
        except ValueError:
            continue
    return None


def _print_profile(profile: Profile, plan_root: Path | str | None) -> None:
    for line in profile.describe(plan_root):
        print(f"  {line}")


# --------------------------------------------------------------------------- 各步提问


def _ask_weeks(prompter: Prompter, default: tuple[int, ...]) -> tuple[int, ...]:
    choices = [Choice(f"第 {week} 周", week) for week in range(1, MAX_WEEKS + 1)]
    while True:
        picked = prompter.multi_select("选择要跑的教学周（从第 1 周开始计数）", choices, default=default)
        if picked:
            return tuple(sorted(int(week) for week in picked))
        print("  ✗ 至少要选择一周")


def _ask_semester_start(prompter: Prompter, default: datetime.date) -> datetime.date:
    message = "第 1 周的起始日（YYYY-MM-DD；默认值按校历自动检测，可直接回车）"
    while True:
        text = prompter.text(
            message,
            default=default.isoformat(),
            validate=lambda value: None
            if parse_date_text(value)
            else "日期格式不对，请写成 2026-03-03 这样",
        )
        start = parse_date_text(text)
        if start is None:  # 理论上 validate 已经拦住
            continue
        monday = start - datetime.timedelta(days=start.weekday())
        if start != monday:
            print(
                f"  → {start} 是{WEEKDAY_NAMES[start.weekday()]}，"
                f"第 1 周按该周周一 {monday} 计算"
            )
        print(
            f"  → 第 1 周范围：{monday}（周一）~ "
            f"{monday + datetime.timedelta(days=6)}（周日）"
        )
        return start


def _ask_weekdays(prompter: Prompter, default: tuple[int, ...]) -> tuple[int, ...]:
    choices = [Choice(WEEKDAY_LABELS[day], day) for day in range(7)]
    while True:
        picked = prompter.multi_select("选择每周跑哪几天", choices, default=default)
        if picked:
            return tuple(sorted(int(day) for day in picked))
        print("  ✗ 至少要选择一天")


def _ask_run_time(prompter: Prompter, default: datetime.time) -> datetime.time:
    text = prompter.text(
        "每场的开跑时刻（HH:MM 或 HH:MM:SS）",
        default=default.strftime("%H:%M:%S"),
        validate=lambda value: None if parse_time_text(value) else "时间格式不对，例如 10:30",
    )
    result = parse_time_text(text)
    return result if result is not None else default


def _ask_plan(prompter: Prompter, default: str, plan_root: Path | str) -> str:
    plans = available_plans(plan_root)
    if not plans:
        print("  （plans 目录里没有可选路线，沿用当前设置）")
        return default

    choices: list[Choice] = []
    for name in plans:
        try:
            summary = load_plan_summary(plan_root, name)
        except (ConfigError, FileNotFoundError, OSError):
            choices.append(Choice(name, name))
            continue
        choices.append(
            Choice(
                f"{name}（{summary.mode}，{summary.distance:.0f} m/次，"
                f"约 {summary.estimated_seconds / 60:.0f} 分钟）",
                name,
            )
        )
    return prompter.select("选择跑步路线", choices, default=default if default in plans else plans[0])


# --------------------------------------------------------------------------- 主流程


def _edit(
    prompter: Prompter,
    base: Profile,
    plan_root: Path | str,
    *,
    semester_start: datetime.date | None = None,
) -> Profile:
    """逐项配置；场次不达标时整体重来（并沿用上一轮的选择作为默认值）。

    Args:
        base: 其它字段（周次/星期/时刻/路线）的默认值
        semester_start: 起始日的默认值；通常传校历自动检测的结果，
            这样即使「上次配置」是上个学期的，也不会默认填错日期
    """
    print()
    print("进入配置（Ctrl+C 可随时取消）")
    current = base
    date_default = semester_start or base.semester_start
    while True:
        weeks = _ask_weeks(prompter, current.weeks)
        date_default = _ask_semester_start(prompter, date_default)
        weekdays = _ask_weekdays(prompter, current.weekdays)
        run_time = _ask_run_time(prompter, current.run_time)
        plan = _ask_plan(prompter, current.plan, plan_root)

        current = Profile(
            weeks=weeks,
            semester_start=date_default,
            weekdays=weekdays,
            run_time=run_time,
            plan=plan,
        )

        problem = check_min_runs(current, plan_root)
        if problem is None:
            print()
            print("配置完成：")
            _print_profile(current, plan_root)
            return current

        print()
        print(f"  ✗ {problem}")
        print("  请重新配置（下面的默认值沿用刚才的选择）。")
        print()


def run_wizard(
    prompter: Prompter,
    last: Profile | None,
    default: Profile,
    plan_root: Path | str,
    *,
    default_note: str | None = None,
) -> WizardResult:
    """跑一遍向导，返回用户最终确认的配置。

    Args:
        default_note: 展示默认配置时附带的说明（例如「起始日来自校历自动检测」）
    """
    print()
    print("=" * 70)
    print(" 交我润 Ultra · 配置向导")
    print("=" * 70)

    def show_note() -> None:
        if default_note:
            print(f"  {default_note}")

    if last is None:
        print("没有找到可用的上次配置，下面是默认配置：")
        _print_profile(default, plan_root)
        show_note()
        options = [Choice("直接使用", "default"), Choice("重新配置", "edit")]
        picked = prompter.select("请选择", options, default="default")
        if picked == "edit":
            return WizardResult(
                _edit(prompter, default, plan_root, semester_start=default.semester_start), "edited"
            )
        return WizardResult(default, "default")

    if last == default:
        print("上次配置与默认配置一致，直接使用默认配置：")
        _print_profile(default, plan_root)
        show_note()
        options = [Choice("直接使用", "default"), Choice("重新配置", "edit")]
        picked = prompter.select("请选择", options, default="default")
    else:
        print("上次配置：")
        _print_profile(last, plan_root)
        print()
        print("默认配置：")
        _print_profile(default, plan_root)
        show_note()
        options = [
            Choice("使用上次配置", "last"),
            Choice("使用默认配置", "default"),
            Choice("重新配置", "edit"),
        ]
        picked = prompter.select("请选择", options, default="last")

    if picked == "edit":
        return WizardResult(
            _edit(prompter, last, plan_root, semester_start=default.semester_start), "edited"
        )
    if picked == "last":
        return WizardResult(last, "last")
    return WizardResult(default, "default")


__all__ = [
    "WizardResult",
    "parse_date_text",
    "parse_time_text",
    "run_wizard",
]

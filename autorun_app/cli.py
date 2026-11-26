"""命令行入口。

用法示例::

    python main.py                     # 交互式向导：用上次配置 / 默认配置 / 重新配置
    python main.py --dry-run           # 只看时间表，不动模拟器
    python main.py --no-wizard -y      # 直接用已保存的配置开跑
    python main.py --weeks 3,4         # 非交互：临时只跑第 3、4 周
    python main.py --resume            # 跳过 state.json 里已完成的场次
    python main.py --list-plans        # 列出可用跑步路线
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from sjtuautorun.config import available_plans, load_settings, validate_emulator
from sjtuautorun.constants.custom_exceptions import ConfigError
from sjtuautorun.runtime import Runtime

from . import PROJECT_ROOT, __version__
from .errors import print_error
from .plans import load_plan_summary
from .profile import Profile, default_profile
from .prompt import Cancelled, make_prompter
from .runner import execute, format_duration
from .schedule import build_schedule, format_table, first_week_monday, semester_start_is_monday
from .semester import detect_semester
from .settings import AppSettings
from .settings_writer import save_settings
from .state import RunState
from .ui import Console
from .wizard import run_wizard

#: 单场跑步之外的额外开销（启动模拟器、打开交我办、收尾），用于估算总耗时
OVERHEAD_SECONDS = 120


def _int_list(text: str) -> list[int]:
    parts = [item for item in re.split(r"[,，\s]+", text.strip()) if item]
    if not parts:
        raise argparse.ArgumentTypeError(f"无法解析整数列表: {text!r}")
    try:
        return [int(item) for item in parts]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"无法解析整数列表: {text!r}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sjtu-autorun-ultra",
        description="交我润 Ultra：批量自动完成交我办校园跑",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "不带任何参数运行时，会先进入配置向导：确认使用上次配置/默认配置，\n"
            "或者重新选择教学周、学期起始日、星期、开跑时刻与跑步路线。\n"
            "默认配置里的「第 1 周起始日」会按上海交通大学校历自动检测。"
        ),
    )
    parser.add_argument("--settings", type=Path, help="配置文件路径（默认 项目根目录/settings.yaml）")
    parser.add_argument("--plan", help="跑步路线名（plans 目录下的 yaml 文件名），指定后跳过向导")
    parser.add_argument("--weeks", type=_int_list, help="教学周，逗号分隔，从 1 开始，例如 1,2,3,4")
    parser.add_argument("--start", help="第 1 周起始日，例如 2026-09-14")
    parser.add_argument("--weekdays", type=_int_list, help="星期，0=周一 ... 6=周日，例如 0,1,2,3,4")
    parser.add_argument("--run-time", help="每天的开跑时刻，例如 10:30:00")
    parser.add_argument("--from", dest="start_from", type=int, help="从时间表中的第几场开始（1 开始）")
    parser.add_argument("--resume", action="store_true", help="跳过 state.json 中已完成的场次")
    parser.add_argument("--continue-on-error", action="store_true", help="单场失败后继续后面的场次")
    parser.add_argument("--state", type=Path, help="进度文件路径（默认 项目根目录/state.json）")
    parser.add_argument("--log-level", help="文件日志级别：DEBUG / INFO / WARNING / ERROR")
    parser.add_argument("--no-wizard", action="store_true", help="跳过配置向导，直接使用 settings.yaml 里的配置")
    parser.add_argument("--no-semester-check", action="store_true", help="不联网检测校历，直接用已保存的起始日")
    parser.add_argument("--dry-run", action="store_true", help="只打印时间表，不启动模拟器")
    parser.add_argument("--list-plans", action="store_true", help="列出可用的跑步路线")
    parser.add_argument("-y", "--yes", action="store_true", help="跳过开始前的确认")
    parser.add_argument("--version", action="version", version=f"sjtu-autorun-ultra {__version__}")
    return parser


# ---------------------------------------------------------------- 辅助


def _configure_console() -> None:
    """让中文在重定向/非 UTF-8 控制台下也不会因编码异常退出。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001 - 部分环境（如 IDLE）不支持
            pass


def _stdin_is_tty() -> bool:
    try:
        return bool(sys.stdin and sys.stdin.isatty())
    except Exception:  # noqa: BLE001
        return False


def _resolve_settings_path(raw: Path | None) -> Path:
    if raw is None:
        return PROJECT_ROOT / "settings.yaml"
    return raw if raw.is_absolute() else (Path.cwd() / raw).resolve()


def _override_requested(args: argparse.Namespace) -> bool:
    """命令行是否已经明确指定了跑步参数（此时不走向导）。"""
    return any(
        value is not None
        for value in (args.plan, args.weeks, args.start, args.weekdays, args.run_time)
    )


def _wizard_skip_reason(args: argparse.Namespace) -> str | None:
    if args.no_wizard:
        return "指定了 --no-wizard"
    if args.list_plans:
        return "--list-plans"
    if args.dry_run:
        return "--dry-run"
    if _override_requested(args):
        return "命令行已指定跑步参数"
    if not _stdin_is_tty():
        return "当前不是交互终端"
    return None


def _apply_overrides(config: dict, args: argparse.Namespace) -> None:
    """把命令行参数覆盖到配置字典上。"""
    if args.plan:
        if args.plan not in available_plans(config["PLAN_ROOT"]):
            raise ConfigError(
                f"没有名为 {args.plan!r} 的跑步路线；可用路线: "
                f"{', '.join(available_plans(config['PLAN_ROOT'])) or '（无）'}"
            )
        config["plan"] = args.plan
    if args.log_level:
        level = args.log_level.upper()
        if level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
            raise ConfigError(f"不支持的日志级别: {args.log_level}")
        config["log_level"] = level

    schedule = config.setdefault("schedule", {})
    if args.weeks is not None:
        schedule["weeks"] = args.weeks
    if args.start is not None:
        schedule["semester_start"] = args.start
    if args.weekdays is not None:
        schedule["weekdays"] = args.weekdays
    if args.run_time is not None:
        schedule["run_time"] = args.run_time


def _verify_local_package() -> None:
    """确认用的是仓库内的 sjtuautorun，而不是 site-packages 里的旧版本。"""
    import sjtuautorun

    package_dir = Path(sjtuautorun.__file__).resolve().parent
    try:
        package_dir.relative_to(PROJECT_ROOT)
    except ValueError:
        raise ConfigError(
            "当前导入的 sjtuautorun 不是仓库内的副本："
            f"{package_dir}\n请从项目根目录用 `python main.py` 启动，"
            "或删除 `pip uninstall sjtuautorun` 后再试"
        ) from None


def _build_default_profile(config: dict, last: Profile | None, console: Console, args) -> tuple[Profile, str]:
    """构造默认配置：第 1 周起始日优先用校历自动检测的结果。"""
    plan_root = config["PLAN_ROOT"]
    info = detect_semester(enabled=not args.no_semester_check)

    if info.ok:
        console.ok(f"校历：{info.describe()}")
        note = f"（第 1 周起始日由校历自动检测：{info.start.isoformat()}）"
        start = info.start
    else:
        console.warn(f"{info.describe()}，改用已保存的日期")
        note = ""
        start = last.semester_start if last is not None else None
        if start is None:
            from .semester import FALLBACK_SEMESTER_START

            start = FALLBACK_SEMESTER_START
            console.warn(f"也没有历史配置，暂时按 {start.isoformat()} 计算，请在向导里改成正确的日期")

    return default_profile(plan_root, semester_start=start), note


def _resolve_profile(
    args: argparse.Namespace, config: dict, settings_path: Path, console: Console
) -> Profile | None:
    """确定本次使用的跑步配置：走向导 / 用上次 / 用默认。

    Returns:
        选定的 Profile；用户取消时返回 None
    """
    last_profile = Profile.try_from_config(config)
    reason = _wizard_skip_reason(args)

    if reason is not None:
        if last_profile is not None:
            if reason == "当前不是交互终端":
                console.note(f"（跳过配置向导：{reason}）")
            return last_profile
        default, _ = _build_default_profile(config, None, console, args)
        console.note("（没有可用的上次配置，使用默认配置）")
        default.apply_to(config)
        return default

    console.step("正在按校历查询本学期开始日…")
    default, note = _build_default_profile(config, last_profile, console, args)

    prompter = make_prompter()
    while True:
        try:
            result = run_wizard(prompter, last_profile, default, config["PLAN_ROOT"], default_note=note)
            break
        except Cancelled:
            console.blank()
            console.warn("已取消。")
            return None
        except Exception as exc:  # noqa: BLE001 - TUI 在个别终端上可能不可用
            if not getattr(prompter, "fancy", False):
                raise
            console.warn(f"交互界面不可用（{type(exc).__name__}），改用纯文本模式")
            prompter = make_prompter(force_plain=True)

    profile = result.profile
    if profile != last_profile:
        try:
            save_settings(settings_path, config, profile, PROJECT_ROOT)
        except OSError as exc:
            console.warn(f"配置已生效，但写回 {settings_path} 失败：{exc}")
        else:
            console.ok(f"已保存配置到 {settings_path}")

    profile.apply_to(config)
    return profile


# ---------------------------------------------------------------- 展示


def _print_plan(config: dict, settings: AppSettings, slots, console: Console) -> float:
    """打印本次计划概览与时间表，返回预计总耗时（秒）。"""
    summary = load_plan_summary(settings.plan_root, settings.plan)
    estimate = (summary.estimated_seconds + OVERHEAD_SECONDS) * len(slots)

    emulator_dir = str((config.get("emulator") or {}).get("emulator_dir") or "").strip()
    console.banner(
        "交我润 Ultra",
        f"{len(slots)} 场 · {slots[0].date.isoformat()} → {slots[-1].date.isoformat()} · "
        f"{summary.name} {summary.distance:.0f} m/场",
    )
    console.note(f"模拟器  {emulator_dir or '（自动检测）'}")
    console.note(f"安排    第 {_weeks_text(settings.schedule.weeks)} 周，"
                 f"{_weekdays_text(settings.schedule.weekdays)}，每天 {settings.schedule.run_time.strftime('%H:%M')}")
    console.note(f"预计    单场约 {summary.estimated_seconds / 60:.0f} 分钟，合计约 {format_duration(estimate, compact=True)}")
    console.blank()
    for line in format_table(slots).splitlines():
        console.write(f"   {line}")

    if not semester_start_is_monday(settings.schedule):
        console.warn(
            f"semester_start（{settings.schedule.semester_start}）不是周一，"
            f"已按该周周一 {first_week_monday(settings.schedule)} 计算"
        )
    return estimate


def _weeks_text(weeks) -> str:
    from .profile import format_number_runs

    return format_number_runs(weeks)


def _weekdays_text(weekdays) -> str:
    from .settings import WEEKDAY_NAMES

    return "、".join(WEEKDAY_NAMES[day] for day in sorted(weekdays))


def _print_summary(console: Console, report, log_dir: Path) -> int:
    console.blank()
    console.rule("完成")
    console.ok(f"成功 {len(report.succeeded)} 场，失败 {len(report.failed)} 场")
    if report.total_distance:
        console.note(f"累计里程 {report.total_distance / 1000:.1f} km，总耗时 {format_duration(report.total_elapsed)}")
    if report.failed:
        console.note("失败明细：")
        for outcome in report.failed:
            reason = outcome.error.splitlines()[0] if outcome.error else "未知原因"
            console.note(f"  · {outcome.slot.label()}：{reason}")
        console.note("处理完环境问题后，可以用 `python main.py --resume` 从断点继续")
    console.note(f"日志目录 {log_dir}")
    return 0 if not report.failed else 1


# ---------------------------------------------------------------- 主流程


def _run(args: argparse.Namespace, console: Console) -> int:
    _verify_local_package()
    settings_path = _resolve_settings_path(args.settings)
    config = load_settings(settings_path, base_dir=PROJECT_ROOT)

    if args.list_plans:
        names = available_plans(config["PLAN_ROOT"])
        console.banner("可用的跑步路线", str(config["PLAN_ROOT"]))
        for name in names:
            summary = load_plan_summary(config["PLAN_ROOT"], name)
            console.note(
                f"{name:<8} {summary.mode:<14} {summary.distance:>6.0f} m/场  "
                f"配速 {summary.speed[0]}~{summary.speed[1]}  {summary.points} 个途径点"
            )
        return 0

    if args.start_from is not None and args.start_from < 1:
        raise ConfigError("--from 必须 >= 1")

    if _resolve_profile(args, config, settings_path, console) is None:
        return 130

    _apply_overrides(config, args)
    settings = AppSettings.from_config(config, settings_path=settings_path, project_root=PROJECT_ROOT)
    slots = build_schedule(settings.schedule)

    state_path = args.state if args.state else PROJECT_ROOT / "state.json"
    if not Path(state_path).is_absolute():
        state_path = (Path.cwd() / state_path).resolve()
    state = RunState(state_path)

    if args.resume:
        skipped = [slot for slot in slots if state.is_completed(slot)]
        slots = [slot for slot in slots if not state.is_completed(slot)]
        if skipped:
            console.note(f"按 --resume 跳过已完成的 {len(skipped)} 场")
    if args.start_from is not None:
        slots = slots[args.start_from - 1 :]

    if not slots:
        console.blank()
        console.ok("没有需要执行的场次。")
        return 0

    # 真跑之前才校验模拟器（--dry-run 在任何机器上都应该能看时间表）
    if not args.dry_run:
        install_dir = validate_emulator(config)
        config.setdefault("emulator", {})["emulator_dir"] = str(install_dir)

    estimate = _print_plan(config, settings, slots, console)

    if args.dry_run:
        console.blank()
        console.note("（--dry-run：未启动模拟器）")
        return 0

    console.blank()
    if not args.yes:
        try:
            confirmed = make_prompter().confirm(
                f"即将开始 {len(slots)} 场（预计 {format_duration(estimate, compact=True)}），现在开始吗？",
                default=False,
            )
        except Cancelled:
            console.blank()
            console.warn("已取消。")
            return 1
        if not confirmed:
            console.warn("已取消。")
            return 1

    runtime = Runtime(config)
    console.blank()
    console.note(f"日志目录 {runtime.log_dir}")
    console.note("详细过程写在这个目录里；控制台只显示简要进度。")

    try:
        report = execute(
            runtime,
            settings,
            slots,
            state,
            console,
            continue_on_error=args.continue_on_error,
        )
    finally:
        runtime.close()

    return _print_summary(console, report, runtime.log_dir)


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    console = Console()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        return _run(args, console)
    except KeyboardInterrupt:
        console.blank()
        console.warn("已手动中断，已完成的场次已记录在 state.json（可用 --resume 继续）")
        return 130
    except Exception as exc:  # noqa: BLE001 - 一律翻译成人话
        print_error(console, exc)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

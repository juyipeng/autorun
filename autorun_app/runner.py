"""批量执行跑步场次。

一轮的固定流程（顺序很关键）：

1. **恢复真实时间**：如果模拟器还在运行，先把它的时钟拨回宿主机时间。
   交我办需要正确的系统时间才能完成 TLS 握手/登录，所以必须先连接、后改时间；
2. ``start_timer()``：启动（或复用）模拟器 -> 连接 adb -> 打开交我办 ->
   进入「去跑步」页面；
3. **把模拟器时间改成这一场的日期**（这一步决定了跑步记录落在哪一周）；
4. 执行跑步计划（带进度条）；
5. 记录进度。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from sjtuautorun.constants.custom_exceptions import ClockError
from sjtuautorun.controller.windows_controller import WindowsController
from sjtuautorun.mygo import RunPlan

from .emulator_clock import EmulatorClock
from .errors import print_error
from .plans import load_plan_summary
from .schedule import RunSlot
from .state import RunState
from .ui import Console


def format_duration(seconds: float, *, compact: bool = False) -> str:
    """把秒数格式化成「X 小时 Y 分 Z 秒」。

    Args:
        compact: 为 True 时省略「秒」（用于估算耗时，例如「约 5 小时 27 分」）
    """
    seconds = int(round(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours} 小时 {minutes} 分" if compact else f"{hours} 小时 {minutes} 分 {secs} 秒"
    if minutes:
        return f"{minutes} 分" if compact and secs == 0 else f"{minutes} 分 {secs} 秒"
    return f"{secs} 秒"


def format_clock(seconds: float) -> str:
    """把秒数格式化成 ``mm:ss`` / ``h:mm:ss``（进度条用）。"""
    seconds = int(round(max(0.0, seconds)))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


@dataclass
class RunOutcome:
    """单场跑步的结果。"""

    slot: RunSlot
    ok: bool
    elapsed: float
    distance: float = 0.0
    error: str = ""


@dataclass
class RunReport:
    """一次批量执行的整体结果。"""

    outcomes: list[RunOutcome] = field(default_factory=list)

    @property
    def succeeded(self) -> list[RunOutcome]:
        return [item for item in self.outcomes if item.ok]

    @property
    def failed(self) -> list[RunOutcome]:
        return [item for item in self.outcomes if not item.ok]

    @property
    def total_elapsed(self) -> float:
        return sum(item.elapsed for item in self.outcomes)

    @property
    def total_distance(self) -> float:
        return sum(item.distance for item in self.outcomes if item.ok)


def _run_one(
    runtime,
    clock: EmulatorClock,
    slot: RunSlot,
    console: Console,
    distance: float,
) -> float:
    """执行单场跑步，返回实际跑动距离。"""
    logger = runtime.logger

    # 1) 模拟器若还在运行，先把时钟拨回真实时间（上一场的时间是假的）
    if clock.sync_to_host() is False:
        console.warn("模拟器时间没能恢复为当前时间，仍继续尝试")

    # 2) 用**真实时间**启动模拟器并打开交我办
    console.step("启动（或复用）模拟器、打开交我办，这一步通常要 20~60 秒")
    started = time.time()
    timer = runtime.start_timer()
    console.ok(f"交我办已就绪（用时 {format_clock(time.time() - started)}）")

    progress = console.progress("跑步中", distance, unit=" m")
    announced = {"done": False}

    def on_progress(done: float, total: float) -> None:
        progress.update(done)
        if done >= total and not announced["done"]:
            announced["done"] = True
            console.step("距离已达标，正在结束跑步并上传记录…")

    def restore_time_after_run() -> None:
        """长按结束之后立刻执行：把模拟器时间恢复成真实时间。

        结束动作一完成，客户端就会 POST 记录到 ``/api/running/result/upload``；
        模拟器时间还停在「过去的那一天」时，这个 HTTPS 请求会因为证书时间校验
        失败（``timestamp check failed``）而必然失败。
        """
        console.blank()
        console.step("跑步已结束，先把模拟器时间恢复成真实时间（否则上传会失败）")
        if clock.sync_to_host() is False:
            console.warn("恢复模拟器时间失败，这次上传可能失败")
        else:
            console.ok("模拟器时间已恢复")

    plan = RunPlan(timer, on_progress=on_progress, on_ended=restore_time_after_run)

    # 3) 真实时间下先把「开始跑步」按钮等出来（期间点掉权限弹窗）
    #    顺序很关键：先改时间会导致按钮再也不出现，详见 RunPlan.prepare 的说明
    console.step("进入跑步页、点掉权限弹窗，等「开始跑步」按钮出现")
    started = time.time()
    try:
        plan.prepare()
    except BaseException:
        progress.abort()
        raise
    console.ok(f"「开始跑步」按钮已就绪（用时 {format_clock(time.time() - started)}）")

    # 4) 把模拟器时间改成这一场的日期
    console.step(f"把模拟器时间改成 {slot.moment:%Y-%m-%d %H:%M}")
    started = time.time()
    status = clock.set_datetime(slot.moment)
    if status is False:
        progress.abort()
        raise ClockError(f"设置 {slot.label()} 失败")
    if status is None:
        console.warn("无法确认模拟器时间是否设置成功，继续本场")
    else:
        console.ok(
            f"模拟器时间 → {slot.moment:%Y-%m-%d %H:%M}（用时 {format_clock(time.time() - started)}）"
        )

    # 5) 点开始 -> 跑 -> 结束（结束时会先恢复真实时间再上传）
    console.step("点击「开始跑步」并等待进入跑步界面")
    try:
        plan.start_run()
    except BaseException:
        progress.abort()
        raise
    progress.close("完成")

    if plan.upload_ok is True:
        console.ok("跑步记录已上传到学校系统")
    elif plan.upload_ok is False:
        console.warn(
            "上传失败：请打开交我办 → 智慧体育 → 运动健康 → 跑步记录，手动补传这一条"
        )
    else:
        console.warn("没能确认上传结果；如果记录列表里没有这一场，请手动补传")

    return plan.distance


def execute(
    runtime,
    settings,
    slots: list[RunSlot],
    state: RunState,
    console: Console,
    *,
    continue_on_error: bool = False,
) -> RunReport:
    """按顺序执行所有场次。"""
    logger = runtime.logger
    report = RunReport()
    total = len(slots)
    if total == 0:
        return report

    try:
        distance = load_plan_summary(settings.plan_root, settings.plan).distance
    except Exception:  # noqa: BLE001 - 摘要只用于显示
        distance = 0.0

    windows = WindowsController(settings.raw["emulator"], logger)
    clock = EmulatorClock(windows, logger)
    started_all = time.time()

    for index, slot in enumerate(slots, 1):
        console.heading(index, total, slot.label())
        began = time.time()
        try:
            ran = _run_one(runtime, clock, slot, console, distance)
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001 - 单场失败不该直接毁掉整轮
            elapsed = time.time() - began
            logger.exception(f"第 {index}/{total} 场失败：{exc}")
            print_error(console, exc, log_path=runtime.log_dir / "console.log")
            report.outcomes.append(RunOutcome(slot, False, elapsed, error=str(exc)))
            if not continue_on_error:
                console.blank()
                console.warn("已停止后续场次（加 --continue-on-error 可忽略单场失败继续）")
                break
        else:
            elapsed = time.time() - began
            state.mark_completed(slot)
            state.save()
            report.outcomes.append(RunOutcome(slot, True, elapsed, distance=ran))
            console.ok(f"本场完成，用时 {format_clock(elapsed)}，进度已保存")
            _print_overall(console, report, index, total, time.time() - started_all)
            continue

        _print_overall(console, report, index, total, time.time() - started_all, failed=True)

    return report


def _print_overall(
    console: Console,
    report: RunReport,
    index: int,
    total: int,
    elapsed: float,
    *,
    failed: bool = False,
) -> None:
    """打印整轮进度小结（一行）。"""
    done = len(report.outcomes)
    finished = len(report.succeeded)
    parts = [f"{done}/{total} 场", f"成功 {finished}"]
    if report.failed:
        parts.append(f"失败 {len(report.failed)}")
    if report.total_distance:
        parts.append(f"累计 {report.total_distance / 1000:.1f} km")
    parts.append(f"已用 {format_clock(elapsed)}")

    remaining = total - done
    if remaining > 0 and finished:
        average = report.total_elapsed / done
        parts.append(f"预计还需 {format_duration(average * remaining, compact=True)}")

    prefix = "✗" if failed else "▸"
    console.note(f"{prefix} 总进度：{' · '.join(parts)}")


__all__ = ["RunOutcome", "RunReport", "execute", "format_duration", "format_clock"]

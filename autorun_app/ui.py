"""控制台界面：进度条、分步提示、中文错误说明。

设计原则：

* **控制台只放人看的东西**：步骤提示、进度条、结论；详细日志（含堆栈）写进
  ``log/<时间戳>/console.log``，需要排查时再去看；
* 没有终端（输出被重定向 / 被别的程序调用）时自动退化为「按里程碑打印」，
  不会吐出一堆 ``\\r`` 控制字符；
* 颜色只是锦上添花：Windows 上尝试打开 VT 处理，失败就纯文本。
"""

from __future__ import annotations

import os
import sys
import time

BAR_WIDTH = 24
LINE_PADDING = 90

# ANSI
RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
RED = "\x1b[31m"
GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
BLUE = "\x1b[36m"
GREY = "\x1b[90m"


def _enable_ansi(stream) -> bool:
    """在 Windows 控制台上打开 ANSI 转义支持。"""
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11 if stream is sys.stdout else -12)
        if handle in (0, -1):
            return False
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)):
            return False
        # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        return bool(kernel32.SetConsoleMode(ctypes.c_void_p(handle), mode.value | 0x0004))
    except Exception:  # noqa: BLE001 - 老系统 / 特殊终端
        return False


class Console:
    """人类可读的控制台输出。"""

    def __init__(self, stream=None, color: bool | None = None):
        self.stream = stream or sys.stdout
        try:
            self.tty = bool(self.stream.isatty())
        except Exception:  # noqa: BLE001
            self.tty = False
        if color is False or os.environ.get("NO_COLOR"):
            self.ansi = False
        else:
            self.ansi = self.tty and _enable_ansi(self.stream)

    # ---------------------------------------------------------------- 底层

    def write(self, text: str = "", end: str = "\n") -> None:
        self.stream.write(text + end)
        self.stream.flush()

    def paint(self, text: str, code: str) -> str:
        return f"{code}{text}{RESET}" if self.ansi else text

    # ---------------------------------------------------------------- 结构

    def banner(self, title: str, subtitle: str | None = None) -> None:
        self.write()
        self.write(self.paint(f" ╭─ {title}", BOLD))
        if subtitle:
            self.write(self.paint(f" │  {subtitle}", DIM))
        self.write(self.paint(" ╰" + "─" * 58, GREY))

    def rule(self, text: str = "") -> None:
        if text:
            self.write(self.paint(f"── {text} " + "─" * max(4, 50 - len(text)), GREY))
        else:
            self.write(self.paint("─" * 62, GREY))

    # ---------------------------------------------------------------- 行

    def step(self, text: str) -> None:
        """普通步骤（进行中）。"""
        self.write(f"   {self.paint('·', BLUE)} {text}")

    def ok(self, text: str) -> None:
        """完成的步骤。"""
        self.write(f"   {self.paint('✓', GREEN)} {text}")

    def warn(self, text: str) -> None:
        self.write(f"   {self.paint('!', YELLOW)} {text}")

    def fail(self, text: str) -> None:
        self.write(f"   {self.paint('✗', RED)} {text}")

    def note(self, text: str) -> None:
        self.write(f"   {self.paint(text, GREY)}")

    def blank(self) -> None:
        self.write()

    def heading(self, index: int, total: int, title: str) -> None:
        self.write()
        self.write(
            self.paint(f" 【第 {index}/{total} 场】", BOLD) + " " + self.paint(title, BOLD)
        )

    # ---------------------------------------------------------------- 进度条

    def progress(self, label: str, total: float, *, unit: str = "", width: int = BAR_WIDTH) -> "Progress":
        return Progress(self, label, total, unit=unit, width=width)


class Progress:
    """单行进度条。

    * 有终端时原地刷新（``\\r``）；
    * 没有终端时每 10% 打印一行，保证日志可读。
    """

    def __init__(self, console: Console, label: str, total: float, *, unit: str = "", width: int = BAR_WIDTH):
        self.console = console
        self.label = label
        self.total = max(float(total), 1e-9)
        self.unit = unit
        self.width = width
        self.done = 0.0
        self.started = time.time()
        self.live = console.tty
        self._next_milestone = 0
        self._last_render = 0.0
        self._closed = False

    # ---------------------------------------------------------------- 渲染

    def _bar(self, fraction: float) -> str:
        filled = int(round(fraction * self.width))
        filled = max(0, min(self.width, filled))
        return "█" * filled + "░" * (self.width - filled)

    def _line(self, suffix: str, elapsed: str) -> str:
        fraction = min(1.0, self.done / self.total)
        bar = self._bar(fraction)
        done = f"{self.done:.0f}/{self.total:.0f}{self.unit}"
        parts = [f"   {self.label}", bar, f"{fraction * 100:3.0f}%", done]
        if elapsed:
            parts.append(elapsed)
        if suffix:
            parts.append(suffix)
        text = "  ".join(parts)
        return text

    @staticmethod
    def _elapsed_text(seconds: float) -> str:
        seconds = int(seconds)
        if seconds < 60:
            return f"{seconds}s"
        minutes, secs = divmod(seconds, 60)
        if minutes < 60:
            return f"{minutes}:{secs:02d}"
        hours, minutes = divmod(minutes, 60)
        return f"{hours}:{minutes:02d}:{secs:02d}"

    # ---------------------------------------------------------------- 更新

    def update(self, done: float, suffix: str = "") -> None:
        self.done = float(done)
        if not self.live:
            if self.done <= 0:
                return
            percent = int(self.done / self.total * 100)
            if percent >= self._next_milestone:
                self.console.write(self._line(suffix, self._elapsed_text(time.time() - self.started)))
                self._next_milestone = (percent // 10 + 1) * 10
            return

        now = time.time()
        if now - self._last_render < 0.15 and self.done < self.total:
            return
        self._last_render = now
        line = self._line(suffix, self._elapsed_text(now - self.started))
        self._render_live(line)

    def _render_live(self, line: str) -> None:
        stream = self.console.stream
        if self.console.ansi:
            stream.write("\r" + line + "\x1b[K")
        else:
            stream.write("\r" + line + " " * max(0, LINE_PADDING - len(line)))
        stream.flush()

    def close(self, suffix: str = "") -> None:
        if self._closed:
            return
        self._closed = True
        self.done = self.total
        line = self._line(suffix or "完成", self._elapsed_text(time.time() - self.started))
        if self.live:
            self._render_live(line)
            self.console.write()
        else:
            self.console.write(line)

    def abort(self, suffix: str = "已中断") -> None:
        """异常结束时收尾：保留当前进度，不假装完成。"""
        if self._closed:
            return
        self._closed = True
        line = self._line(suffix, self._elapsed_text(time.time() - self.started))
        if self.live:
            self._render_live(line)
            self.console.write()
        else:
            self.console.write(line)

    def __enter__(self) -> "Progress":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


__all__ = ["Console", "Progress", "BAR_WIDTH"]

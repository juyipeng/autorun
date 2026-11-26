"""控制器层。"""

from __future__ import annotations

__all__ = ["AndroidController", "Emulator", "Timer", "WindowsController"]


def __getattr__(name):
    # 延迟导入，避免仅使用其中一部分时把 airtest / opencv 全拉起来
    if name == "AndroidController":
        from .android_controller import AndroidController

        return AndroidController
    if name == "Emulator":
        from .emulator import Emulator

        return Emulator
    if name == "Timer":
        from .run_timer import Timer

        return Timer
    if name == "WindowsController":
        from .windows_controller import WindowsController

        return WindowsController
    raise AttributeError(name)

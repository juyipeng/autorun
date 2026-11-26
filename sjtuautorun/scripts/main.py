"""对外入口（兼容原版 ``sjtuautorun.scripts.main`` 的用法）。

原版这里的 ``start_script()`` 会：

#. 联网检查 PyPI 上是否有新版本，**并且可能在运行时执行 pip 升级然后 sys.exit**；
#. 把日志目录相对 *包目录* 解析，于是日志被写进 site-packages；
#. 每次调用都新建一个日志目录。

本版本：不联网检查更新；日志写入项目目录；一次运行只建一个日志目录
（见 :class:`sjtuautorun.runtime.Runtime`）。
"""

from __future__ import annotations

from ..runtime import Runtime

__all__ = [
    "initialize_logger_and_config",
    "start_script",
    "start_script_emulator",
]


def initialize_logger_and_config(settings_path=None, base_dir=None):
    """读取配置并初始化日志。

    Returns:
        ``(config, logger)``，其中 ``config`` 是 ``SimpleNamespace``
    """
    runtime = Runtime.from_settings(settings_path, base_dir)
    return runtime.config, runtime.logger


def start_script(settings_path=None, base_dir=None):
    """启动脚本，返回一个 :class:`~sjtuautorun.controller.run_timer.Timer`。

    模拟器未运行会先启动；交我办未运行会先启动；不在前台会切到前台。
    """
    return Runtime.from_settings(settings_path, base_dir).start_timer()


def start_script_emulator(settings_path=None, base_dir=None):
    """只连接模拟器，返回 :class:`~sjtuautorun.controller.emulator.Emulator`。"""
    return Runtime.from_settings(settings_path, base_dir).start_emulator()

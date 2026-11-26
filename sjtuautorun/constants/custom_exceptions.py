"""自定义异常。

原版这些异常继承自 ``BaseException``，导致 ``except Exception`` 无法捕获，
主程序的错误处理、日志、重试全部失效（脚本会直接带着 traceback 退出）。
这里统一改为继承 ``Exception``。
"""

from __future__ import annotations


class SjtuAutorunError(Exception):
    """本项目的所有自定义异常的基类。"""


class ConfigError(SjtuAutorunError):
    """配置错误（路径、字段缺失或非法）。"""


class DeviceError(SjtuAutorunError):
    """模拟器 / 设备连接、启动相关的错误。"""


class NetworkErr(SjtuAutorunError):
    """网络异常。"""


class ImageNotFoundErr(SjtuAutorunError):
    """在超时时间内没有找到目标图像。"""


class AppStartError(SjtuAutorunError):
    """没能把交我办带到「去跑步」入口。"""


class RunStartError(SjtuAutorunError):
    """点击「开始跑步」后没有进入跑步状态。"""


class ClockError(SjtuAutorunError):
    """无法修改模拟器系统时间。"""


class CriticalErr(SjtuAutorunError):
    """严重错误：无法继续执行（连接失败、界面流程死循环等）。"""


__all__ = [
    "SjtuAutorunError",
    "ConfigError",
    "DeviceError",
    "NetworkErr",
    "ImageNotFoundErr",
    "AppStartError",
    "RunStartError",
    "ClockError",
    "CriticalErr",
]

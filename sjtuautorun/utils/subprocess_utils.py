"""子进程执行的统一封装。

原版到处是 ``os.popen(cmd_string)``：路径含空格会失效、会弹出控制台窗口、
无法设置超时、错误也无法捕获。这里统一成一个函数。
"""

from __future__ import annotations

import os
import subprocess

_CREATE_NO_WINDOW = 0x08000000


def creation_flags() -> int:
    """在 Windows 上让子进程不弹出控制台窗口。"""
    return _CREATE_NO_WINDOW if os.name == "nt" else 0


def run_command(cmd: list[str], timeout: float = 60) -> str:
    """执行命令并返回 ``stdout + stderr``（不因为返回码非 0 而抛异常）。

    Args:
        cmd: 参数列表（不要自己加引号）
        timeout: 超时时间（秒）

    Raises:
        FileNotFoundError: 可执行文件不存在
        TimeoutError: 超时
    """
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creation_flags(),
        )
    except FileNotFoundError:
        raise
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"命令超时({timeout}s): {' '.join(cmd)}") from exc
    return (completed.stdout or "") + (completed.stderr or "")


__all__ = ["run_command", "creation_flags"]

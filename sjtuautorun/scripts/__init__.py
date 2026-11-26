"""脚本层。"""

from __future__ import annotations

__all__ = ["start_script", "start_script_emulator", "initialize_logger_and_config"]


def __getattr__(name):
    from . import main as _main

    try:
        return getattr(_main, name)
    except AttributeError:
        raise AttributeError(name) from None

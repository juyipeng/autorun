"""运行时容器：把「一份配置 + 一个日志器」绑定起来。

原版每次调用 ``start_script()`` 都会重新读配置并新建一个日志目录，
于是在 main.py 的循环里会产生 N 个互不相干的日志文件夹。这里把
「读配置 + 建日志目录」收敛为 ``Runtime``，一次运行只建一个日志目录。
"""

from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace

from .config import load_settings
from .utils.new_logger import Logger, clean_old_logs


class Runtime:
    """一次程序运行期间共享的配置与日志。"""

    def __init__(self, config: dict, session_name: str | None = None):
        self.config_dict = dict(config)
        self.logger = self._create_logger(session_name)
        self.config_dict["log_dir"] = str(self.log_dir)
        self.config = SimpleNamespace(**self.config_dict)
        self.logger.save_config(self.config)

    # ------------------------------------------------------------------ 构造

    @classmethod
    def from_settings(cls, settings_path=None, base_dir=None, session_name: str | None = None) -> "Runtime":
        return cls(load_settings(settings_path, base_dir), session_name=session_name)

    def _create_logger(self, session_name: str | None) -> Logger:
        log_root = Path(self.config_dict.get("LOG_PATH") or "log")
        log_root.mkdir(parents=True, exist_ok=True)
        removed = clean_old_logs(log_root)

        stamp = session_name or datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.log_dir = log_root / stamp
        suffix = 1
        while self.log_dir.exists():
            suffix += 1
            self.log_dir = log_root / f"{stamp}_{suffix}"
        self.log_dir.mkdir(parents=True, exist_ok=True)

        logger = Logger(self.log_dir, self.config_dict.get("log_level", "INFO"))
        for name in removed:
            logger.info(f"已清理过期日志: {name}")
        logger.info(f"日志目录: {self.log_dir}")
        return logger

    # ------------------------------------------------------------------ 设备

    def start_timer(self):
        """连接模拟器并把交我办带到「去跑步」入口，返回 ``Timer``。"""
        from .controller.run_timer import Timer

        return Timer(self.config, self.logger)

    def start_emulator(self):
        """只连接模拟器，不做交我办相关的操作，返回 ``Emulator``。"""
        from .controller.emulator import Emulator

        return Emulator(self.config, self.logger)

    def close(self) -> None:
        """关闭日志文件句柄。"""
        self.logger.close()


__all__ = ["Runtime"]

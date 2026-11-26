"""日志封装。

相对原版的改动：

* 构造参数由 ``config`` 字典改为显式的 ``log_dir`` / ``level``，职责更清晰；
* ``debug(*args)`` 不再把参数打印成元组（原版 ``logger.debug(x, y)`` 会输出
  ``(1.2, 3.4)`` 这种带括号和引号的字符串）；
* 控制台 handler 使用 ``errors="replace"``，避免在 GBK 控制台下因为 emoji /
  生僻字触发 ``UnicodeEncodeError`` 直接崩溃；
* 新增 ``exception()``，用于在 ``except`` 中同时打印堆栈。
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

DEFAULT_FORMAT = "[%(levelname)s %(asctime)s] %(message)s"
DEFAULT_DATE_FORMAT = "%H:%M:%S"


class Logger:
    """把过程日志写进 ``<log_dir>/console.log``。

    默认**不再往控制台打印**：控制台交给 ``autorun_app.ui`` 输出人看的进度，
    详细日志（含堆栈）留在文件里，排查时再翻。
    """

    def __init__(self, log_dir, level: str = "INFO", *, console: bool = False):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_level = str(level or "INFO").upper()
        self.log_file_path = self.log_dir / "console.log"
        self.console_enabled = console
        self._quiet_third_party_loggers()
        self.console_logger = self._get_logger(self.log_level)

    @staticmethod
    def _quiet_third_party_loggers() -> None:
        """压掉 airtest 自己的 DEBUG 输出。

        airtest 每次模板匹配都会 ``G.LOGGING.debug(...)``，一次跑步会产生几十万行，
        既刷屏又拖慢识别（原版只在自己日志里混着这些行）。
        """
        for name in ("airtest", "airtest.core.api", "airtest.aircv"):
            logging.getLogger(name).setLevel(logging.ERROR)

    # ---------------- 生命周期 ----------------

    def close(self) -> None:
        """关闭并移除所有 handler（释放日志文件句柄）。"""
        for handler in list(self.console_logger.handlers):
            try:
                handler.flush()
                handler.close()
            except Exception:  # noqa: BLE001
                pass
            self.console_logger.removeHandler(handler)

    # ---------------- 分级输出 ----------------

    def debug(self, *args):
        self.console_logger.debug(" ".join(str(a) for a in args))

    def info(self, message):
        self.console_logger.info(str(message))

    def warning(self, message):
        self.console_logger.warning("===================WARNING===================")
        self.console_logger.warning(str(message))
        self.console_logger.warning("====================END====================")

    def error(self, message):
        self.console_logger.error("===================ERROR===================")
        self.console_logger.error(str(message))
        self.console_logger.error("====================END====================")

    def exception(self, message):
        self.console_logger.exception(str(message))

    # ---------------- 其它 ----------------

    def set_level(self, level: str) -> None:
        self.log_level = str(level).upper()
        self.console_logger.setLevel(self.log_level)

    def save_config(self, config) -> str:
        """把运行时配置写入 ``config.json``，便于事后复盘。"""
        data = vars(config) if hasattr(config, "__dict__") else dict(config)
        config_str = json.dumps(data, ensure_ascii=False, indent=4, sort_keys=True, default=str)
        path = self.log_dir / "config.json"
        with path.open("w", encoding="utf-8") as f:
            f.write(config_str)
        return config_str

    def log_image(self, image, name, ignore_existed_image: bool = False, **kwargs) -> None:
        """保存一张截图到日志目录。"""
        from .io import save_image

        if not str(name).lower().endswith(".png"):
            name = f"{name}.png"
        save_image(
            path=self.log_dir / name,
            image=image,
            ignore_existed_image=ignore_existed_image,
            **kwargs,
        )

    def _get_logger(self, log_level: str = "INFO") -> logging.Logger:
        logger = logging.getLogger("sjtuautorun")
        logger.propagate = False
        logger.handlers = []
        logger.setLevel(log_level)

        formatter = logging.Formatter(DEFAULT_FORMAT, DEFAULT_DATE_FORMAT)

        if self.console_enabled:
            stream = logging.StreamHandler(sys.stderr)
            stream.setFormatter(formatter)
            # 控制台编码无法表示某些字符时用 '?' 代替，而不是抛异常中断脚本
            try:
                if hasattr(stream.stream, "reconfigure"):
                    stream.stream.reconfigure(errors="replace")
            except Exception:  # noqa: BLE001 - 控制台不支持就算了
                pass
            logger.addHandler(stream)

        file_handler = logging.FileHandler(str(self.log_file_path), encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

        return logger


def clean_old_logs(log_root, keep_days: int = 30) -> list[str]:
    """删除 ``log_root`` 下超过 ``keep_days`` 天的日志目录。

    目录名格式为 ``%Y-%m-%d_%H-%M-%S``，其它命名的目录会被忽略。

    Returns:
        被删除的目录名列表
    """
    import datetime
    import shutil

    log_root = Path(log_root)
    if not log_root.is_dir():
        return []

    threshold = datetime.datetime.now() - datetime.timedelta(days=keep_days)
    deleted: list[str] = []
    for entry in log_root.iterdir():
        if not entry.is_dir():
            continue
        try:
            stamp = datetime.datetime.strptime(entry.name, "%Y-%m-%d_%H-%M-%S")
        except ValueError:
            continue
        if stamp >= threshold:
            continue
        try:
            shutil.rmtree(entry)
            deleted.append(entry.name)
        except OSError:
            pass
    return deleted


__all__ = ["Logger", "clean_old_logs", "DEFAULT_FORMAT"]
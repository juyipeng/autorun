"""Windows 侧控制：雷电命令行 ``ldconsole`` 与网络检查。

原版问题（均已修复）：

* 全部用 ``os.popen`` + 字符串拼接，安装路径含空格时直接失效
  （原代码里还留着 ``TODO: 修复模拟器路径有空格的问题``）；
* ``is_android_online()`` 拿原始输出直接和 ``"running"`` 比较，而实际输出
  带换行符，于是 **永远** 判定为未运行，每次都会白重启一次模拟器；
* ``check_network()`` 用 ``os.system("ping ...")``，会弹出黑色控制台窗口。
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path

from ..constants.custom_exceptions import ConfigError, DeviceError
from ..config import EMULATOR_CONSOLE_EXE, get_emulator_install_dir
from ..utils.subprocess_utils import creation_flags, run_command

#: 目标分辨率（与图像模板的录制分辨率一致）
TARGET_RESOLUTION = (1080, 1920)
RESOLUTION_ARG = "1080,1920,480"  # 宽,高,dpi

#: 首选采集/触控方式。
#: LDPlayer 9 上 airtest 自带的 minicap / minitouch 装不上（``mv: bad ... Invalid
#: argument``），默认会用 5 秒去失败并刷一堆错误日志；改名 javacap + adbtouch
#: 既快又稳（截图约 0.15 s，本项目点击走 ``input tap``，不需要 minitouch）。
CAP_TOUCH_QUERY = "cap_method=javacap&touch_method=adb"


def check_network(host: str = "www.sjtu.edu.cn", timeout_ms: int = 3000) -> bool:
    """检查网络是否可达（不弹窗）。"""
    cmd = ["ping", "-n", "1", "-w", str(timeout_ms), host]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout_ms / 1000 + 5,
            creationflags=creation_flags(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


class WindowsController:
    """封装雷电模拟器命令行，负责启动 / 关闭 / 连接安卓设备。"""

    def __init__(self, config, logger):
        self.logger = logger
        self.config = config or {}

        install_dir = str(self.config.get("emulator_dir") or "").strip()
        if not install_dir:
            found = get_emulator_install_dir()
            if found is None:
                raise ConfigError(
                    "未配置雷电模拟器路径。请在 settings.yaml 的 "
                    "emulator.emulator_dir 中填写安装目录"
                )
            install_dir = str(found)
        self.install_dir = Path(install_dir)
        self.console_exe = self.install_dir / EMULATOR_CONSOLE_EXE

        self.emulator_index = int(self.config.get("emulator_index", 0) or 0)
        # 雷电实例 i 的 adb 端口为 5555 + 2i，设备名一般为 emulator-(5554 + 2i)
        self.adb_port = 5555 + 2 * self.emulator_index
        self.serial = str(self.config.get("serial") or "").strip() or f"emulator-{5554 + 2 * self.emulator_index}"

    # ------------------------------------------------------------------ 底层

    def _run(self, cmd: list[str], timeout: float = 60) -> str:
        """执行命令并返回 stdout+stderr（不抛异常，由调用方解析）。"""
        self.logger.debug("执行:", " ".join(cmd))
        try:
            output = run_command(cmd, timeout=timeout)
        except FileNotFoundError as exc:
            raise ConfigError(f"命令不存在: {cmd[0]}") from exc
        except TimeoutError as exc:
            raise DeviceError(str(exc)) from exc
        if output.strip():
            self.logger.debug("输出:", output.strip())
        return output

    def ldconsole(self, command: str, args=None, *, global_command: bool = False, timeout: float = 60) -> str:
        """调用 ``ldconsole.exe``。

        Args:
            command: 子命令，例如 ``launch`` / ``quit`` / ``isrunning``
            args: 追加参数列表
            global_command: 全局命令（不带 ``--index``），例如 ``quitall``
            timeout: 超时时间（秒）
        """
        if not self.console_exe.is_file():
            raise ConfigError(f"找不到 {EMULATOR_CONSOLE_EXE}: {self.console_exe}")

        cmd = [str(self.console_exe), command]
        if not global_command:
            cmd += ["--index", str(self.emulator_index)]
        if args:
            cmd += [str(arg) for arg in args]
        return self._run(cmd, timeout=timeout)

    # ------------------------------------------------------------------ 状态

    def is_android_online(self) -> bool:
        """判断当前实例是否已启动完成。"""
        raw = self.ldconsole("isrunning", timeout=30)
        lines = [line.strip().lower() for line in raw.splitlines() if line.strip()]
        online = any(line in ("running", "true") for line in lines)
        self.logger.debug(f"模拟器状态: {lines!r} -> {'运行中' if online else '未运行'}")
        return online

    def wait_network(self, timeout: float = 600, interval: float = 10) -> bool:
        """等待网络恢复。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if check_network():
                return True
            time.sleep(interval)
        return False

    # ------------------------------------------------------------------ 启停

    def kill_android(self, timeout: float = 60) -> bool:
        """关闭当前实例，并等待其真正退出。"""
        self.logger.info("正在关闭模拟器...")
        self.ldconsole("quit", timeout=30)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.is_android_online():
                time.sleep(2)
                return True
            time.sleep(2)
        self.logger.warning("模拟器关闭超时，将继续执行")
        return False

    def start_android(self, timeout: float = 180) -> None:
        """按目标分辨率启动当前实例，并等待其启动完成。"""
        self.logger.info(f"正在启动模拟器（分辨率 {RESOLUTION_ARG}）...")
        # 先改分辨率再启动，避免启动后还要重启一次
        self.ldconsole("modify", ["--resolution", RESOLUTION_ARG], timeout=60)
        self.ldconsole("launch", timeout=60)

        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.is_android_online():
                self.logger.info("模拟器已启动")
                return
            time.sleep(2)
        raise DeviceError(f"模拟器启动超时（{timeout:.0f}s）")

    def restart_android(self, timeout: float = 180) -> None:
        """重启模拟器。"""
        self.kill_android()
        self.start_android(timeout=timeout)

    # ------------------------------------------------------------------ 连接

    def connect_android(self, timeout: float = 90):
        """连接安卓设备，返回 airtest 的 ``Android`` 实例。

        依次尝试「设备名 + javacap」「adb 端口 + javacap」「设备名 + 默认参数」
        「adb 端口 + 默认参数」，每个组合有独立的等待时间。

        Raises:
            DeviceError: 连接失败
        """
        from airtest.core.api import connect_device

        if not self.is_android_online():
            self.logger.info("模拟器未运行，尝试启动")
            self.start_android()
            time.sleep(5)

        logging.getLogger("airtest").setLevel(logging.ERROR)

        candidates: list[str] = []
        for candidate in (self.serial, f"127.0.0.1:{self.adb_port}"):
            if candidate and candidate not in candidates:
                candidates.append(candidate)

        attempts = [(candidate, query) for query in (CAP_TOUCH_QUERY, "") for candidate in candidates]
        per_attempt = max(12.0, timeout / len(attempts))
        last_error: Exception | None = None
        tried: list[str] = []

        for index, (candidate, query) in enumerate(attempts):
            if index and candidate != attempts[0][0]:
                # 主设备名不可用时，尝试先让 adb 连上实例端口
                self._ensure_adb_connection()
            uri = f"ANDROID:///{candidate}" + (f"?{query}" if query else "")
            tried.append(uri)
            deadline = time.time() + per_attempt
            while time.time() < deadline:
                try:
                    dev = connect_device(uri)
                except Exception as exc:  # noqa: BLE001 - airtest 会抛各种异常
                    last_error = exc
                    self.logger.debug(f"连接 {uri} 失败: {exc}")
                    time.sleep(1)
                    continue
                self.serial = candidate
                self.logger.info(f"安卓设备已连接: {candidate}")
                self._wait_boot(dev)
                return dev

        raise DeviceError(
            f"连接模拟器失败（已尝试 {len(tried)} 种方式）: {last_error}"
        )

    def _wait_boot(self, dev, timeout: float = 120) -> bool:
        """等待 Android 系统真正启动完成。

        adb 能连上并不代表桌面已经就绪；原版用固定 ``sleep(15)`` 硬等，
        冷启动慢的时候会误判失败。这里改为轮询 ``sys.boot_completed``。
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = (dev.shell("getprop sys.boot_completed") or "").strip()
            except Exception as exc:  # noqa: BLE001 - 启动过程中 adb 可能短暂不可用
                self.logger.debug(f"查询启动状态失败: {exc}")
                value = ""
            if value == "1":
                self.logger.info("Android 已启动完成")
                return True
            time.sleep(2)
        self.logger.warning("等待 Android 启动完成超时，继续尝试操作")
        return False

    def _ensure_adb_connection(self) -> None:
        """尝试让 adb 连上当前实例的端口（仅作为兜底手段）。"""
        try:
            output = self.ldconsole("adb", ["--command", f"connect 127.0.0.1:{self.adb_port}"], timeout=30)
        except Exception as exc:  # noqa: BLE001 - 兜底失败不影响主流程
            self.logger.debug(f"adb connect 失败: {exc}")
            return
        self.logger.debug(f"adb connect 输出: {(output or '').strip()!r}")


__all__ = [
    "WindowsController",
    "check_network",
    "RESOLUTION_ARG",
    "TARGET_RESOLUTION",
]

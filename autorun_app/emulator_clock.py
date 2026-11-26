"""修改模拟器系统时间。

原版 ``settime.py`` 的问题：

* 50 行被注释掉的死代码；
* 用 ``os.popen`` 拼字符串，路径含空格就废；
* 设置完不校验，静默失败时用户会白跑 15 分钟才发现记录落在错误的周；
* 时间格式藏在 f-string 里，没有说明。

这里保留原版验证过的命令形式（``ldconsole adb --command "shell su -c 'date ...'"``），
但补上校验与降级尝试，并明确返回值语义。
"""

from __future__ import annotations

import datetime
import re

from sjtuautorun.constants.custom_exceptions import DeviceError

#: 校验时允许的偏差（秒）：设置过程本身要耗时
TIME_TOLERANCE_SECONDS = 180

_DATE_OUTPUT = re.compile(r"(\d{14})")


class EmulatorClock:
    """通过 ``ldconsole adb`` 读写模拟器的系统时间。"""

    def __init__(self, windows, logger):
        self.windows = windows
        self.logger = logger

    # ------------------------------------------------------------------ 底层

    def _shell(self, command: str, timeout: float = 60) -> str:
        """在模拟器内执行 shell 命令。"""
        try:
            return self.windows.ldconsole("adb", ["--command", f"shell {command}"], timeout=timeout)
        except DeviceError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DeviceError(f"执行模拟器命令失败: {command}: {exc}") from exc

    # ------------------------------------------------------------------ 查询

    def is_online(self) -> bool:
        """模拟器是否已启动。"""
        return self.windows.is_android_online()

    def get_datetime(self) -> datetime.datetime | None:
        """读取模拟器当前时间；读取失败返回 None。"""
        raw = self._shell("date +%Y%m%d%H%M%S")
        match = _DATE_OUTPUT.search(raw or "")
        if not match:
            self.logger.debug(f"无法解析模拟器时间输出: {raw.strip()!r}")
            return None
        try:
            return datetime.datetime.strptime(match.group(1), "%Y%m%d%H%M%S")
        except ValueError:
            return None

    # ------------------------------------------------------------------ 设置

    @staticmethod
    def format_stamp(moment: datetime.datetime) -> str:
        """把时间格式化成 Android ``date`` 命令要求的 ``MMDDhhmmYY.ss``。

        Android(toybox) 的写法是 ``date MMDDhhmm[[CC]YY][.ss]``：月日时分年(两位).秒。
        """
        return moment.strftime("%m%d%H%M%y.%S")

    def set_datetime(self, moment: datetime.datetime) -> bool | None:
        """把模拟器时间设置为 ``moment``。

        Returns:
            ``True``  已设置并校验通过
            ``False`` 明确校验失败（时间不对）
            ``None``  命令已执行但无法校验（例如 ``date +...`` 输出被吞掉）
        """
        stamp = self.format_stamp(moment)
        # 依次尝试：su -c（原版验证过）/ su 0 / 直接执行（模拟器本身是 root 时）
        commands = (f"su -c 'date {stamp}'", f"su 0 date {stamp}", f"date {stamp}")

        for command in commands:
            try:
                output = self._shell(command)
            except DeviceError as exc:
                self.logger.debug(f"`{command}` 执行失败: {exc}")
                continue

            current = self.get_datetime()
            if current is None:
                self.logger.warning(
                    f"已执行 `{command}` 但无法读取模拟器时间，无法确认是否设置成功"
                    f"（输出: {(output or '').strip()!r}）"
                )
                return None

            delta = abs((current - moment).total_seconds())
            if delta <= TIME_TOLERANCE_SECONDS:
                self.logger.info(f"模拟器时间已设置为 {moment:%Y-%m-%d %H:%M:%S}")
                return True

            self.logger.debug(
                f"`{command}` 未生效：模拟器当前时间 {current:%Y-%m-%d %H:%M:%S}，"
                f"输出 {(output or '').strip()!r}"
            )

        self.logger.error(
            f"无法把模拟器时间设置为 {moment:%Y-%m-%d %H:%M:%S}，"
            "已尝试 su -c / su 0 / 直接执行三种方式"
        )
        return False

    def sync_to_host(self) -> bool | None:
        """把模拟器时间恢复成宿主机时间。

        模拟器一直运行时，上一轮设置过的「未来/过去」时间会残留下来，
        导致交我办读到错误的日期。每轮开始前调用一次。
        """
        if not self.is_online():
            self.logger.debug("模拟器未运行，跳过时间同步（启动时会使用真实时间）")
            return None
        return self.set_datetime(datetime.datetime.now())


__all__ = ["EmulatorClock", "TIME_TOLERANCE_SECONDS"]

"""程序运行记录器：在 ``Emulator`` 之上封装「打开交我办 -> 进入跑步页」的流程。

相对原版的改动：

* ``start()`` 由「递归调用 + 不递增计数」改为有界重试循环。原版在检测到
  更新弹窗时用 ``self.start(times)`` 递归，计数不增长，弹窗反复出现就会
  RecursionError；
* 原版在 ``wait_images`` 之后又单独查一次更新弹窗 / 搜索框，逻辑重复且
  容易在界面切换的瞬间误判，这里合并到一次循环里；
* ``confirm()`` 不再用下标回查模板，避免模板序号有空洞时点错位置。
"""

from __future__ import annotations

import time

from ..constants.custom_exceptions import AppStartError, ImageNotFoundErr
from ..constants.image_templates import IMG
from .emulator import Emulator

#: 交我办包名
APP_PACKAGE = "edu.sjtu.infoplus.taskcenter"
#: 首页搜索框中输入的内容
RUN_SEARCH_TEXT = "去跑步"


class Timer(Emulator):
    """交我办专用记录器。"""

    #: 最多重试次数
    MAX_START_ATTEMPTS = 3

    def __init__(self, config, logger):
        super().__init__(config, logger)
        self.app_name = APP_PACKAGE
        self.start()

    # ------------------------------------------------------------- 启动流程

    def start(self, max_attempts: int | None = None) -> None:
        """把交我办带到「去跑步」入口。

        Raises:
            AppStartError: 多次重试仍然失败
        """
        max_attempts = max_attempts or self.MAX_START_ATTEMPTS
        last_reason = "未知原因"

        for attempt in range(1, max_attempts + 1):
            self.logger.info(f"启动交我办（第 {attempt}/{max_attempts} 次尝试）")
            try:
                self._restart_app()
                ok, reason = self._open_run_entry(attempt)
            except Exception as exc:  # noqa: BLE001 - adb 抖动不该直接毁掉整场
                last_reason = f"{type(exc).__name__}: {exc}"
                self.logger.warning(f"启动过程出错：{last_reason}")
                continue

            if ok:
                self.logger.info("交我办已就绪")
                return
            last_reason = reason
            self.logger.warning(f"打开跑步入口失败：{reason}")

        raise AppStartError(f"打开交我办跑步入口失败（已尝试 {max_attempts} 次）：{last_reason}")

    def _restart_app(self) -> None:
        """强制重启交我办，回到干净首页。"""
        if self.Android.is_app_running(self.app_name):
            self.Android.shell(f"am force-stop {self.app_name}")
            self.Android.shell("input keyevent 3")
            time.sleep(self.config.DELAY)
        self.Android.start_app(self.app_name)

    def _open_run_entry(self, attempt: int) -> tuple[bool, str]:
        """等待首页 -> 搜索 -> 点击「去跑步」图标。"""
        timeout = 20 + 10 * attempt
        found = self.wait_images([IMG.start_image[1], IMG.update_image[1]], timeout=timeout)
        if found is None:
            return False, f"{timeout}s 内没有检测到交我办首页"

        if found == 1:
            # 更新弹窗：杀掉应用重来一次
            return False, "交我办提示更新"

        position = self.wait_image(IMG.start_image[1], timeout=5)
        if position is None:
            return False, "没有找到首页搜索框"
        self.Android.click(*position)

        self.text(RUN_SEARCH_TEXT)

        position = self.wait_image(IMG.start_image[2], timeout=8)
        if position is None:
            return False, "搜索「去跑步」后没有出现入口图标"
        self.Android.click(*position)
        time.sleep(self.config.DELAY)
        return True, ""

    # ------------------------------------------------------------- 弹窗确认

    def confirm(self, must_confirm: int = 0, delay: float = 0.5, confidence: float = 0.9, timeout: float = 0) -> bool:
        """等待并点击屏幕中央的各种确认按钮。

        Args:
            must_confirm: 为 1 时，超时未找到会抛 ``ImageNotFoundErr``
            delay: 点击后的延时（秒）
            confidence: 匹配置信度
            timeout: 等待时间（秒），``<=0`` 表示不等待

        Returns:
            是否点击成功
        """
        candidates = [template for template in IMG.confirm_image[1:] if template is not None]
        position = self.wait_images_position(candidates, confidence=confidence, timeout=timeout)
        if position is None:
            if must_confirm == 1:
                raise ImageNotFoundErr("没有找到需要确认的弹窗")
            return False
        self.Android.click(position[0], position[1], delay=delay)
        return True


__all__ = ["Timer", "APP_PACKAGE", "RUN_SEARCH_TEXT"]

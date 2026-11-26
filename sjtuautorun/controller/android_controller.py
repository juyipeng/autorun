"""安卓设备控制（对 airtest ``Android`` 的薄封装）。

相对原版的改动：

* 去掉了没用到的 ``times`` / ``enable_subprocess`` 参数（会启动线程但从不回收）；
* 截图增加少量重试，避免一次 adb 抖动就中断整场跑步；
* 应用是否运行的判断改为 ``pidof`` + ``ps`` 双保险（原版只认 ``"sjtu"`` 子串）；
* 坐标校验逻辑统一，错误信息更清楚。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import numpy as np
from airtest.core.android.android import Android

from ..utils.api_image import convert_position, relative_to_absolute

#: 逻辑坐标系的尺寸（所有点击/滑动坐标都以它为基准）
LOGICAL_SIZE = (960, 540)

#: 界面树文件放这里（uiautomator 需要可写路径）
_UI_DUMP_PATH = "/data/local/tmp/autorun_ui.xml"
_UI_DUMP_CMD = (
    f"uiautomator dump {_UI_DUMP_PATH} >/dev/null 2>&1; cat {_UI_DUMP_PATH}"
)

_NODE_RE = re.compile(r"<node\b[^>]*>")
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')


@dataclass(frozen=True)
class UiNode:
    """界面树里的一个节点（坐标是真实像素）。"""

    resource_id: str
    class_name: str
    text: str
    bounds: tuple[int, int, int, int]
    clickable: bool

    @property
    def short_id(self) -> str:
        """``edu.sjtu...:id/btnStart`` -> ``btnStart``"""
        return self.resource_id.rsplit("/", 1)[-1]

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.bounds
        return (left + right) // 2, (top + bottom) // 2

    @property
    def visible(self) -> bool:
        left, top, right, bottom = self.bounds
        return right > left and bottom > top


def parse_ui_nodes(xml: str | None) -> list[UiNode]:
    """从 ``uiautomator dump`` 的 XML 里解析出节点列表。

    用正则而不是 XML 解析器：界面树里偶尔有非法字符/未转义实体，
    ``xml.etree`` 会直接抛异常，而这里只关心 id / bounds / text。
    """
    if not xml:
        return []

    nodes: list[UiNode] = []
    for tag in _NODE_RE.findall(xml):
        attrs = dict(_ATTR_RE.findall(tag))
        bounds_match = re.match(
            r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", attrs.get("bounds", "")
        )
        if not bounds_match:
            continue
        left, top, right, bottom = (int(value) for value in bounds_match.groups())
        nodes.append(
            UiNode(
                resource_id=attrs.get("resource-id", ""),
                class_name=attrs.get("class", ""),
                text=attrs.get("text", ""),
                bounds=(left, top, right, bottom),
                clickable=attrs.get("clickable") == "true",
            )
        )
    return nodes


class AndroidController:
    """提供底层的点击 / 滑动 / 截图 / shell 能力。"""

    def __init__(self, config, logger, dev: Android):
        self.config = config
        self.logger = logger
        self.dev = dev
        # 由 Emulator 在首次截图后设置为真实分辨率 (width, height)
        self.resolution = (1080, 1920)

    # ------------------------------------------------------------------ 基础

    def snapshot(self, quality: int = 99, retries: int = 3) -> np.ndarray:
        """截取当前屏幕，返回 BGR 的 numpy 数组。"""
        last_error: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                image = self.dev.snapshot(quality=quality)
            except Exception as exc:  # noqa: BLE001 - adb 可能抛多种异常
                last_error = exc
                self.logger.warning(f"截图失败（第 {attempt}/{retries} 次）: {exc}")
                time.sleep(0.5)
                continue
            if image is None:
                last_error = RuntimeError("截图返回空")
                time.sleep(0.5)
                continue
            return image
        raise RuntimeError(f"连续 {retries} 次截图失败: {last_error}")

    def shell(self, cmd: str) -> str:
        """执行 adb shell 命令（命令返回非 0 时 airtest 会抛异常）。"""
        return self.dev.shell(cmd)

    def shell_try(self, cmd: str, default: str = "") -> str:
        """执行 shell 命令，失败时返回 ``default`` 而不抛异常。

        用途：**探测类**命令。``pidof`` 在进程不存在时返回 1、``grep`` 在没匹配
        时返回 1，airtest 会把非 0 返回码当成错误抛出 ``AdbShellError``
        （这就是「启动交我办失败」那次崩溃的直接原因）。
        """
        try:
            return self.shell(cmd) or default
        except Exception as exc:  # noqa: BLE001
            self.logger.debug(f"shell 命令未成功（忽略）: {cmd} -> {exc}")
            return default

    def text(self, content: str) -> None:
        """向当前焦点输入框输入文本。"""
        self.logger.debug(f"输入文本: {content}")
        self.dev.text(content)

    # ------------------------------------------------------------------ 应用

    def start_app(self, package_name: str) -> None:
        self.logger.debug(f"启动应用: {package_name}")
        self.dev.start_app(package_name)

    def stop_app(self, package_name: str) -> None:
        self.logger.debug(f"停止应用: {package_name}")
        self.shell(f"am force-stop {package_name}")

    def is_app_running(self, package_name: str) -> bool:
        """判断应用是否在运行。

        注意 ``|| true``：``pidof`` 在「未运行」时返回码是 1，不加这个后缀
        airtest 会直接抛 ``AdbShellError``。
        """
        pids = self.shell_try(f"pidof {package_name} || true")
        if any(token.isdigit() for token in pids.split()):
            return True
        processes = self.shell_try("ps")
        return package_name in processes or "sjtu" in processes

    def get_frontend_app(self) -> str:
        """获取前台窗口信息。"""
        return self.shell_try("dumpsys window | grep mCurrentFocus")

    # ------------------------------------------------------------------ 界面树

    def dump_ui(self) -> str:
        """导出当前界面的视图树 XML（失败返回空字符串）。"""
        return self.shell_try(_UI_DUMP_CMD)

    def ui_nodes(self) -> list[UiNode]:
        """当前界面的所有视图节点。

        比截图匹配可靠：不依赖渲染是否已刷新、也不怕按钮样式改版。
        缺点是慢（约 1 秒/次），所以只用在关键判断上。
        """
        return parse_ui_nodes(self.dump_ui())

    def find_node(self, id_suffix: str, nodes: list[UiNode] | None = None) -> UiNode | None:
        """按 resource-id 后缀查找节点，例如 ``btnStart``。"""
        if nodes is None:
            nodes = self.ui_nodes()
        for node in nodes:
            if node.resource_id and node.short_id == id_suffix and node.visible:
                return node
        return None

    def find_node_by_text(
        self, fragment: str, nodes: list[UiNode] | None = None
    ) -> UiNode | None:
        """按显示文字查找节点（忽略空格），例如「重新上传」。"""
        if nodes is None:
            nodes = self.ui_nodes()
        target = fragment.replace(" ", "")
        for node in nodes:
            text = (node.text or "").replace(" ", "")
            if text and target in text and node.visible:
                return node
        return None

    # ------------------------------------------------------------------ 手势

    @staticmethod
    def _check_logical(x, y) -> None:
        width, height = LOGICAL_SIZE
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError(f"坐标越界: ({x}, {y})，应满足 x∈[0,{width}), y∈[0,{height})")

    def _tap_pixel(self, x: int, y: int) -> None:
        self.shell(f"input tap {int(x)} {int(y)}")

    def click(self, x, y, delay: float = 0.5) -> None:
        """点击逻辑坐标 (x, y)（以 960x540 为基准）。"""
        self._check_logical(x, y)
        pixel_x, pixel_y = convert_position(x, y, self.resolution)
        if delay < 0:
            raise ValueError("arg 'delay' 不能为负数")
        if self.config.SHOW_ANDROID_INPUT:
            self.logger.debug(f"click: ({x}, {y}) -> ({pixel_x}, {pixel_y})")
        self._tap_pixel(pixel_x, pixel_y)
        time.sleep(delay * self.config.DELAY)

    def relative_click(self, x, y, delay: float = 0.5) -> None:
        """点击相对坐标 (dx, dy)（(-0.5,-0.5) 为左上角）。"""
        absolute_x, absolute_y = relative_to_absolute((x, y), self.resolution)
        if delay < 0:
            raise ValueError("arg 'delay' 不能为负数")
        if self.config.SHOW_ANDROID_INPUT:
            self.logger.debug(f"relative_click: ({x}, {y}) -> ({absolute_x}, {absolute_y})")
        self._tap_pixel(absolute_x, absolute_y)
        time.sleep(delay * self.config.DELAY)

    def swipe(self, x1, y1, x2, y2, duration: float = 0.5, delay: float = 0.5) -> None:
        """从 (x1,y1) 匀速滑动到 (x2,y2)。"""
        self._check_logical(x1, y1)
        self._check_logical(x2, y2)
        if delay < 0:
            raise ValueError("arg 'delay' 不能为负数")
        start_x, start_y = convert_position(x1, y1, self.resolution)
        end_x, end_y = convert_position(x2, y2, self.resolution)
        command = f"input swipe {start_x} {start_y} {end_x} {end_y} {int(duration * 1000)}"
        if self.config.SHOW_ANDROID_INPUT:
            self.logger.debug(command)
        self.shell(command)
        time.sleep(delay)

    def long_tap(self, x, y, duration: float = 1.5, delay: float = 0.5) -> None:
        """长按逻辑坐标 (x, y)。"""
        if duration <= 0.2:
            raise ValueError("长按时间过短，duration 应大于 0.2")
        self.swipe(x, y, x, y, duration=duration, delay=delay)


__all__ = ["AndroidController", "LOGICAL_SIZE", "UiNode", "parse_ui_nodes"]

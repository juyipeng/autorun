"""模拟器管理单元：安卓控制 + 图像识别 + 虚拟定位。

相对原版的改动：

* ``AndroidController`` 构造时不再截图，整个初始化只截一次屏；
* ``get_pixel`` 改用与 ``click`` 相同的 960x540 逻辑坐标系（原版另用了一套
  540x960 的坐标系，两者互相矛盾，而且会整屏缩放，取到的像素是错的）；
* 等待 / 点击类接口的失败返回值统一为 ``None``（原版 ``wait_image`` 超时返回
  ``False``、``get_image_position`` 返回 ``None``，调用它的地方又用 ``pos == False``
  判断，一旦命中坐标 (0, 0) 就会被当成失败）；
* 传入的图片参数先统一展开成模板列表，避免原版把「列表当作模板」再靠内部
  ``isinstance(list)`` 兜底的做法。
"""

from __future__ import annotations

import datetime
import time
from pathlib import Path

import cv2

from ..constants.custom_exceptions import DeviceError, ImageNotFoundErr
from ..constants.image_templates import IMG, MyTemplate, make_dir_templates
from ..utils.api_image import convert_position, locateCenterOnImage
from ..utils.math_functions import calculate_distance
from .android_controller import AndroidController, LOGICAL_SIZE
from .windows_controller import TARGET_RESOLUTION, WindowsController


def _as_templates(images) -> list[MyTemplate]:
    """把各种输入形式统一成模板列表。"""
    if images is None:
        return []
    if isinstance(images, MyTemplate):
        return [images]
    if isinstance(images, dict):
        return [template for template in images.values() if template is not None]
    return [template for template in images if template is not None]


class Emulator:
    """模拟器管理单元。"""

    def __init__(self, config, logger):
        self.config = config
        self.logger = logger
        self.screen = None
        self.resolution = TARGET_RESOLUTION
        self.images: dict = {}

        self.Windows = WindowsController(getattr(config, "emulator", {}) or {}, logger)
        self._load_extra_images()

        dev = self.Windows.connect_android()
        self._init_android(dev)

        if tuple(self.resolution) != TARGET_RESOLUTION:
            self.logger.warning(
                f"当前分辨率 {self.resolution} 与图像模板 {TARGET_RESOLUTION} 不一致，重启模拟器以应用目标分辨率"
            )
            self.Windows.restart_android()
            dev = self.Windows.connect_android()
            self._init_android(dev)
            if tuple(self.resolution) != TARGET_RESOLUTION:
                raise DeviceError(
                    f"无法把模拟器分辨率调整为 {TARGET_RESOLUTION}，当前为 {self.resolution}"
                )

    # ------------------------------------------------------------- 初始化

    def _init_android(self, dev) -> None:
        self.Android = AndroidController(self.config, self.logger, dev)
        self.update_screen()
        height, width = self.screen.shape[:2]
        self.resolution = (int(width), int(height))
        self.Android.resolution = self.resolution
        self.logger.info(f"屏幕分辨率: {self.resolution[0]}x{self.resolution[1]}")

    def _load_extra_images(self) -> None:
        extra_root = getattr(self.config, "EXTRA_IMAGE_ROOT", None)
        if not extra_root:
            return
        root = Path(str(extra_root))
        if not root.is_absolute():
            root = Path(str(getattr(self.config, "BASE_ROOT", "."))) / root
        if root.is_dir():
            self.images = make_dir_templates(root)
            self.logger.info(f"已加载额外图像模板: {len(self.images)}")
        else:
            self.logger.warning(f"EXTRA_IMAGE_ROOT 不是合法路径: {root}")

    # ------------------------------------------------------------- 命令

    def shell(self, cmd: str) -> str:
        """向模拟器发送 adb shell 命令。"""
        return self.Android.shell(cmd)

    def shell_try(self, cmd: str, default: str = "") -> str:
        """执行 adb shell 命令，失败返回 ``default``（探测类命令用）。"""
        return self.Android.shell_try(cmd, default)

    def get_frontend_app(self) -> str:
        """获取前台应用信息。"""
        return self.Android.get_frontend_app()

    def start_app(self, package_name: str) -> None:
        self.Android.start_app(package_name)

    def stop_app(self, package_name: str) -> None:
        self.Android.stop_app(package_name)

    def is_running(self, app: str = "sjtu") -> bool:
        """粗略判断某个应用是否在运行。"""
        return app in (self.shell("ps") or "")

    def text(self, content: str) -> None:
        """向当前焦点输入框输入文本。"""
        self.Android.text(content)

    # ------------------------------------------------------------- 手势

    def click(self, x, y) -> None:
        """点击逻辑坐标 (x, y)（以 960x540 为基准）。"""
        self.Android.click(x, y, delay=0.1)

    def swipe(self, x0, y0, x1, y1, duration: float = 0.5) -> None:
        """从 (x0, y0) 滑动到 (x1, y1)。"""
        self.Android.swipe(x0, y0, x1, y1, duration=duration, delay=0.1)

    def long_tap(self, x, y, duration: float = 1.5) -> None:
        """长按逻辑坐标 (x, y)。"""
        self.Android.long_tap(x, y, duration=duration, delay=0.1)

    def change_location(self, longitude, latitude) -> None:
        """修改模拟器虚拟定位。

        注意：``--key call.locate --value 经度,纬度`` 必须是 **四个独立的命令行参数**，
        整串塞进一个参数里 ldconsole 会解析不出来（原版拼字符串时是交给 cmd 按空格
        切分才「碰巧」正确的）。
        """
        self.Windows.ldconsole(
            "action",
            ["--key", "call.locate", "--value", f"{longitude},{latitude}"],
            timeout=30,
        )

    # ------------------------------------------------------------- 图像

    def update_screen(self) -> None:
        """重新截图并保存到 ``self.screen``。"""
        self.screen = self.Android.snapshot()

    def get_screen(self, resolution=(720, 1280), need_screen_shot: bool = True):
        """返回（可缩放的）当前屏幕图像。"""
        if need_screen_shot:
            self.update_screen()
        return cv2.resize(self.screen, resolution)

    def get_pixel(self, x, y, screen_shot: bool = False) -> list[int]:
        """获取逻辑坐标 (x, y) 处的像素，返回 RGB 三元组。"""
        width, height = LOGICAL_SIZE
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError(f"坐标越界: ({x}, {y})")
        if screen_shot:
            self.update_screen()
        pixel_x, pixel_y = convert_position(x, y, self.resolution)
        blue, green, red = self.screen[int(pixel_y)][int(pixel_x)][:3]
        return [int(red), int(green), int(blue)]

    def check_pixel(self, position, bgr_color, distance: int = 30, screen_shot: bool = False) -> bool:
        """检查某个像素的颜色是否与 ``bgr_color`` 足够接近。"""
        red, green, blue = self.get_pixel(*position, screen_shot)
        return calculate_distance([red, green, blue], bgr_color) < distance**2

    def locateCenterOnScreen(self, query: MyTemplate, confidence: float = 0.85, this_methods=None):
        """在最近一次截图中匹配模板，返回逻辑坐标；未命中返回 None。"""
        if this_methods is None:
            this_methods = ["tpl"]
        position = locateCenterOnImage(self.screen, query, confidence, this_methods)
        if position is None:
            return None
        return convert_position(position[0], position[1], self.resolution, mode="this_to_960")

    # ------------------------------------------------------------- 界面树

    def ui_nodes(self):
        """当前界面的视图节点列表（比截图匹配可靠，但慢，约 1 秒）。"""
        return self.Android.ui_nodes()

    def find_node_center(self, id_suffix: str, nodes=None):
        """按 resource-id 后缀找控件，返回其中心的逻辑坐标；找不到返回 None。"""
        node = self.Android.find_node(id_suffix, nodes)
        if node is None:
            return None
        pixel_x, pixel_y = node.center
        return convert_position(pixel_x, pixel_y, self.resolution, mode="this_to_960")

    def find_node_center_by_text(self, fragment: str, nodes=None):
        """按显示文字找控件，返回其中心的逻辑坐标；找不到返回 None。"""
        node = self.Android.find_node_by_text(fragment, nodes)
        if node is None:
            return None
        pixel_x, pixel_y = node.center
        return convert_position(pixel_x, pixel_y, self.resolution, mode="this_to_960")

    def get_image_position(self, image, need_screen_shot: int = 1, confidence: float = 0.85, this_methods=None):
        """在一张或多张模板中查找，返回第一个命中的逻辑坐标；未命中返回 None。"""
        if this_methods is None:
            this_methods = ["tpl"]
        if need_screen_shot:
            self.update_screen()
        for template in _as_templates(image):
            position = self.locateCenterOnScreen(template, confidence, this_methods)
            if position is not None:
                return position
        return None

    def image_exist(self, images, need_screen_shot: int = 1, confidence: float = 0.85, this_methods=None) -> bool:
        """判断图像是否出现在屏幕中。"""
        if need_screen_shot:
            self.update_screen()
        return self.get_image_position(images, 0, confidence, this_methods) is not None

    def wait_image(
        self,
        image,
        confidence: float = 0.85,
        timeout: float = 10,
        gap: float = 0.15,
        after_get_delay: float = 0,
        this_methods=None,
    ):
        """等待图像出现。

        Returns:
            命中时返回逻辑坐标 ``(x, y)``，超时返回 ``None``
        """
        if timeout < 0:
            raise ValueError(f"arg 'timeout' 不能为负数: {timeout}")
        if this_methods is None:
            this_methods = ["tpl"]
        deadline = time.time() + timeout
        while True:
            position = self.get_image_position(image, 1, confidence, this_methods)
            if position is not None:
                if after_get_delay:
                    time.sleep(after_get_delay)
                return position
            if time.time() >= deadline:
                return None
            time.sleep(gap)

    def wait_images(
        self,
        images=None,
        confidence: float = 0.85,
        gap: float = 0.15,
        after_get_delay: float = 0,
        timeout: float = 10,
    ):
        """等待一组图像中任意一张出现。

        Returns:
            命中时返回该图像在输入中的下标（传入 dict 时返回对应的 key），超时返回 None
        """
        if timeout < 0:
            raise ValueError(f"arg 'timeout' 不能为负数: {timeout}")
        if images is None:
            return None

        if isinstance(images, dict):
            items = [(key, template) for key, template in images.items() if template is not None]
        elif isinstance(images, MyTemplate):
            items = [(0, images)]
        else:
            # 保留原始下标，None 占位不会导致下标错位
            items = [(index, template) for index, template in enumerate(images) if template is not None]
        if not items:
            return None

        deadline = time.time() + timeout
        while True:
            self.update_screen()
            for key, template in items:
                if self.image_exist(template, 0, confidence):
                    if after_get_delay:
                        time.sleep(after_get_delay)
                    return key
            if time.time() >= deadline:
                return None
            time.sleep(gap)

    def wait_images_position(
        self,
        images=None,
        confidence: float = 0.85,
        gap: float = 0.15,
        after_get_delay: float = 0,
        timeout: float = 10,
    ):
        """等待并返回第一个命中的图像位置；超时返回 None。"""
        if images is None:
            return None
        candidates = _as_templates(images)
        if not candidates:
            return None
        if self.wait_images(candidates, confidence, gap, after_get_delay, timeout) is None:
            return None
        return self.get_image_position(candidates, 0, confidence)

    def click_image(self, image, must_click: bool = False, timeout: float = 0, delay: float = 0.5) -> bool:
        """点击图像中心。

        Args:
            must_click: 为 True 时未找到会抛 ``ImageNotFoundErr``

        Returns:
            是否点击成功
        """
        position = self.wait_images_position(image, gap=0.03, timeout=timeout)
        if position is None:
            if must_click:
                templates = _as_templates(image)
                target = getattr(templates[0], "filepath", image) if templates else image
                raise ImageNotFoundErr(f"未找到目标图像: {target}")
            return False
        self.Android.click(position[0], position[1], delay=delay)
        return True

    def log_screen(self, need_screen_shot: bool = False) -> None:
        """把当前屏幕保存到日志目录。"""
        if need_screen_shot:
            self.update_screen()
        screen = cv2.resize(self.screen, (960, 540))
        self.logger.log_image(image=screen, name=datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))


__all__ = ["Emulator", "IMG"]

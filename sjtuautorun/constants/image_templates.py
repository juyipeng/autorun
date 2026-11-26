"""图像模板管理。

相对原版的改动：

* ``MyTemplate`` 缓存解码后的模板图片（原版每次匹配都重新读盘 + 解码，
  识别循环里每 0.15s 就会触发一次，纯属浪费）；
* 模板路径改为绝对路径，不再依赖 airtest 的全局 ``G.BASEDIR``；
* ``make_dir_templates`` 修复了原版的目录判断错误
  （``os.path.isdir(file)`` 对相对文件名必然返回 False），并按文件名排序，
  保证模板下标稳定；同时能容忍非 png 文件。
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from airtest.core.cv import (
    MATCHING_METHODS,
    ST,
    InvalidMatchingMethodError,
    TargetPos,
    Template,
)

from .data_roots import IMG_ROOT

#: 图像模板录制时的分辨率（与 ``ldconsole modify --resolution 1080,1920,480`` 对应）
TEMPLATE_RESOLUTION = (1080, 1920)


class MyTemplate(Template):
    """带 ``this_methods`` 参数与图片缓存的 airtest ``Template``。

    原版重写 ``match_in`` 只是为了让匹配方式可配置，这里保持该行为，
    但把模板图片缓存起来。
    """

    def __init__(self, filename, threshold: float = 0.9, *, resolution=TEMPLATE_RESOLUTION, **kwargs):
        self._path = str(Path(filename).resolve())
        self._cached_image: np.ndarray | None = None
        super().__init__(self._path, threshold=threshold, resolution=resolution, **kwargs)

    @property
    def filepath(self) -> str:  # noqa: D401 - 覆盖 airtest 的路径解析
        """模板的绝对路径（不经过 airtest 的 G.BASEDIR 搜索）。"""
        return self._path

    def _imread(self) -> np.ndarray:
        """读取并缓存模板图片。"""
        if self._cached_image is None:
            image = super()._imread()
            if image is None:
                raise FileNotFoundError(f"模板图片无法读取: {self._path}")
            self._cached_image = image
        return self._cached_image

    def match_in(self, screen, this_methods=None):
        """在 ``screen`` 中匹配模板，返回中心坐标；未命中返回 None。"""
        if screen is None:
            return None
        match_result = self._cv_match(screen, this_methods)
        if not match_result:
            return None
        return TargetPos().getXY(match_result, self.target_pos)

    def _cv_match(self, screen, this_methods=None):
        ori_image = self._imread()
        image = self._resize_image(ori_image, screen, ST.RESIZE_METHOD)
        ret = None
        if this_methods is None:
            this_methods = ["tpl"]
        for method in this_methods:
            func = MATCHING_METHODS.get(method, None)
            if func is None:
                raise InvalidMatchingMethodError(
                    f"不支持的匹配方式: '{method}'"
                    "，可用 'kaze'/'brisk'/'akaze'/'orb'/'surf'/'sift'/'brief'/'tpl'"
                )
            if method in ("mstpl", "gmstpl"):
                ret = self._try_match(
                    func,
                    ori_image,
                    screen,
                    threshold=self.threshold,
                    rgb=self.rgb,
                    record_pos=self.record_pos,
                    resolution=self.resolution,
                    scale_max=self.scale_max,
                    scale_step=self.scale_step,
                )
            else:
                ret = self._try_match(func, image, screen, threshold=self.threshold, rgb=self.rgb)
            if ret:
                break
        return ret


def _png_files(path: Path) -> list[Path]:
    return sorted(
        (p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".png"),
        key=lambda p: p.name,
    )


def make_dir_templates(path, threshold: float = 0.9, resolution=TEMPLATE_RESOLUTION):
    """建立 ``path`` 目录下所有 png 的模板集合。

    如果所有文件名都是纯数字，返回 **以下标 1 开始、第 0 项为 None** 的列表
    （即 ``res[n]`` 对应 ``n.png``），否则返回以文件名为键的字典。
    """
    path = Path(path)
    files = _png_files(path)
    if not files:
        return []

    if all(f.stem.isdecimal() for f in files):
        result: list[MyTemplate | None] = [None]
        for f in files:
            index = int(f.stem)
            if index >= len(result):
                result.extend([None] * (index - len(result) + 1))
            result[index] = MyTemplate(f, threshold, resolution=resolution)
        return result

    return {f.stem: MyTemplate(f, threshold, resolution=resolution) for f in files}


def make_dir_templates_without_number(path, resolution=(540, 960)):
    """按「去掉数字后的文件名」分组返回模板列表（保留原版接口）。"""
    result: dict[str, list[MyTemplate]] = {}
    for f in _png_files(Path(path)):
        key = "".join(ch for ch in f.stem if not ch.isdigit())
        result.setdefault(key, []).append(MyTemplate(f, resolution=resolution))
    return result


class ImageSet:
    """把 ``data/images`` 下的每个子目录加载为一组模板。"""

    def __init__(self, root=IMG_ROOT):
        self.root = Path(root)
        if not self.root.is_dir():
            raise FileNotFoundError(f"缺少图像模板目录: {self.root}")
        for sub in sorted(self.root.iterdir()):
            if not sub.is_dir():
                continue
            setattr(self, sub.name, make_dir_templates(sub))

    def __repr__(self) -> str:  # pragma: no cover - 仅调试用
        names = [k for k in vars(self) if k != "root"]
        return f"ImageSet({', '.join(names)})"


#: 全局模板集合，导入时构建（只登记路径，图片在首次使用时才解码并缓存）
IMG = ImageSet()


def template_count(image_set: ImageSet | None = None) -> int:
    """统计已加载的模板数量（离线自检用）。"""
    image_set = image_set or IMG
    total = 0
    for key, value in vars(image_set).items():
        if key == "root":
            continue
        if isinstance(value, dict):
            total += len(value)
        else:
            total += sum(1 for item in value if item is not None)
    return total


__all__ = [
    "IMG",
    "ImageSet",
    "MyTemplate",
    "TEMPLATE_RESOLUTION",
    "make_dir_templates",
    "make_dir_templates_without_number",
    "template_count",
]

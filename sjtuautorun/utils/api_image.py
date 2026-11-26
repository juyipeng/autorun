"""坐标换算与模板匹配的封装。"""

from __future__ import annotations

import numpy as np

from ..constants.image_templates import MyTemplate


def relative_to_absolute(record_pos, resolution=(540, 960)):
    """把相对坐标 (dx, dy) 换算成绝对像素坐标。"""
    delta_x, delta_y = record_pos
    width, height = resolution
    return width * (0.5 + delta_x), height * (0.5 + delta_y)


def absolute_to_relative(absolute_pos, resolution=(540, 960)):
    """把绝对像素坐标换算成相对坐标 (dx, dy)。"""
    width, height = resolution
    return (absolute_pos[0] - width * 0.5) / width, (absolute_pos[1] - height * 0.5) / height


def convert_position(x, y, resolution, mode: str = "960_to_this"):
    """在 960x540 逻辑坐标与真实屏幕坐标之间换算。

    Args:
        x: 横坐标
        y: 纵坐标
        resolution: 真实屏幕分辨率，形如 ``(width, height)``
        mode: ``960_to_this``（逻辑 -> 真实）或 ``this_to_960``（真实 -> 逻辑）

    Raises:
        ValueError: 不支持的模式
    """
    width, height = resolution
    if mode == "960_to_this":
        return int(x / 960 * width), int(y / 540 * height)
    if mode == "this_to_960":
        return round(x * 960 / width), round(y * 540 / height)
    raise ValueError(f"不支持的坐标换算模式: {mode}")


def convert_area(area, resolution, mode: str = "960_to_this"):
    """换算矩形区域 ``(left, top, right, bottom)``。"""
    left, top = convert_position(area[0], area[1], resolution, mode)
    right, bottom = convert_position(area[2], area[3], resolution, mode)
    return left, top, right, bottom


def locateCenterOnImage(
    image: np.ndarray,
    query: MyTemplate,
    confidence: float = 0.85,
    this_methods=None,
):
    """在一张截图中寻找模板中心坐标。

    Returns:
        命中时返回 ``(x, y)``（真实屏幕坐标，浮点），否则返回 None。
    """
    if this_methods is None:
        this_methods = ["tpl"]
    if image is None:
        return None
    query.threshold = confidence
    return query.match_in(image, this_methods=this_methods) or None


__all__ = [
    "relative_to_absolute",
    "absolute_to_relative",
    "convert_position",
    "convert_area",
    "locateCenterOnImage",
]

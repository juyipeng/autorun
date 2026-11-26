"""工具函数。"""

from __future__ import annotations

__all__ = [
    "Logger",
    "yaml_to_dict",
    "dict_to_yaml",
    "recursive_dict_update",
    "calculate_geo_distance",
    "convert_position",
]


def __getattr__(name):
    if name == "Logger":
        from .new_logger import Logger

        return Logger
    if name in ("yaml_to_dict", "dict_to_yaml", "recursive_dict_update"):
        from . import io

        return getattr(io, name)
    if name == "calculate_geo_distance":
        from .math_functions import calculate_geo_distance

        return calculate_geo_distance
    if name == "convert_position":
        from .api_image import convert_position

        return convert_position
    raise AttributeError(name)

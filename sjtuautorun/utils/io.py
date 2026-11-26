"""通用 IO 工具：yaml 读写、目录遍历、图片保存。

原版含大量未被调用的死代码（read_file / create_file_with_path / ...），
以及若干编码缺陷（``open`` 未指定 encoding、``yaml.dump`` 不支持中文），
这里做了精简与修复。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import yaml

try:  # Pillow 只在保存 PIL 图片时才需要
    from PIL import Image as PILImage
except ImportError:  # pragma: no cover
    PILImage = None


def listdir(path) -> list[str]:
    """返回目录下所有条目的完整路径列表（按名字排序，结果稳定）。"""
    path = str(path)
    return [os.path.join(path, name) for name in sorted(os.listdir(path))]


def all_in(elements, container) -> bool:
    """判断 elements 是否全部存在于 container 中。"""
    return all(element in container for element in elements)


def yaml_to_dict(yaml_file) -> dict[str, Any]:
    """读取 yaml 文件为字典（UTF-8）。"""
    path = Path(yaml_file)
    if not path.is_file():
        raise FileNotFoundError(f"yaml 文件不存在: {path}")
    with path.open("r", encoding="utf-8") as f:
        data = yaml.load(f, Loader=yaml.FullLoader)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"yaml 顶层必须是映射(dict): {path}")
    return data


def dict_to_yaml(data: dict, yaml_file) -> None:
    """把字典写为 yaml 文件（UTF-8，保留中文）。"""
    path = Path(yaml_file)
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, sort_keys=False)


def recursive_dict_update(base: dict, update: dict, skip=()) -> dict:
    """递归地用 update 覆盖 base（就地修改并返回 base）。

    Args:
        base: 被更新的字典
        update: 提供新值的字典
        skip: 需要跳过的键
    """
    for key, value in update.items():
        if key in skip:
            continue
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            recursive_dict_update(base[key], value, skip)
        else:
            base[key] = value
    return base


def save_image(path, image, ignore_existed_image: bool = False) -> None:
    """保存一张图片到给定路径。

    Args:
        path: 包含图片名的图片路径
        image: ``numpy.ndarray`` 或 ``PIL.Image.Image``
        ignore_existed_image: 为 True 时覆盖已存在的图片

    Raises:
        FileExistsError: 图片已存在且未允许覆盖
        TypeError: 不支持的图片类型
    """
    import cv2  # 延迟导入，避免只用 yaml 的场景强制依赖 opencv

    path = Path(path)
    if not ignore_existed_image and path.exists():
        raise FileExistsError(f"该图片已存在: {path}")
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)

    if PILImage is not None and isinstance(image, PILImage.Image):
        image.save(str(path))
        return
    if isinstance(image, np.ndarray):
        cv2.imwrite(str(path), image)
        return
    raise TypeError(f"不支持的图片类型: {type(image)!r}")


def get_all_files(directory) -> list[str]:
    """递归返回目录下所有文件的路径。"""
    result: list[str] = []
    for root, _dirs, files in os.walk(str(directory)):
        for name in sorted(files):
            result.append(os.path.join(root, name))
    return result


__all__ = [
    "listdir",
    "all_in",
    "yaml_to_dict",
    "dict_to_yaml",
    "recursive_dict_update",
    "save_image",
    "get_all_files",
]

"""包内资源路径。

原版用 ``join(dirname(dirname(__file__)), "data")``，可读性差；改为基于
``pathlib`` 的显式定义，路径均指向本仓库内的 ``sjtuautorun/data``。
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = PACKAGE_ROOT / "data"
IMG_ROOT = DATA_ROOT / "images"
PLANS_ROOT = DATA_ROOT / "plans"
DEFAULT_SETTINGS_PATH = DATA_ROOT / "default_settings.yaml"

__all__ = [
    "PACKAGE_ROOT",
    "DATA_ROOT",
    "IMG_ROOT",
    "PLANS_ROOT",
    "DEFAULT_SETTINGS_PATH",
]

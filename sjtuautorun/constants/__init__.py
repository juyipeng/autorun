"""常量与数据路径。"""

from __future__ import annotations

__all__ = ["IMG", "MyTemplate", "DATA_ROOT", "IMG_ROOT", "PLANS_ROOT"]


def __getattr__(name):
    if name in ("IMG", "MyTemplate"):
        from . import image_templates

        return getattr(image_templates, name)
    if name in ("DATA_ROOT", "IMG_ROOT", "PLANS_ROOT"):
        from . import data_roots

        return getattr(data_roots, name)
    raise AttributeError(name)

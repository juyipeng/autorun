"""交我润 (sjtuautorun) —— 随仓库分发的本地副本。

本包源自 https://github.com/cwlm/SJTU_AutoRun (PyPI: ``sjtuautorun``)，
现在以 *vendored* 的方式直接放在本仓库中：

* 不再需要 ``pip install sjtuautorun``；
* 删除了运行时的 pip 自更新逻辑（原版启动时会联网查询版本，可能执行
  ``pip install --upgrade`` 然后 ``sys.exit``，对本项目有害）；
* 修复了原版中的若干缺陷，见各模块注释。

注意：``sjtuautorun`` 目录必须位于项目根目录，这样 ``python main.py``
时本地包会优先于 site-packages 中的同名包。
"""

from __future__ import annotations

__version__ = "0.4.0+vendored"

__all__ = ["__version__"]

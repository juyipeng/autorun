"""sjtu-autorun-ultra 的项目层代码。

``sjtuautorun`` 目录是「跑步能力」本身（vendored 自上游 PyPI 包），
本包则是这个项目特有的部分：配置解析、学期日期表、模拟器时钟、批量执行与命令行。
"""

from __future__ import annotations

from pathlib import Path

#: 项目根目录（包含 main.py / settings.yaml / plans / sjtuautorun）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

__version__ = "0.4.0"

__all__ = ["PROJECT_ROOT", "__version__"]

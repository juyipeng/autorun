"""交我润 Ultra —— 程序入口。

直接运行 ``python main.py`` 即可；常用参数见 ``python main.py --help``。

本文件故意保持极薄：真正的逻辑在 ``autorun_app``（项目层）与
``sjtuautorun``（随仓库分发的跑步能力）里。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    # 保证优先使用仓库内的 sjtuautorun，而不是 site-packages 里的旧版本
    sys.path.insert(0, str(PROJECT_ROOT))

from autorun_app.cli import main  # noqa: E402  (必须在 sys.path 调整之后导入)

if __name__ == "__main__":
    raise SystemExit(main())

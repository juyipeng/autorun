"""把配置写回 ``settings.yaml``，并保留注释。

向导改完配置后需要落盘。直接用 ``yaml.dump`` 会把文件里的中文注释全部冲掉，
所以这里按「带注释的模板 + 逐行渲染」的方式生成，既保留说明，又保证格式稳定。
不在模板里的自定义键会被原样追加到文件末尾，不会丢失。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml

from .profile import Profile

#: 归一化过程中派生的字段，不写回文件
DERIVED_KEYS = {"BASE_ROOT", "log_dir", "resolution"}

#: 模板覆盖的字段
TEMPLATE_KEYS = {
    "emulator",
    "DELAY",
    "PLAN_ROOT",
    "plan",
    "LOG_PATH",
    "log_level",
    "SHOW_ANDROID_INPUT",
    "schedule",
}


def quote(text: Any) -> str:
    """把值渲染成带双引号的 YAML 标量。"""
    return json.dumps(str(text), ensure_ascii=False)


def as_bool(value: Any) -> str:
    return "true" if value else "false"


def as_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return quote(value)
    if number.is_integer():
        return str(int(number))
    return repr(number)


def as_path(value: Any, root: Path) -> str:
    """项目内的路径渲染成相对路径（用正斜杠），其余保持绝对路径。"""
    if not value:
        return quote("")
    path = Path(str(value))
    try:
        relative = path.relative_to(root)
    except ValueError:
        return quote(str(path).replace("\\", "/"))
    return quote(relative.as_posix())


def render_settings(config: dict, profile: Profile, project_root: Path) -> str:
    """生成完整的 ``settings.yaml`` 文本。"""
    emulator = config.get("emulator") or {}
    schedule = profile.to_config()["schedule"]

    lines = [
        "# ===========================================================================",
        "#  sjtu-autorun-ultra 配置文件",
        "#",
        "#  「跑步安排」与「跑步路线」由 `python main.py` 的向导自动写入，",
        "#  这里的每一项都可以手动改；改完先跑 `python main.py --dry-run` 看看时间表。",
        "# ===========================================================================",
        "",
        "# ==================== 模拟器 ====================",
        "emulator:",
        f"  emulator_dir: {as_path(emulator.get('emulator_dir', ''), project_root)}"
        "        # 留空 = 自动从注册表读取",
        f"  emulator_index: {as_number(emulator.get('emulator_index', 0))}"
        "       # 雷电多开器里对应实例的编号",
        f"  serial: {quote(emulator.get('serial') or '')}"
        "              # 留空 = 自动推断（emulator-5554），失败再试 127.0.0.1:5555",
        f"  close_on_finish: {as_bool(emulator.get('close_on_finish', True))}"
        "   # 每场跑完关闭模拟器：下一场启动时系统时间自动回到真实时间，最稳",
        "",
        "# ==================== 运行参数 ====================",
        f"DELAY: {as_number(config.get('DELAY', 1.5))}"
        "                # 每次点击/操作之间的基础延时（秒）",
        f"PLAN_ROOT: {as_path(config.get('PLAN_ROOT'), project_root)}"
        "        # 跑步计划目录（相对项目根目录）",
        f"plan: {quote(profile.plan)}              # 使用的跑步计划，对应 plans/<名字>.yaml",
        "",
        "# ==================== 日志 ====================",
        f"LOG_PATH: {as_path(config.get('LOG_PATH'), project_root)}"
        "           # 日志目录，超过 30 天的会自动清理",
        f"log_level: {quote(config.get('log_level', 'INFO'))}"
        "         # 排查问题用 DEBUG；正常跑用 INFO",
        f"SHOW_ANDROID_INPUT: {as_bool(config.get('SHOW_ANDROID_INPUT', False))}"
        " # 是否打印每一次点击/滑动的坐标",
        "",
        "# ==================== 跑步安排 ====================",
        "schedule:",
        "  # 需要完成的教学周，从 1 开始计数（不是 0！）",
        f"  weeks: {schedule['weeks']}",
        "",
        "  # 第 1 周的日期（标准写法是「第 1 周周一」）。",
        "  # 向导里的默认值会自动按上海交通大学校历检测，一般不用手改；",
        "  # 不是周一也没关系，脚本会自动对齐到那一周的周一。",
        f"  semester_start: {quote(schedule['semester_start'])}",
        "",
        "  # 每周跑哪几天：0=周一，1=周二 ... 6=周日",
        f"  weekdays: {schedule['weekdays']}",
        "",
        "  # 每场跑步开始时把模拟器时间设置成当天的这个时刻",
        f"  run_time: {quote(schedule['run_time'])}",
    ]

    extra = {
        key: value
        for key, value in config.items()
        if key not in TEMPLATE_KEYS and key not in DERIVED_KEYS
    }
    if extra:
        lines += [
            "",
            "# ==================== 其它（保留下来的自定义项） ====================",
            yaml.safe_dump(extra, allow_unicode=True, sort_keys=False).rstrip(),
        ]

    return "\n".join(lines) + "\n"


def save_settings(path: Path, config: dict, profile: Profile, project_root: Path) -> None:
    """把配置原子地写回 ``settings.yaml``。"""
    path = Path(path)
    text = render_settings(config, profile, project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + ".tmp")
    with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(temp_path, path)


__all__ = ["DERIVED_KEYS", "TEMPLATE_KEYS", "render_settings", "save_settings"]

"""配置加载与路径解析。

原版把「读 yaml + 查注册表 + 建日志目录 + 清理旧日志」全部塞在
``scripts/main.py::initialize_logger_and_config`` 里，而且日志路径是相对
*包目录* 解析的（于是日志被写进了 site-packages）。这里拆成纯函数，
并显式以「项目根目录」为基准解析相对路径。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .constants.custom_exceptions import ConfigError
from .constants.data_roots import DEFAULT_SETTINGS_PATH, PLANS_ROOT
from .utils.io import recursive_dict_update, yaml_to_dict

#: 雷电模拟器在注册表中的安装信息位置（9 代 / 兼容 32 位视图）
_EMULATOR_REGISTRY_KEYS = (
    ("HKLM", r"SOFTWARE\leidian\ldplayer9"),
    ("HKCU", r"SOFTWARE\leidian\ldplayer9"),
    ("HKLM", r"SOFTWARE\WOW6432Node\leidian\ldplayer9"),
)

#: 注册表查不到时尝试的常见安装目录
_EMULATOR_FALLBACK_DIRS = (
    r"E:\Programmes\leidian\LDPlayer9",
    r"D:\Programmes\leidian\LDPlayer9",
    r"C:\Program Files\LDPlayer\LDPlayer9",
    r"D:\LDPlayer\LDPlayer9",
)

#: 每个模拟器实例至少需要的可执行文件
EMULATOR_CONSOLE_EXE = "ldconsole.exe"


def _registry_install_dir() -> Path | None:
    """从注册表读取雷电模拟器安装目录。"""
    if os.name != "nt":
        return None
    import winreg

    hives = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
    for hive_name, sub_key in _EMULATOR_REGISTRY_KEYS:
        try:
            with winreg.OpenKey(hives[hive_name], sub_key) as key:
                value, _ = winreg.QueryValueEx(key, "InstallDir")
        except OSError:
            continue
        if value and str(value).strip():
            path = Path(str(value).strip().rstrip("\\/"))
            if path.is_dir():
                return path
    return None


def get_emulator_install_dir() -> Path | None:
    """推断雷电模拟器安装目录：注册表优先，其次常见路径。"""
    path = _registry_install_dir()
    if path is not None:
        return path
    for candidate in _EMULATOR_FALLBACK_DIRS:
        candidate_path = Path(candidate)
        if (candidate_path / EMULATOR_CONSOLE_EXE).is_file():
            return candidate_path
    return None


def resolve_path(value, base_dir) -> Path:
    """把可能是相对路径的配置项解析成绝对路径（不要求路径已存在）。"""
    raw = os.path.expandvars(os.path.expanduser(str(value).strip().strip('"')))
    path = Path(raw)
    if not path.is_absolute():
        path = Path(base_dir) / path
    return Path(os.path.normpath(str(path)))


def _as_float(value, field: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项 {field} 必须是数字，当前为 {value!r}") from exc


def _as_int(value, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项 {field} 必须是整数，当前为 {value!r}") from exc


def _as_bool(value, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off", ""):
            return False
    raise ConfigError(f"配置项 {field} 必须是布尔值，当前为 {value!r}")


def normalize_config(config: dict[str, Any], base_dir) -> dict[str, Any]:
    """补齐默认值、校验类型、把所有路径解析成绝对路径。"""
    base_dir = Path(base_dir)
    config = dict(config)

    emulator = config.get("emulator") or {}
    if not isinstance(emulator, dict):
        raise ConfigError("配置项 emulator 必须是映射(dict)")
    emulator = dict(emulator)

    raw_dir = str(emulator.get("emulator_dir") or "").strip()
    if raw_dir:
        resolved = resolve_path(raw_dir, base_dir)
        # 兼容旧配置里直接写 dnplayer.exe 路径的写法
        if resolved.is_file():
            resolved = resolved.parent
        emulator["emulator_dir"] = str(resolved)
    else:
        emulator["emulator_dir"] = ""

    emulator["emulator_index"] = _as_int(emulator.get("emulator_index", 0) or 0, "emulator.emulator_index")
    if emulator["emulator_index"] < 0:
        raise ConfigError("配置项 emulator.emulator_index 不能为负数")
    emulator["serial"] = str(emulator.get("serial") or "").strip()
    emulator["close_on_finish"] = _as_bool(
        emulator.get("close_on_finish", True), "emulator.close_on_finish"
    )
    config["emulator"] = emulator

    config["DELAY"] = _as_float(config.get("DELAY", 1.5), "DELAY")
    if config["DELAY"] < 0:
        raise ConfigError("配置项 DELAY 不能为负数")

    config["SHOW_ANDROID_INPUT"] = _as_bool(
        config.get("SHOW_ANDROID_INPUT", False), "SHOW_ANDROID_INPUT"
    )
    config["log_level"] = str(config.get("log_level") or "INFO").upper()

    plan_root = config.get("PLAN_ROOT")
    config["PLAN_ROOT"] = str(resolve_path(plan_root, base_dir) if plan_root else PLANS_ROOT)

    log_path = config.get("LOG_PATH") or "log"
    config["LOG_PATH"] = str(resolve_path(log_path, base_dir))

    plan_name = config.get("plan")
    config["plan"] = str(plan_name).strip() if plan_name else None

    config["BASE_ROOT"] = str(base_dir)
    return config


def load_settings(settings_path=None, base_dir=None) -> dict[str, Any]:
    """读取默认配置并合并用户配置。

    Args:
        settings_path: 用户配置文件；为空时只使用包内默认配置
        base_dir: 相对路径的解析基准，默认为配置文件所在目录（没有则为当前目录）

    Returns:
        规范化后的配置字典（所有路径均为绝对路径）
    """
    if settings_path is not None:
        settings_path = Path(settings_path)
        if not settings_path.is_absolute() and base_dir is not None:
            settings_path = Path(base_dir) / settings_path
        if not settings_path.is_file():
            raise ConfigError(f"配置文件不存在: {settings_path}")

    if base_dir is None:
        base_dir = Path(settings_path).resolve().parent if settings_path else Path.cwd()

    config = yaml_to_dict(DEFAULT_SETTINGS_PATH)
    if settings_path is not None:
        config = recursive_dict_update(config, yaml_to_dict(settings_path))
    return normalize_config(config, base_dir)


def validate_emulator(config: dict[str, Any]) -> Path:
    """校验模拟器安装目录，返回安装目录。

    Raises:
        ConfigError: 路径无效或缺少 ``ldconsole.exe``
    """
    directory = str((config.get("emulator") or {}).get("emulator_dir") or "").strip()
    if not directory:
        found = get_emulator_install_dir()
        if found is None:
            raise ConfigError(
                "无法定位雷电模拟器。请在 settings.yaml 的 emulator.emulator_dir 中"
                "填写安装目录（例如 E:\\Programmes\\leidian\\LDPlayer9）"
            )
        directory = str(found)
        config.setdefault("emulator", {})["emulator_dir"] = directory

    path = Path(directory)
    if not path.is_dir():
        raise ConfigError(f"模拟器安装目录不存在: {path}")
    console = path / EMULATOR_CONSOLE_EXE
    if not console.is_file():
        raise ConfigError(f"模拟器目录中找不到 {EMULATOR_CONSOLE_EXE}: {path}")
    return path


def available_plans(plan_root) -> list[str]:
    """列出可用计划名（不含 ``default``）。"""
    root = Path(plan_root)
    if not root.is_dir():
        return []
    return sorted(p.stem for p in root.glob("*.yaml") if p.stem != "default")


def resolve_plan_path(plan_root, plan_name: str | None) -> Path:
    """返回计划 yaml 的路径。

    Raises:
        ConfigError: 计划不存在
    """
    root = Path(plan_root)
    if not root.is_dir():
        raise ConfigError(f"跑步计划目录不存在: {root}")
    if not plan_name:
        return root / "default.yaml"
    path = root / f"{plan_name}.yaml"
    if not path.is_file():
        raise ConfigError(
            f"跑步计划 {plan_name!r} 不存在: {path}\n可用计划: {', '.join(available_plans(root)) or '（无）'}"
        )
    return path


__all__ = [
    "EMULATOR_CONSOLE_EXE",
    "available_plans",
    "get_emulator_install_dir",
    "load_settings",
    "normalize_config",
    "resolve_path",
    "resolve_plan_path",
    "validate_emulator",
]

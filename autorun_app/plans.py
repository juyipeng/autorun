"""跑步计划摘要（只读 yaml，不触碰模拟器）。

dry-run / 预估耗时都用得上，所以单独拆出来。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sjtuautorun.config import resolve_plan_path
from sjtuautorun.utils.io import recursive_dict_update, yaml_to_dict


@dataclass(frozen=True)
class PlanSummary:
    """计划文件的关键参数。"""

    name: str
    mode: str
    distance: float
    speed: tuple[float, float]
    points: int

    @property
    def estimated_seconds(self) -> float:
        """按平均配速估算的跑步耗时（秒）。"""
        average_pace = sum(self.speed) / 2
        return self.distance / 1000.0 * average_pace * 60.0


def load_plan_summary(plan_root, plan_name: str | None) -> PlanSummary:
    """读取计划文件并返回摘要。

    Raises:
        ConfigError: 计划不存在或字段非法
    """
    plan_root = Path(plan_root)
    args = yaml_to_dict(plan_root / "default.yaml")
    plan_path = resolve_plan_path(plan_root, plan_name)
    if plan_path.name != "default.yaml":
        args = recursive_dict_update(args, yaml_to_dict(plan_path))

    speed = args.get("speed") or [3.4, 3.5]
    return PlanSummary(
        name=plan_name or "default",
        mode=str(args.get("mode") or "single_trip"),
        distance=float(args.get("distance") or 0),
        speed=(float(speed[0]), float(speed[1])),
        points=len(args.get("points") or []),
    )


def format_plan_summary(summary: PlanSummary) -> str:
    minutes = summary.estimated_seconds / 60
    return (
        f"计划 {summary.name}: 模式 {summary.mode}，目标 {summary.distance:.0f} m，"
        f"配速 {summary.speed[0]}~{summary.speed[1]} min/km，途径点 {summary.points} 个，"
        f"预计单次耗时约 {minutes:.0f} 分钟"
    )


__all__ = ["PlanSummary", "load_plan_summary", "format_plan_summary"]

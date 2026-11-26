"""数学 / 地理工具函数。"""

from __future__ import annotations

from geopy.distance import geodesic


def calculate_geo_distance(lat1, lon1, lat2, lon2) -> float:
    """计算两个经纬度坐标之间的距离（米）。

    Args:
        lat1: 第一个点的纬度
        lon1: 第一个点的经度
        lat2: 第二个点的纬度
        lon2: 第二个点的经度

    Returns:
        float: 距离（米）
    """
    return geodesic((lat1, lon1), (lat2, lon2)).meters


def calculate_distance(p1, p2) -> float:
    """计算两个点的欧几里得距离的平方。

    Args:
        p1: 第一个点的坐标
        p2: 第二个点的坐标

    Raises:
        ValueError: 两个点的维度不同

    Returns:
        float: 欧几里得距离的平方
    """
    if len(p1) != len(p2):
        raise ValueError("两个点的维度不一致")
    return sum((a - b) ** 2 for a, b in zip(p1, p2))


def interpolate_point(start, end, fraction: float) -> tuple[float, float]:
    """在 start 与 end 之间按 fraction (0~1) 线性插值。

    用于把最后一段路径截断到目标距离，避免原版「整段跑完导致总距离超标」的问题。
    """
    fraction = min(1.0, max(0.0, float(fraction)))
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
    )


__all__ = ["calculate_geo_distance", "calculate_distance", "interpolate_point"]

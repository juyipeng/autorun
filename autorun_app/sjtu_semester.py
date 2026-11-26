#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
上海交通大学「学期起始日」查询模块（纯库，无任何输出）

用法::

    from autorun_app import sjtu_semester

    sjtu_semester.get_semester_start()               # -> datetime.date(2026, 9, 14)
    sjtu_semester.get_semester_start("2024-10-01")   # -> datetime.date(2024, 9, 16)
    sjtu_semester.get_semester()                     # -> Semester(name=..., start=..., ...)

本文件复制自作者的同名脚本，仅把 _http_json 的重试/超时调小为 2 次 / 6 秒，
避免程序启动时卡在网络上（详见 autorun_app/semester.py）。

说明：
    * 数据源为上海交通大学开放平台校历 API，公开接口、无需 token；
    * “学期起始日”按校历口径取第 1 周周一（通常是上课第一天）；
    * 若传入日期处于寒/暑假，get_semester() 返回 None，
      get_semester_start() 返回下一学期的起始日。
"""
from __future__ import annotations

import json
import time
import urllib.request
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta, datetime
from functools import lru_cache
from typing import Dict, List, Optional, Tuple, Union

API_URL = "https://api.sjtu.edu.cn/v1/enterprise/calendar"
MIN_VACATION_DAYS = 14   # 连续 >=14 天非工作日视为寒/暑假
WINDOW_DAYS = 460        # 前后各取约 15 个月
TypeMap = Dict[date, int]


class SJTUSemesterError(RuntimeError):
    """校历获取失败或该日期超出已发布校历范围。"""


@dataclass
class Semester:
    name: str               # 2026-2027学年秋季学期
    kind: str               # 秋季学期 / 春季学期 / 夏季学期
    academic_year: str      # 2026-2027
    start: date             # 第1周周一
    end: date               # 学期最后一天
    first_class_day: date   # 实际首个上课日（遇节假日会顺延）

    def contains(self, d: date) -> bool:
        return self.start <= d <= self.end

    def week_of(self, d: date) -> int:
        """该日期是本学期第几周（1 起）"""
        return (d - self.start).days // 7 + 1


@dataclass(frozen=True)
class Vacation:
    kind: str   # 寒假 / 暑假
    start: date
    end: date


# ---------------------------------------------------------------- 数据获取

def _http_json(url: str, retries: int = 2, timeout: int = 6) -> dict:
    last: Optional[Exception] = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sjtu-semester/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            if i < retries - 1:
                time.sleep(1.0 * (i + 1))
    raise SJTUSemesterError(f"校历 API 请求失败：{last}")


@lru_cache(maxsize=8)
def _fetch_calendar(start: date, end: date) -> TypeMap:
    payload = _http_json(f"{API_URL}?from={start.isoformat()}&to={end.isoformat()}")
    if payload.get("errno") != 0:
        raise SJTUSemesterError(f"校历 API 返回错误：{payload.get('error')}")
    cal = {date.fromisoformat(e["day"]): int(e["type"]) for e in payload.get("entities", [])}
    if not cal:
        raise SJTUSemesterError("校历 API 返回空数据")
    return cal


# ---------------------------------------------------------------- 学期切分

def _vacations(cal: TypeMap, wstart: date, wend: date) -> List[Vacation]:
    """连续 >=14 天没有“工作日”的区间即寒/暑假；边缘截断的块丢弃。"""
    wstart, wend = max(wstart, min(cal)), min(wend, max(cal))
    blocks: List[Tuple[date, date]] = []
    run_start: Optional[date] = None
    d = wstart
    while d <= wend + timedelta(days=1):
        in_range = d <= wend
        if in_range and cal.get(d) != 1 and d in cal:
            run_start = run_start or d
        else:
            if run_start and (d - run_start).days >= MIN_VACATION_DAYS:
                blocks.append((run_start, d - timedelta(days=1)))
            run_start = None
        d += timedelta(days=1)

    out = []
    for b_start, b_end in blocks:
        if b_start <= wstart or b_end >= wend:
            continue
        types = Counter(cal.get(b_start + timedelta(days=i))
                        for i in range((b_end - b_start).days + 1))
        kind = "寒假" if types.get(4, 0) >= types.get(5, 0) else "暑假"
        out.append(Vacation(kind, b_start, b_end))
    return out


def _next_monday(d: date) -> date:
    d += timedelta(days=1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def _first_class_day(cal: TypeMap, start: date) -> date:
    for i in range(14):
        d = start + timedelta(days=i)
        if cal.get(d) == 1:
            return d
    return start


def _first_monday_of_july(year: int) -> date:
    d = date(year, 7, 1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def _semesters(cal: TypeMap, wstart: date, wend: date) -> List[Semester]:
    wstart, wend = max(wstart, min(cal)), min(wend, max(cal))
    vacations = _vacations(cal, wstart, wend)
    result: List[Semester] = []

    for vac in vacations:
        start = _next_monday(vac.end)
        if start > wend:
            continue
        if vac.kind == "暑假":
            ay = f"{start.year}-{start.year + 1}"
            result.append(Semester(f"{ay}学年秋季学期", "秋季学期", ay, start, wend, start))
        else:
            ay = f"{start.year - 1}-{start.year}"
            result.append(Semester(f"{ay}学年春季学期", "春季学期", ay, start, wend, start))

    for s in result:
        following = [v.start for v in vacations if v.start > s.start]
        s.end = (min(following) - timedelta(days=1)) if following else wend
        s.first_class_day = _first_class_day(cal, s.start)

    final: List[Semester] = []
    for s in result:
        if s.kind == "春季学期":
            july = _first_monday_of_july(s.start.year)
            if (july - s.start).days >= 16 * 7 and july < s.end and cal.get(july) == 1:
                ay = f"{s.start.year - 1}-{s.start.year}"
                final.append(Semester(f"{ay}学年夏季学期", "夏季学期", ay,
                                      july, s.end, _first_class_day(cal, july)))
                s.end = july - timedelta(days=1)
        final.append(s)

    final.sort(key=lambda x: x.start)
    return final


# ---------------------------------------------------------------- 对外接口

def _as_date(when: Union[None, str, date, datetime]) -> date:
    if when is None:
        return date.today()
    if isinstance(when, datetime):
        return when.date()
    if isinstance(when, date):
        return when
    return date.fromisoformat(str(when).strip())


def _resolve(when: Union[None, str, date, datetime]) -> Tuple[TypeMap, List[Semester], List[Vacation], date]:
    day = _as_date(when)
    wstart, wend = day - timedelta(days=WINDOW_DAYS), day + timedelta(days=WINDOW_DAYS)
    cal = _fetch_calendar(wstart, wend)

    if day < min(cal) or day > max(cal):
        raise SJTUSemesterError(f"校历数据仅覆盖 {min(cal)} ~ {max(cal)}，无法判断 {day}")

    # 未发布学年只有“工作日/周末”占位数据，没有寒/暑假标记
    if not any(t in (4, 5) for d, t in cal.items() if abs((d - day).days) <= 200):
        raise SJTUSemesterError(f"{day} 超出已发布校历范围，暂时无法判定学期")

    semesters = _semesters(cal, wstart, wend)
    return cal, semesters, _vacations(cal, wstart, wend), day


def get_semester(when: Union[None, str, date, datetime] = None) -> Optional[Semester]:
    """返回 when（默认今天）所在学期；若处于寒/暑假则返回 None。

    异常：
        SJTUSemesterError —— 网络失败，或该日期超出已发布校历
    """
    _, semesters, _, day = _resolve(when)
    return next((s for s in semesters if s.contains(day)), None)


def get_semester_start(when: Union[None, str, date, datetime] = None) -> date:
    """返回 when（默认今天）所在学期的起始日（校历第 1 周周一）。

    若 when 处于寒/暑假，返回下一学期的起始日。
    异常：
        SJTUSemesterError —— 网络失败、超出已发布校历，或其后已无学期数据
    """
    _, semesters, vacations, day = _resolve(when)
    current = next((s for s in semesters if s.contains(day)), None)
    if current:
        return current.start

    upcoming = [s for s in semesters if s.start > day]
    if upcoming:
        return upcoming[0].start

    vac = next((v for v in vacations if v.start <= day <= v.end), None)
    raise SJTUSemesterError(
        f"{day} 处于{'（' + vac.kind + '）' if vac else ''}假期，且其后没有可用的学期数据"
    )

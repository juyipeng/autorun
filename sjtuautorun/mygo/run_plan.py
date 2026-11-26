"""跑步计划执行器。

相对原版的改动（这些都是实打实的行为缺陷）：

* **距离超标**：原版 ``run()`` 里 ``break`` 只跳出 ``for`` 循环，跳出后仍然会
  执行 circular 的「回起点」那一段，于是最后一圈总会多跑一段；这里改为
  「先算剩余距离，最后一段按比例截断」；
* **定位随机化形同虚设**：原版 ``location_update_index >= random.randint(0, 9)``
  每次迭代都重新取随机数，而 ``index`` 恒为 0，使条件永远成立（等于每步都推送
  定位）；这里改为每步推送（与原版实际行为一致，但代码诚实、可读）；
* 插值不再用 ``np.interp`` 逐点调用（每次都要重新构造数组），改为直接线性插值；
* 计划文件、配速、距离等参数在构造时就校验，出错信息直接指出是哪个 yaml 字段。
"""

from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Iterator

from ..config import resolve_plan_path
from ..constants.custom_exceptions import ConfigError, RunStartError
from ..constants.image_templates import IMG
from ..utils.io import recursive_dict_update, yaml_to_dict
from ..utils.math_functions import calculate_geo_distance, interpolate_point

#: 支持的跑步模式
MODES = ("single_trip", "circular", "back-and-forth")

#: 默认的定位推送间隔（秒）
DEFAULT_UPDATE_INTERVAL = 0.25


def _as_number_pair(value, field: str, *, require_ordered: bool = False) -> tuple[float, float]:
    """把 ``[a, b]`` 解析成两个浮点数。

    Args:
        require_ordered: 为 True 时要求 ``a <= b``（例如 ``speed`` 区间）；
            途径点是 ``[经度, 纬度]``，经度通常大于纬度，不能加这个限制。
    """
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ConfigError(f"计划字段 {field} 必须是包含两个数字的列表，当前为 {value!r}")
    try:
        first, second = float(value[0]), float(value[1])
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"计划字段 {field} 必须是数字，当前为 {value!r}") from exc
    if require_ordered and first > second:
        raise ConfigError(f"计划字段 {field} 的下限不能大于上限: {value!r}")
    return first, second


class RunPlan:
    """按计划文件在模拟器里「跑」出指定距离。"""

    #: 「开始跑步」按钮的控件 id（交我办 3.4.3 的 RunningAct）
    START_BUTTON_ID = "btnStart"
    #: 交我办自带弹窗的确认按钮 id
    DIALOG_CONFIRM_ID = "tv_confirm"
    #: 等待「开始跑步」按钮出现的上限（秒）
    START_BUTTON_TIMEOUT = 60
    #: 上传失败时界面上可能出现的按钮/提示文案
    UPLOAD_RETRY_TEXTS = ("重新上传", "重新提交", "再次上传", "重试")
    #: 上传记录的接口路径（用来从 logcat 判断成功与否）
    UPLOAD_API = "api/running/result/upload"

    def __init__(self, timer, on_progress=None, on_ended=None):
        self.timer = timer
        self.config = timer.config
        self.logger = timer.logger
        self.on_progress = on_progress
        #: 长按结束之后立刻调用（用来把模拟器时间恢复成真实时间）
        self.on_ended = on_ended
        self._start_position = None
        #: 上传结果：True 成功 / False 失败 / None 未知
        self.upload_ok: bool | None = None
        self.plan_name = getattr(self.config, "plan", None)
        self.plan_args = self._load_plan_args()
        self._validate_plan_args()

        logger_plan = self.plan_name or "default"
        self.logger.info(
            f"已加载跑步计划: {logger_plan}（模式 {self.mode}，目标 {self.distance:.0f} m，"
            f"配速 {self.speed[0]}~{self.speed[1]} min/km）"
        )

    # ------------------------------------------------------------- 配置

    def _load_plan_args(self) -> dict:
        plan_root = Path(str(self.config.PLAN_ROOT))
        if not plan_root.is_dir():
            raise ConfigError(f"跑步计划目录不存在: {plan_root}")

        default_file = plan_root / "default.yaml"
        if not default_file.is_file():
            raise ConfigError(f"缺少默认跑步计划: {default_file}")
        plan_args = yaml_to_dict(default_file)

        plan_path = resolve_plan_path(plan_root, self.plan_name)
        if plan_path != default_file:
            plan_args = recursive_dict_update(plan_args, yaml_to_dict(plan_path))
        if not self.plan_name:
            self.logger.warning(f"未指定 plan，使用默认计划: {default_file}")
        return plan_args

    def _validate_plan_args(self) -> None:
        args = self.plan_args

        points = args.get("points")
        if not isinstance(points, (list, tuple)) or len(points) < 2:
            raise ConfigError("计划字段 points 至少需要两个途径点")
        normalized: list[tuple[float, float]] = []
        for index, point in enumerate(points):
            longitude, latitude = _as_number_pair(point, f"points[{index}]")
            if not -180 <= longitude <= 180:
                raise ConfigError(
                    f"计划字段 points[{index}] 的经度 {longitude} 超出 [-180, 180]；"
                    "途径点格式是 [经度, 纬度]，注意不要写反"
                )
            if not -90 <= latitude <= 90:
                raise ConfigError(
                    f"计划字段 points[{index}] 的纬度 {latitude} 超出 [-90, 90]；"
                    "途径点格式是 [经度, 纬度]，注意不要写反"
                )
            normalized.append((longitude, latitude))
        self.points = normalized

        self.mode = str(args.get("mode") or "single_trip").strip()
        if self.mode not in MODES:
            raise ConfigError(f"计划字段 mode 必须是 {MODES} 之一，当前为 {self.mode!r}")

        self.speed = _as_number_pair(args.get("speed", (3.4, 3.5)), "speed", require_ordered=True)
        if self.speed[0] <= 0:
            raise ConfigError("计划字段 speed 必须大于 0（单位 min/km）")

        try:
            self.distance = float(args.get("distance", 4000))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"计划字段 distance 必须是数字，当前为 {args.get('distance')!r}") from exc
        if self.distance <= 0:
            raise ConfigError("计划字段 distance 必须大于 0")

        try:
            self.locating_error = float(args.get("locating_error", 5))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"计划字段 locating_error 必须是数字，当前为 {args.get('locating_error')!r}") from exc
        if self.locating_error < 0:
            raise ConfigError("计划字段 locating_error 不能为负数")

        try:
            self.update_interval = float(args.get("update_interval", DEFAULT_UPDATE_INTERVAL))
        except (TypeError, ValueError) as exc:
            raise ConfigError(
                f"计划字段 update_interval 必须是数字，当前为 {args.get('update_interval')!r}"
            ) from exc
        if self.update_interval < 0:
            raise ConfigError("计划字段 update_interval 不能为负数")

    @property
    def close_on_finish(self) -> bool:
        emulator = getattr(self.config, "emulator", {}) or {}
        return bool(emulator.get("close_on_finish", True))

    # ------------------------------------------------------------- 主流程

    def prepare(self) -> None:
        """准备好开跑：移到起点，等「开始跑步」按钮出现。

        ⚠️ 这一步必须在**修改模拟器时间之前**完成。实测：把时间改成过去某一天
        之后再进入跑步页，交我办不会再放出「开始跑步」按钮（H5 那层的校验过不去）；
        而先用真实时间把按钮等出来、再改时间，按钮会一直保留。
        """
        self._move_to(self.points[0])
        self._start_position = self._wait_start_button()
        if self._start_position is None:
            raise RunStartError("找不到「开始跑步」按钮")

    def start_run(self) -> bool:
        """执行一次完整跑步：点开始 -> 跑 -> 结束。"""
        if getattr(self, "_start_position", None) is None:
            self.prepare()
        self._press_start_button()
        self.run()
        return self.end_run()

    def _move_to(self, point) -> None:
        """把模拟器虚拟定位移动到指定途径点。"""
        self.timer.change_location(point[0], point[1])

    def _press_start_button(self) -> None:
        """点掉开跑前的权限弹窗，再点「开始跑步」。

        注意：交我办的跑步页加载后会先弹「权限申请」（要连点 2~3 次「好的」），
        之后「开始跑步」按钮才会出现；点了按钮也可能因为倒计时/定位权限再弹一次。
        所以这里「找到按钮 → 点 → 确认进入跑步中」最多重试 3 轮。
        """
        for attempt in range(1, 4):
            position = getattr(self, "_start_position", None) or self._wait_start_button()
            if position is None:
                raise RunStartError("找不到「开始跑步」按钮")
            self.timer.click(*position)

            if self._wait_running(timeout=25) is not None:
                self.logger.info("已开始跑步")
                return
            self.logger.warning(f"点了「开始跑步」但还没进入跑步界面（第 {attempt}/3 次），重试")
            self._start_position = None
        raise RunStartError("点击「开始跑步」后没有进入跑步界面")

    def _wait_start_button(self):
        """等「开始跑步」按钮出现，期间不断点掉权限/提示弹窗。

        两种找法并用：

        * **界面树**（``btnStart`` / ``tv_confirm``）：最可靠。不依赖渲染是否已刷新，
          按钮改版也能认出来；
        * **图像模板**：界面树不可用时兜底（不同版本、或系统不允许 dump）。
        """
        deadline = time.time() + self.START_BUTTON_TIMEOUT
        while time.time() < deadline:
            nodes = self.timer.ui_nodes()
            if nodes:
                confirm = self.timer.find_node_center(self.DIALOG_CONFIRM_ID, nodes)
                if confirm is not None:
                    self.logger.debug("点掉弹窗（界面树 tv_confirm）")
                    self.timer.click(*confirm)
                    time.sleep(0.5)
                    continue

                start = self.timer.find_node_center(self.START_BUTTON_ID, nodes)
                if start is not None:
                    return start

            if self.timer.confirm(timeout=0.5):
                self.logger.debug("点掉弹窗（图标匹配）")
                continue

            position = self.timer.wait_image(IMG.run_image[1], timeout=0.5)
            if position is not None:
                return position
        return None

    def _wait_running(self, timeout: float = 20):
        """等待进入跑步状态（出现「暂停」按钮），期间继续处理弹窗。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.timer.confirm(timeout=0.3):
                self.logger.debug("已点击一个确认弹窗")
                continue
            position = self.timer.wait_image(IMG.run_image[2], timeout=0.7)
            if position is not None:
                return position
        return None

    # ------------------------------------------------------------- 跑步

    def run(self) -> float:
        """按计划跑完目标距离，返回实际累计距离。"""
        time.sleep(self.config.DELAY)
        target = self.distance
        total = 0.0
        next_milestone = 10.0
        self.logger.info(f"开始跑步，目标距离 {target:.0f} m")

        for start, end in self._route():
            if total >= target:
                break

            segment = self._segment_length(start, end)
            if segment <= 0:
                continue

            remaining = target - total
            if segment >= remaining:
                end = interpolate_point(start, end, remaining / segment)
                segment = remaining

            total += self._walk(start, end, segment)

            if self.on_progress is not None:
                self.on_progress(total, target)

            percent = total / target * 100
            if percent >= next_milestone:
                self.logger.info(f"进度: {total:.0f} / {target:.0f} m（{percent:.0f}%）")
                next_milestone = (percent // 10 + 1) * 10

        self.logger.info(f"跑步里程已达标: {total:.0f} m")
        return total

    def _route(self) -> Iterator[tuple[tuple[float, float], tuple[float, float]]]:
        """按模式不断产生相邻的两点（起点, 终点）。"""
        points = self.points
        while True:
            for index in range(len(points) - 1):
                yield points[index], points[index + 1]

            if self.mode == "circular":
                yield points[-1], points[0]
            elif self.mode == "back-and-forth":
                for index in range(len(points) - 1, 0, -1):
                    yield points[index], points[index - 1]
            else:  # single_trip
                return

    def _segment_length(self, start, end) -> float:
        return calculate_geo_distance(start[1], start[0], end[1], end[0])

    def _walk(self, start, end, distance: float) -> float:
        """从 start 匀速走到 end 并持续推送定位，返回走过的距离。"""
        interval = self.update_interval
        if interval > 0:
            pace = random.uniform(self.speed[0], self.speed[1])
            step_distance = 1000.0 * interval / (60.0 * pace)
            steps = max(1, int(round(distance / step_distance)))
        else:
            steps = 1

        jitter = 1e-6 * self.locating_error
        self.timer.change_location(*start)

        start_lon, start_lat = start
        delta_lon = end[0] - start_lon
        delta_lat = end[1] - start_lat

        for step in range(1, steps):
            began = time.perf_counter()
            fraction = step / steps
            longitude = start_lon + delta_lon * fraction
            latitude = start_lat + delta_lat * fraction
            if jitter:
                longitude += random.uniform(-jitter, jitter)
                latitude += random.uniform(-jitter, jitter)
            self.timer.change_location(longitude, latitude)
            self.logger.debug(f"定位: {longitude:.7f}, {latitude:.7f}")
            if interval > 0:
                elapsed = time.perf_counter() - began
                time.sleep(max(0.0, interval - elapsed))

        self.timer.change_location(*end)
        return distance

    # ------------------------------------------------------------- 结束

    def end_run(self) -> bool:
        """暂停 -> 长按结束 -> **立刻恢复真实时间** -> 处理上传弹窗 ->（可选）关闭模拟器。

        为什么要在长按结束之后马上恢复时间：结束动作完成后，客户端会
        ``POST https://pe.sjtu.edu.cn/api/running/result/upload`` 上传记录，
        此时模拟器时间还停在「过去的那一天」的话，这个 HTTPS 请求会因为
        ``timestamp check failed``（证书时间校验）而必然失败，界面上就是
        「上传失败」、跑步页随后也点不动了。
        """
        position = self.timer.wait_image(IMG.run_image[2], timeout=10)
        if position is None:
            self.logger.warning("没有找到暂停按钮，跳过自动结束流程")
            return False
        self.timer.click(*position)

        position = self.timer.wait_image(IMG.run_image[4], timeout=15)
        if position is None:
            self.logger.warning("没有找到结束按钮，跳过自动结束流程")
            return False

        # 清一下 logcat，方便结束之后靠日志判断上传到底成没成
        self.timer.shell_try("logcat -c")
        self.timer.long_tap(position[0], position[1], duration=5)
        self.logger.info("已按下「长按结束」，立刻恢复真实时间")

        self._restore_real_time()

        # 「确认 / 上传数据 / 完成」等弹窗
        self._dismiss_dialogs(rounds=10)

        # 上传失败时界面会出现「重新上传 / 重试」之类，点它再确认一轮
        if self._retry_upload():
            self._dismiss_dialogs(rounds=8)

        self.upload_ok = self._upload_succeeded()
        if self.upload_ok is True:
            self.logger.info("跑步记录已上传成功")
        elif self.upload_ok is False:
            self.logger.warning("跑步记录上传失败，需要稍后在交我办里手动补传")

        if not self.close_on_finish:
            self.logger.info("跑步已结束（按配置保留模拟器运行）")
            return True

        if self.timer.wait_image(IMG.start_image[3], timeout=10) is None:
            self.logger.warning("没有检测到跑步完成页面，暂不关闭模拟器")
            return False

        self.logger.info("跑步结束，正在关闭模拟器")
        self.timer.Windows.kill_android()
        return True

    # ------------------------------------------------------------- 结束后的收尾

    def _restore_real_time(self) -> None:
        """调用外部传进来的「恢复真实时间」回调。"""
        if self.on_ended is None:
            return
        try:
            self.on_ended()
        except Exception as exc:  # noqa: BLE001 - 恢复失败也要继续走后续流程
            self.logger.warning(f"恢复模拟器真实时间失败：{exc}")

    def _dismiss_dialogs(self, rounds: int = 10) -> None:
        """连续点掉确认/上传/完成之类的弹窗。"""
        for _ in range(rounds):
            if not self.timer.confirm(timeout=5):
                break

    def _retry_upload(self) -> bool:
        """界面上出现「重新上传 / 重试」时点它。"""
        for _ in range(3):
            nodes = self.timer.ui_nodes()
            for keyword in self.UPLOAD_RETRY_TEXTS:
                center = self.timer.find_node_center_by_text(keyword, nodes)
                if center is not None:
                    self.logger.info(f"点击「{keyword}」重试上传")
                    self.timer.click(*center)
                    time.sleep(1.0)
                    return True
            time.sleep(1.0)
        return False

    def _upload_succeeded(self) -> bool | None:
        """从 logcat 判断上传接口的结果。

        Returns:
            ``True`` 上传成功 / ``False`` 失败 / ``None`` 看不出来
        """
        pattern = f"{self.UPLOAD_API}|HTTP FAILED|SSLHandshake"
        text = self.timer.shell_try(f'logcat -d -t 500 | grep -E "{pattern}"') or ""
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines:
            return None

        # 找到最后一次「--> POST .../result/upload」，再看它后面的返回
        for index in range(len(lines) - 1, -1, -1):
            if self.UPLOAD_API in lines[index] and "-->" in lines[index]:
                for follow in lines[index + 1 : index + 12]:
                    if "<--" not in follow:
                        continue
                    if "200" in follow:
                        return True
                    if "FAILED" in follow or "SSL" in follow:
                        return False
                return None
        return None


__all__ = ["RunPlan", "MODES"]

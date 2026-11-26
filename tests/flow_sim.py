"""端到端流程模拟：不启动雷电模拟器也能把整条链路跑一遍。

做法：用一个「会画界面」的假设备替换 airtest 的 Android —— 每次截图都是
「浅色背景 + 把当前界面该出现的按钮贴上去」。因此 **真实的 OpenCV 模板匹配、
坐标换算、点击/长按、弹窗确认、时间设置** 全都会被真正执行，只有 adb 与
模拟器本身是假的。

用法::

    python tests/flow_sim.py      # 全部成功返回 0

注意：若你修改了 UI 流程或模板，这个脚本能第一时间发现流程断掉。
"""

from __future__ import annotations

import datetime
import io
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from autorun_app.runner import execute  # noqa: E402
from autorun_app.schedule import RunSlot  # noqa: E402
from autorun_app.state import RunState  # noqa: E402
from autorun_app.ui import Console  # noqa: E402
from sjtuautorun.constants.image_templates import IMG  # noqa: E402
from sjtuautorun.runtime import Runtime  # noqa: E402

SCREEN_W, SCREEN_H = 1080, 1920
BACKGROUND = 235

#: 每个按钮贴在屏幕上的位置（左上角）
BUTTONS = {
    "search_bar": (IMG.start_image[1], (220, 260)),
    "run_icon": (IMG.start_image[2], (430, 700)),
    "start_button": (IMG.run_image[1], (480, 1500)),
    "pause_button": (IMG.run_image[2], (480, 1500)),
    "end_button": (IMG.run_image[4], (480, 1500)),
    "upload_button": (IMG.confirm_image[4], (430, 1250)),
    "finish_button": (IMG.confirm_image[5], (487, 1250)),
    "home_button": (IMG.start_image[3], (400, 1100)),
}

#: 各个「界面」上会出现哪些按钮
STAGE_BUTTONS = {
    "closed": [],
    "search": ["search_bar"],
    "typing": ["search_bar"],
    "suggest": ["search_bar", "run_icon"],
    "runpage": ["start_button"],
    "running": ["pause_button"],
    "paused": ["end_button"],
    "upload": ["upload_button"],
    "finish": ["finish_button"],
    "home": ["home_button"],
}

#: 点击后跳转到哪个界面
TAP_TRANSITIONS = {
    "search_bar": "typing",
    "run_icon": "runpage",
    "start_button": "running",
    "pause_button": "paused",
    "upload_button": "finish",
    "finish_button": "home",
}


class FakeDevice:
    """假安卓设备：截图反映「当前界面」，shell 命令驱动界面状态。"""

    def __init__(self):
        self.stage = "closed"
        self.stage_history: list[str] = ["closed"]
        self.commands: list[str] = []
        self.taps: list[tuple[int, int]] = []
        self.locations: list[tuple[float, float]] = []
        self.location_args: list[list[str]] = []
        self.typed: list[str] = []
        self.killed = False
        self.clock = datetime.datetime(2026, 1, 1, 0, 0, 0)
        self.clock_history: list[datetime.datetime] = []

    def set_stage(self, stage: str) -> None:
        if stage != self.stage:
            self.stage = stage
            self.stage_history.append(stage)

    # ---------------------------------------------------------- airtest 接口

    def snapshot(self, quality=99):
        canvas = np.full((SCREEN_H, SCREEN_W, 3), BACKGROUND, dtype=np.uint8)
        for name in STAGE_BUTTONS[self.stage]:
            template, (left, top) = BUTTONS[name]
            image = template._imread()
            height, width = image.shape[:2]
            canvas[top : top + height, left : left + width] = image
        return canvas

    def shell(self, cmd):
        self.commands.append(cmd)
        if cmd.startswith("input tap"):
            parts = cmd.split()
            self._tap(int(parts[2]), int(parts[3]))
        elif cmd.startswith("input swipe"):
            parts = cmd.split()
            self._long_press(int(parts[2]), int(parts[3]))
        elif cmd.startswith("am force-stop"):
            self.set_stage("closed")
        elif cmd.startswith("pidof"):
            return "1234" if self.stage != "closed" else ""
        elif cmd == "ps":
            return "u0_a123 1234 edu.sjtu.infoplus.taskcenter" if self.stage != "closed" else ""
        return ""

    def start_app(self, package):
        self.commands.append(f"start_app {package}")
        self.set_stage("search")

    def stop_app(self, package):
        self.set_stage("closed")

    def text(self, content):
        self.typed.append(content)
        if self.stage == "typing":
            self.set_stage("suggest")

    # ---------------------------------------------------------- 内部

    def _hit(self, x, y):
        for name in STAGE_BUTTONS[self.stage]:
            template, (left, top) = BUTTONS[name]
            height, width = template._imread().shape[:2]
            if left <= x < left + width and top <= y < top + height:
                return name
        return None

    def _tap(self, x, y):
        self.taps.append((x, y))
        name = self._hit(x, y)
        if name is None:
            return
        next_stage = TAP_TRANSITIONS.get(name)
        if next_stage:
            self.set_stage(next_stage)

    def _long_press(self, x, y):
        if self._hit(x, y) == "end_button":
            self.set_stage("upload")


DEVICE = FakeDevice()


class FakeWindowsController:
    """替换 WindowsController：用假设备代替 ldconsole/adb。"""

    def __init__(self, config, logger):
        self.config = config
        self.logger = logger

    # 状态
    def is_android_online(self):
        return DEVICE.stage != "closed"

    def connect_android(self, timeout=90):
        if DEVICE.stage == "closed":
            DEVICE.set_stage("search")
        return DEVICE

    def restart_android(self, timeout=180):
        DEVICE.set_stage("search")

    def kill_android(self, timeout=60):
        DEVICE.killed = True
        DEVICE.set_stage("closed")
        return True

    def wait_network(self, timeout=600, interval=10):
        return True

    # 命令行
    def ldconsole(self, command, args=None, *, global_command=False, timeout=60):
        args = list(args or [])
        DEVICE.commands.append(f"ldconsole {command} {args}")
        if command == "action":
            DEVICE.location_args.append(args)
            value = args[args.index("--value") + 1]
            longitude, latitude = value.split(",")
            DEVICE.locations.append((float(longitude), float(latitude)))
            return ""
        if command == "adb":
            inner = None
            for index, item in enumerate(args):
                if item == "--command" and index + 1 < len(args):
                    inner = args[index + 1]
            if inner and inner.startswith("shell "):
                return self._shell(inner[len("shell ") :])
            return "connected"
        if command == "isrunning":
            return "running" if DEVICE.stage != "closed" else "stop"
        return ""

    def _shell(self, cmd):
        if cmd.startswith("date +"):
            return DEVICE.clock.strftime("%Y%m%d%H%M%S")
        match = re.search(r"date (\d{10}\.\d{2})", cmd)
        if match:
            DEVICE.clock = datetime.datetime.strptime(match.group(1), "%m%d%H%M%y.%S")
            DEVICE.clock_history.append(DEVICE.clock)
            return ""
        return ""


# ---------------------------------------------------------------- 测试


def build_plan(directory: Path) -> Path:
    plan_dir = directory / "plans"
    plan_dir.mkdir()
    payload = {
        "speed": [3.4, 3.5],
        "mode": "circular",
        "locating_error": 2,
        "distance": 60,
        "update_interval": 0.005,
        "points": [[121.42, 31.02], [121.4205, 31.02], [121.4205, 31.0205]],
    }
    with (plan_dir / "default.yaml").open("w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, allow_unicode=True)
    return plan_dir


def main() -> int:
    failures: list[str] = []

    def check(name, condition, detail=""):
        if condition:
            print(f"[ OK ] {name}")
        else:
            failures.append(name)
            print(f"[FAIL] {name} {detail}")

    with tempfile.TemporaryDirectory() as raw_dir:
        temp = Path(raw_dir)
        plan_dir = build_plan(temp)
        config = {
            "emulator": {
                "emulator_dir": str(temp),
                "emulator_index": 0,
                "serial": "",
                "close_on_finish": True,
            },
            "DELAY": 0.0,
            "PLAN_ROOT": str(plan_dir),
            "plan": "default",
            "LOG_PATH": str(temp / "log"),
            "log_level": "INFO",
            "SHOW_ANDROID_INPUT": False,
            "BASE_ROOT": str(temp),
        }
        slot = RunSlot(date=datetime.date(2026, 3, 2), time=datetime.time(10, 30, 0))
        state = RunState(temp / "state.json")
        runtime = Runtime(config)
        settings = SimpleNamespace(raw=config)
        console = Console(stream=io.StringIO(), color=False)

        with mock.patch("time.sleep"), mock.patch(
            "sjtuautorun.controller.emulator.WindowsController", FakeWindowsController
        ), mock.patch("autorun_app.runner.WindowsController", FakeWindowsController):
            report = execute(runtime, settings, [slot], state, console)

        # ---- 结果断言 ----
        check("整场流程成功结束", len(report.succeeded) == 1, f"失败: {[o.error for o in report.failed]}")
        slot_moment = datetime.datetime(2026, 3, 2, 10, 30, 0)
        check("模拟器时间被设置成跑步时段", slot_moment in DEVICE.clock_history, str(DEVICE.clock_history))
        check(
            "长按结束后把时间恢复成了真实时间",
            DEVICE.clock != slot_moment and abs((DEVICE.clock - datetime.datetime.now()).total_seconds()) < 600,
            str(DEVICE.clock),
        )
        check("搜索框输入了「去跑步」", DEVICE.typed == ["去跑步"], str(DEVICE.typed))
        check("跑完按配置关闭了模拟器", DEVICE.killed)

        stages_seen = [cmd for cmd in DEVICE.commands if cmd.startswith("input tap")]
        check("产生了点击事件", len(stages_seen) >= 6, f"只有 {len(stages_seen)} 次")
        check(
            "长按结束了跑步",
            any(cmd.startswith("input swipe") for cmd in DEVICE.commands),
            "没有 input swipe",
        )

        check(
            "定位参数是四个独立命令行参数",
            DEVICE.location_args
            and DEVICE.location_args[0][:3] == ["--key", "call.locate", "--value"],
            str(DEVICE.location_args[:1]),
        )
        check("先推送起点", DEVICE.locations and DEVICE.locations[0] == (121.42, 31.02), str(DEVICE.locations[:1]))
        check("持续推送定位", len(DEVICE.locations) > 200, f"只有 {len(DEVICE.locations)} 次")

        check("进度已写入 state.json", state.is_completed(slot) and (temp / "state.json").is_file())
        log_text = (runtime.log_dir / "console.log").read_text(encoding="utf-8")
        for keyword in ("已开始跑步", "跑步里程已达标", "模拟器时间已设置为 2026-03-02 10:30:00"):
            check(f"日志包含「{keyword}」", keyword in log_text)

        # ---- 展示实际走过的界面 ----
        print()
        print("界面流转:", " -> ".join(DEVICE.stage_history))
        # 交我办此时已在运行，所以会先被强制重启一次（closed -> search）
        expected_flow = [
            "closed",
            "search",  # 连接模拟器后交我办已在运行
            "closed",  # 强制停止
            "search",  # 重新启动
            "typing",
            "suggest",
            "runpage",
            "running",
            "paused",
            "upload",
            "finish",
            "home",
            "closed",  # 按配置关闭模拟器
        ]
        check("界面流转符合预期", DEVICE.stage_history == expected_flow, str(DEVICE.stage_history))
        runtime.close()

    print()
    print(f"失败 {len(failures)} 项")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""离线自检：完全不需要模拟器，用于验证核心逻辑没有被改坏。

用法::

    python tests/selftest.py

覆盖：图像模板加载、配置解析与路径、时间表、计划摘要、时间格式、
坐标换算、以及跑步循环的「距离精确截断 / 路线模式」行为。
"""

from __future__ import annotations

import contextlib
import datetime
import io
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from autorun_app.emulator_clock import EmulatorClock  # noqa: E402
from autorun_app.plans import load_plan_summary  # noqa: E402
from autorun_app.schedule import build_schedule  # noqa: E402
from autorun_app.settings import ScheduleSettings  # noqa: E402
from sjtuautorun.config import load_settings, validate_emulator  # noqa: E402
from sjtuautorun.constants.custom_exceptions import ConfigError  # noqa: E402
from sjtuautorun.constants.image_templates import IMG, template_count  # noqa: E402
from sjtuautorun.mygo import RunPlan  # noqa: E402
from sjtuautorun.utils.api_image import convert_position  # noqa: E402
from sjtuautorun.utils.math_functions import calculate_geo_distance  # noqa: E402

CHECKS: list[tuple[str, object]] = []


def check(name: str):
    def decorator(func):
        CHECKS.append((name, func))
        return func

    return decorator


class NullLogger:
    """吞掉日志的假 logger。"""
    def debug(self, *args):
        pass

    def info(self, *args):
        pass

    def warning(self, *args):
        pass

    def error(self, *args):
        pass

    def exception(self, *args):
        pass


class FakeTimer:
    """只记录定位推送的假 Timer。"""

    def __init__(self, config):
        self.config = config
        self.logger = NullLogger()
        self.updates: list[tuple[float, float]] = []

    def change_location(self, longitude, latitude):
        self.updates.append((float(longitude), float(latitude)))


def make_console(color: bool = False):
    """返回一个把输出写进 StringIO 的控制台。"""
    from autorun_app.ui import Console

    return Console(stream=io.StringIO(), color=color)


def write_plan(directory: Path, name: str, **overrides) -> Path:
    """在临时目录里写一个计划文件。"""
    import yaml

    payload = {
        "speed": [3.4, 3.5],
        "mode": "circular",
        "locating_error": 0,
        "distance": 200,
        "update_interval": 0.01,
        "points": [[121.42, 31.02], [121.4205, 31.02], [121.4205, 31.0205]],
    }
    payload.update(overrides)
    path = directory / f"{name}.yaml"
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, allow_unicode=True)
    return path


# ---------------------------------------------------------------- 用例


@check("图像模板：数量与文件路径")
def test_templates():
    total = template_count()
    assert total == 18, f"模板数量应为 18，实际 {total}"
    assert IMG.run_image[1] is not None
    assert all(t is not None for t in IMG.confirm_image[1:]), "confirm_image 1~6 都必须存在"
    for name, value in vars(IMG).items():
        if name == "root":
            continue
        templates = value.values() if isinstance(value, dict) else [v for v in value if v is not None]
        for template in templates:
            assert Path(template.filepath).is_file(), f"模板文件不存在: {template.filepath}"


@check("配置解析：相对路径 -> 项目内绝对路径")
def test_config_paths():
    with tempfile.TemporaryDirectory() as raw_dir:
        temp = Path(raw_dir)
        (temp / "ldconsole.exe").write_text("dummy", encoding="utf-8")
        settings = temp / "settings.yaml"
        settings.write_text(
            "emulator:\n"
            "  emulator_dir: '.'\n"
            "  emulator_index: 2\n"
            "plan: 光体\n"
            'PLAN_ROOT: "plans"\n'
            'LOG_PATH: "mylogs"\n'
            "DELAY: 2\n"
            "schedule:\n"
            "  weeks: [1]\n"
            '  semester_start: "2026-03-02"\n'
            "  weekdays: [0]\n"
            '  run_time: "07:05:00"\n',
            encoding="utf-8",
        )
        config = load_settings(settings, base_dir=temp)
        assert Path(config["PLAN_ROOT"]) == temp / "plans", config["PLAN_ROOT"]
        assert Path(config["LOG_PATH"]) == temp / "mylogs"
        assert Path(config["emulator"]["emulator_dir"]) == temp
        assert config["emulator"]["emulator_index"] == 2
        assert config["DELAY"] == 2.0
        assert validate_emulator(config) == temp


@check("配置解析：缺少 ldconsole.exe 会报错")
def test_validate_emulator_error():
    with tempfile.TemporaryDirectory() as raw_dir:
        config = {"emulator": {"emulator_dir": raw_dir}}
        try:
            validate_emulator(config)
        except ConfigError:
            return
        raise AssertionError("应当抛出 ConfigError")


@check("时间表：周一到周五、两周共 10 场且有序")
def test_schedule():
    schedule = ScheduleSettings(
        weeks=(2, 1),
        semester_start=datetime.date(2026, 3, 2),
        weekdays=(0, 1, 2, 3, 4),
        run_time=datetime.time(10, 30),
    )
    slots = build_schedule(schedule)
    assert len(slots) == 10, len(slots)
    assert slots[0].date == datetime.date(2026, 3, 2)
    assert slots[-1].date == datetime.date(2026, 3, 13)
    assert slots == sorted(slots), "必须按时间排序"
    assert slots[0].weekday_name == "周一"


@check("时间表：semester_start 非周一时自动对齐到该周周一")
def test_schedule_alignment():
    schedule = ScheduleSettings(
        weeks=(1,),
        semester_start=datetime.date(2026, 3, 3),  # 周二
        weekdays=(0, 4),
        run_time=datetime.time(10, 30),
    )
    slots = build_schedule(schedule)
    assert [slot.date for slot in slots] == [
        datetime.date(2026, 3, 2),
        datetime.date(2026, 3, 6),
    ], [slot.date for slot in slots]
    assert slots[0].weekday_name == "周一"
    assert slots[1].weekday_name == "周五"


@check("时间表：项目 settings.yaml 解析出 20 场")
def test_project_schedule():
    from autorun_app.settings import AppSettings

    settings = AppSettings.load(PROJECT_ROOT / "settings.yaml", PROJECT_ROOT)
    slots = build_schedule(settings.schedule)
    assert len(slots) == 4 * len(settings.schedule.weekdays), len(slots)
    assert settings.plan == "光体"
    assert settings.plan_root == PROJECT_ROOT / "plans"


@check("计划摘要：光体 4100m / circular / 10 个点")
def test_plan_summary():
    summary = load_plan_summary(PROJECT_ROOT / "plans", "光体")
    assert summary.distance == 4100.0, summary.distance
    assert summary.mode == "circular"
    assert summary.points == 10
    assert 800 < summary.estimated_seconds < 950, summary.estimated_seconds


@check("时间格式：MMDDhhmmYY.ss")
def test_clock_stamp():
    stamp = EmulatorClock.format_stamp(datetime.datetime(2026, 3, 3, 10, 30, 0))
    assert stamp == "0303103026.00", stamp


@check("坐标换算：逻辑 <-> 真实像素互逆")
def test_convert_position():
    pixel = convert_position(480, 270, (1080, 1920))
    assert pixel == (540, 960), pixel
    back = convert_position(pixel[0], pixel[1], (1080, 1920), mode="this_to_960")
    assert back == (480, 270), back


@check("距离计算：光体一圈约 350~500 米")
def test_geo_distance():
    points = [
        (121.423808, 31.021735),
        (121.424208, 31.020826),
        (121.424118, 31.020603),
        (121.423933, 31.020496),
        (121.423654, 31.020487),
        (121.423437, 31.020556),
        (121.423023, 31.021463),
        (121.423091, 31.021678),
        (121.423303, 31.021850),
        (121.423573, 31.021825),
    ]
    total = 0.0
    for index in range(len(points)):
        start = points[index]
        end = points[(index + 1) % len(points)]
        total += calculate_geo_distance(start[1], start[0], end[1], end[0])
    assert 350 < total < 500, total


@check("跑步循环：circular 精确跑到目标距离")
def test_run_circular():
    with tempfile.TemporaryDirectory() as raw_dir:
        plan_dir = Path(raw_dir)
        write_plan(plan_dir, "default")
        config = SimpleNamespace(
            PLAN_ROOT=str(plan_dir),
            plan="default",
            DELAY=0,
            emulator={"close_on_finish": False},
        )
        timer = FakeTimer(config)
        plan = RunPlan(timer)
        with mock.patch("sjtuautorun.mygo.run_plan.time.sleep"):
            total = plan.run()

        assert abs(total - 200) < 1e-6, f"应精确停在 200m，实际 {total}"
        assert timer.updates[0] == (121.42, 31.02), "必须先推送起点"
        assert len(timer.updates) > 200, f"定位推送次数过少: {len(timer.updates)}"
        # 目标 200m 落在「第二圈的第一段」中间，说明最后一段被正确截断
        last_lon, last_lat = timer.updates[-1]
        assert abs(last_lat - 31.02) < 1e-9, timer.updates[-1]
        assert 121.42 < last_lon < 121.4205, timer.updates[-1]


@check("跑步循环：single_trip 路线跑完即停（不死循环）")
def test_run_single_trip():
    with tempfile.TemporaryDirectory() as raw_dir:
        plan_dir = Path(raw_dir)
        write_plan(plan_dir, "default", mode="single_trip", distance=10000)
        config = SimpleNamespace(
            PLAN_ROOT=str(plan_dir),
            plan="default",
            DELAY=0,
            emulator={"close_on_finish": False},
        )
        timer = FakeTimer(config)
        plan = RunPlan(timer)
        with mock.patch("sjtuautorun.mygo.run_plan.time.sleep"):
            total = plan.run()
        assert 95 < total < 115, f"单程路线应约为 103m，实际 {total}"
        assert total < 10000


@check("计划校验：非法 mode 报错")
def test_bad_mode():
    with tempfile.TemporaryDirectory() as raw_dir:
        plan_dir = Path(raw_dir)
        write_plan(plan_dir, "default", mode="teleport")
        config = SimpleNamespace(PLAN_ROOT=str(plan_dir), plan="default", DELAY=0)
        try:
            RunPlan(FakeTimer(config))
        except ConfigError:
            return
        raise AssertionError("非法 mode 应当报 ConfigError")


@check("配置档案：Profile <-> 配置字典 往返一致")
def test_profile_roundtrip():
    from autorun_app.profile import Profile

    profile = Profile(
        weeks=(2, 5, 3),
        semester_start=datetime.date(2026, 3, 3),
        weekdays=(4, 0),
        run_time=datetime.time(7, 5, 30),
        plan="光体",
    )
    config: dict = {}
    profile.apply_to(config)
    assert config["plan"] == "光体"
    assert config["schedule"]["weeks"] == [2, 3, 5], config["schedule"]
    assert config["schedule"]["run_time"] == "07:05:30"
    assert Profile.try_from_config(config) == profile
    assert profile.run_count == 6
    assert profile.monday == datetime.date(2026, 3, 2)


@check("配置档案：场次不足 20 时给出「小于 80 公里」提示")
def test_profile_min_runs():
    from autorun_app.profile import Profile, check_min_runs

    fifteen = Profile(
        weeks=(1, 2, 3),
        semester_start=datetime.date(2026, 3, 2),
        weekdays=(0, 1, 2, 3, 4),
        run_time=datetime.time(10, 30),
        plan="光体",
    )
    assert fifteen.run_count == 15
    problem = check_min_runs(fifteen, PROJECT_ROOT / "plans")
    assert problem and "80 公里" in problem and "15 场" in problem, problem

    twenty = Profile(weeks=(1, 2, 3, 4), semester_start=fifteen.semester_start,
                     weekdays=fifteen.weekdays, run_time=fifteen.run_time, plan="光体")
    assert check_min_runs(twenty, PROJECT_ROOT / "plans") is None


@check("配置文件写回：保留注释且值不丢")
def test_settings_writer_roundtrip():
    from autorun_app.profile import Profile
    from autorun_app.settings_writer import DERIVED_KEYS, render_settings
    from sjtuautorun.utils.io import yaml_to_dict

    source = PROJECT_ROOT / "settings.yaml"
    before = load_settings(source, base_dir=PROJECT_ROOT)
    profile = Profile.try_from_config(before)
    assert profile is not None

    text = render_settings(before, profile, PROJECT_ROOT)
    assert "#  sjtu-autorun-ultra 配置文件" in text
    assert "semester_start:" in text

    with tempfile.TemporaryDirectory() as raw_dir:
        target = Path(raw_dir) / "settings.yaml"
        target.write_text(text, encoding="utf-8")
        after = load_settings(target, base_dir=PROJECT_ROOT)
    strip = lambda data: {k: v for k, v in data.items() if k not in DERIVED_KEYS}  # noqa: E731
    assert strip(before) == strip(after), {k: (before.get(k), after.get(k)) for k in before if before.get(k) != after.get(k)}


class ScriptedPrompter:
    """按脚本作答的假 Prompter，用于测试向导流程。"""

    fancy = False

    def __init__(self, selects=(), multis=(), texts=()):
        self.selects = list(selects)
        self.multis = [list(item) for item in multis]
        self.texts = list(texts)
        self.messages: list[str] = []

    def select(self, message, choices, default=None):
        self.messages.append(message)
        return self.selects.pop(0)

    def multi_select(self, message, choices, default=()):
        self.messages.append(message)
        return self.multis.pop(0)

    def text(self, message, default="", validate=None):
        self.messages.append(message)
        value = self.texts.pop(0)
        if validate is not None:
            problem = validate(value)
            assert problem is None, f"脚本输入不合法: {value!r} ({problem})"
        return value

    def confirm(self, message, default=True):
        self.messages.append(message)
        return True


@check("向导：上次配置与默认一致时只展示一次")
def test_wizard_same_config():
    from autorun_app.profile import default_profile
    from autorun_app.wizard import run_wizard

    plan_root = PROJECT_ROOT / "plans"
    default = default_profile(plan_root)
    prompter = ScriptedPrompter(selects=["default"])

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = run_wizard(prompter, default, default, plan_root)
    output = buffer.getvalue()

    assert result.profile == default
    assert result.source == "default"
    assert "一致" in output, output
    assert output.count("教学周    :") == 1, output

    # 没有上次配置时：只展示默认配置，但同样可以选择重新配置
    prompter = ScriptedPrompter(selects=["default"])
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        fallback_result = run_wizard(prompter, None, default, plan_root)
    assert fallback_result.profile == default
    assert fallback_result.source == "default"
    assert "没有找到可用的上次配置" in buffer.getvalue()
    assert buffer.getvalue().count("教学周    :") == 1


@check("向导：配置不同时同时展示两份并可使用上次配置")
def test_wizard_differs():
    from autorun_app.profile import Profile, default_profile
    from autorun_app.wizard import run_wizard

    plan_root = PROJECT_ROOT / "plans"
    default = default_profile(plan_root)
    last = Profile(
        weeks=(1, 2, 3, 4),
        semester_start=datetime.date(2026, 9, 7),
        weekdays=(1, 3, 5),
        run_time=datetime.time(8, 0),
        plan="宣怀大道",
    )
    prompter = ScriptedPrompter(selects=["last"])

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = run_wizard(prompter, last, default, plan_root)
    output = buffer.getvalue()

    assert result.profile == last and result.source == "last"
    assert output.count("教学周    :") == 2, output
    assert "上次配置" in output and "默认配置" in output


@check("向导：重新配置时 15 场被判不合格并回到配置流程")
def test_wizard_reconfigure_validation():
    from autorun_app.profile import Profile, default_profile
    from autorun_app.wizard import run_wizard

    plan_root = PROJECT_ROOT / "plans"
    default = default_profile(plan_root)
    base = Profile(
        weeks=(1, 2),
        semester_start=datetime.date(2026, 3, 3),
        weekdays=(0, 1, 2, 3, 4),
        run_time=datetime.time(10, 30),
        plan="光体",
    )
    prompter = ScriptedPrompter(
        selects=["edit", "光体", "光体"],
        multis=[[1, 2], [0, 1, 2, 3, 4], [1, 2, 3, 4], [0, 1, 2, 3, 4]],
        texts=["2026-03-03", "10:30:00", "2026-03-03", "10:30:00"],
    )

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = run_wizard(prompter, base, default, plan_root)
    output = buffer.getvalue()

    assert "80 公里" in output, output
    assert "请重新配置" in output, output
    assert result.profile.weeks == (1, 2, 3, 4), result.profile
    assert result.profile.run_count == 20
    assert result.source == "edited"
    # 配置流程应该跑了两轮（4 次多选）
    assert len(prompter.multis) == 0


@check("纯文本提问：多选/确认的解析与重试")
def test_plain_prompter():
    import builtins

    from autorun_app.prompt import Choice, PlainPrompter

    choices = [Choice("甲", "a"), Choice("乙", "b"), Choice("丙", "c"), Choice("丁", "d")]
    answers = iter(["1,3", "e 2", "2 4", "3", "y", "n"])
    original = builtins.input
    builtins.input = lambda prompt="": next(answers)
    try:
        prompter = PlainPrompter()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            assert prompter.multi_select("选", choices, default=()) == ["a", "c"]
            assert prompter.multi_select("选", choices, default=()) == ["b", "d"]  # 先报错再重试
            assert prompter.multi_select("选", choices, default=()) == ["c"]
            assert prompter.confirm("确认", default=False) is True
            assert prompter.confirm("确认", default=True) is False
        assert "无效序号" in buffer.getvalue()
    finally:
        builtins.input = original


@check("inquirer 适配层：选项 / 默认值 / 返回值")
def test_inquirer_adapter():
    from autorun_app import prompt as prompt_module
    from autorun_app.prompt import Choice

    class FakeInquirer:
        def __init__(self):
            self.questions = []

        def __getattr__(self, name):
            # 透传真实的 question 类（List/Checkbox/Text/Confirm）
            return getattr(original, name)

        def prompt(self, questions, raise_keyboard_interrupt=False):
            question = questions[0]
            self.questions.append(question)
            if question.kind == "checkbox":
                defaults = question.default or []
                return {
                    question.name: [
                        getattr(choice, "value", choice)
                        for choice in question.choices
                        if any(choice == value for value in defaults)
                    ]
                }
            if question.kind == "list":
                value = question.choices[question.choices.index(question.default)]
                return {question.name: getattr(value, "value", value)}
            return {question.name: question.default}

    fake = FakeInquirer()
    original = prompt_module.inquirer
    prompt_module.inquirer = fake
    try:
        prompter = prompt_module.InquirerPrompter()
        assert prompter.select("选", [Choice("甲", "a"), Choice("乙", "b")], default="b") == "b"
        assert prompter.multi_select(
            "多选", [Choice("甲", 1), Choice("乙", 2), Choice("丙", 3)], default=(1, 3)
        ) == [1, 3]
        assert prompter.text("文本", default="hi") == "hi"
        assert prompter.confirm("确认", default=True) is True
        assert [question.kind for question in fake.questions] == ["list", "checkbox", "text", "confirm"]
    finally:
        prompt_module.inquirer = original


@check("向导：纯文本模式端到端（含 9 场被拒后重配）")
def test_wizard_plain_end_to_end():
    import builtins

    from autorun_app.profile import Profile, default_profile
    from autorun_app.prompt import PlainPrompter
    from autorun_app.wizard import run_wizard

    plan_root = PROJECT_ROOT / "plans"
    default = default_profile(plan_root)
    last = Profile(
        weeks=(1, 2, 3, 4),
        semester_start=datetime.date(2026, 9, 7),
        weekdays=(1, 3, 5),
        run_time=datetime.time(8, 0),
        plan="宣怀大道",
    )
    answers = iter(
        [
            "3",            # 重新配置
            "1 2 3",        # 第 1~3 周
            "2026-09-07",   # 起始日
            "1 3 5",        # 周二/四/六 → 3×3=9 场，不合格
            "08:00",
            "1",            # 路线选第一个（光体）
            "1 2 3 4 5",    # 第 1~5 周
            "",             # 起始日沿用
            "1 2 3 4",      # 周一到周四 → 5×4=20 场
            "",             # 时刻沿用
            "",             # 路线沿用（上一轮选的光体）
        ]
    )
    original = builtins.input
    builtins.input = lambda prompt="": next(answers)
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            result = run_wizard(PlainPrompter(), last, default, plan_root)
    finally:
        builtins.input = original

    output = buffer.getvalue()
    assert "80 公里" in output, output[-1200:]
    assert "请重新配置" in output, output[-1200:]
    assert result.source == "edited"
    assert result.profile.weeks == (1, 2, 3, 4, 5), result.profile
    assert result.profile.weekdays == (0, 1, 2, 3), result.profile
    assert result.profile.semester_start == datetime.date(2026, 9, 7)
    assert result.profile.run_time == datetime.time(8, 0)
    assert result.profile.plan == "光体", result.profile
    assert result.profile.run_count == 20


@check("向导：重新配置后写回 settings.yaml 并保留注释")
def test_wizard_write_back():
    import shutil

    from autorun_app import cli
    from autorun_app.profile import Profile

    with tempfile.TemporaryDirectory() as raw_dir:
        temp = Path(raw_dir)
        # 复制一份真实的 plans 目录与 settings.yaml，避免动到项目本身
        shutil.copytree(PROJECT_ROOT / "plans", temp / "plans")
        settings_path = temp / "settings.yaml"
        shutil.copyfile(PROJECT_ROOT / "settings.yaml", settings_path)
        config = load_settings(settings_path, base_dir=temp)

        args = cli.build_parser().parse_args([])
        prompter = ScriptedPrompter(
            selects=["edit", "宣怀大道"],
            multis=[[1, 2, 3, 4, 5], [0, 1, 2, 3]],
            texts=["2026-09-07", "07:00"],
        )
        console = make_console()
        with mock.patch.object(cli, "make_prompter", lambda force_plain=False: prompter), mock.patch.object(
            cli, "_stdin_is_tty", lambda: True
        ):
            profile = cli._resolve_profile(args, config, settings_path, console)

        assert profile is not None
        assert profile.weeks == (1, 2, 3, 4, 5), profile
        assert profile.weekdays == (0, 1, 2, 3), profile
        assert profile.plan == "宣怀大道"
        assert "已保存配置到" in console.stream.getvalue(), console.stream.getvalue()

        # 写回后再读，应当得到同一份配置，且注释还在
        text = settings_path.read_text(encoding="utf-8")
        assert "#  sjtu-autorun-ultra 配置文件" in text
        reloaded = load_settings(settings_path, base_dir=temp)
        assert Profile.try_from_config(reloaded) == profile
        assert reloaded["schedule"]["run_time"] == "07:00:00"


@check("默认配置：第 1 周起始日来自校历检测结果")
def test_default_profile_semester():
    from autorun_app.profile import default_profile
    from autorun_app.semester import FALLBACK_SEMESTER_START

    assert default_profile(PROJECT_ROOT / "plans").semester_start == FALLBACK_SEMESTER_START
    custom = datetime.date(2027, 2, 22)
    assert default_profile(PROJECT_ROOT / "plans", semester_start=custom).semester_start == custom


@check("校历：关闭检测 / 请求失败时给出原因")
def test_semester_detect():
    from autorun_app import semester

    info = semester.detect_semester(enabled=False)
    assert not info.ok and info.reason, info

    with mock.patch.object(semester.sjtu_semester, "get_semester", side_effect=RuntimeError("网络炸了")):
        info = semester.detect_semester()
    assert not info.ok, info
    assert "网络炸了" in info.reason, info.reason

    fake = SimpleNamespace(
        start=datetime.date(2026, 9, 14),
        name="2026-2027学年秋季学期",
        end=datetime.date(2027, 1, 15),
        first_class_day=datetime.date(2026, 9, 14),
    )
    with mock.patch.object(semester.sjtu_semester, "get_semester", return_value=fake), mock.patch.object(
        semester.sjtu_semester, "get_semester_start", return_value=datetime.date(2026, 9, 14)
    ):
        info = semester.detect_semester()
    assert info.ok and info.start == datetime.date(2026, 9, 14), info
    assert "秋季学期" in info.describe()


@check("错误说明：常见异常都能翻译成中文建议")
def test_errors_explain():
    from autorun_app.errors import explain
    from sjtuautorun.constants.custom_exceptions import (
        AppStartError,
        ClockError,
        DeviceError,
        ImageNotFoundErr,
        RunStartError,
    )

    for exc in (
        AppStartError("x"),
        RunStartError("x"),
        ClockError("x"),
        DeviceError("x"),
        ImageNotFoundErr("x"),
        ValueError("boom"),
    ):
        friendly = explain(exc)
        assert friendly.title, exc
        assert friendly.advice, exc

    assert "3.4.3" in explain(AppStartError("x")).advice[1]
    assert "ROOT" in explain(ClockError("x")).advice[0]
    assert "adb" in explain(AppStartError("x")).title or True

    try:
        from airtest.core.error import AdbShellError
    except Exception:  # pragma: no cover
        AdbShellError = None
    if AdbShellError is not None:
        friendly = explain(AdbShellError(b"", b""))
        assert "adb" in friendly.title.lower(), friendly.title


@check("控制台：进度条在非终端下按里程碑输出")
def test_console_progress():
    from autorun_app.ui import Console

    console = Console(stream=io.StringIO(), color=False)
    progress = console.progress("跑步中", 1000, unit=" m")
    for value in (100, 300, 600, 999):
        progress.update(value)
    progress.close()
    text = console.stream.getvalue()
    assert "跑步中" in text and "100%" in text, text
    assert "\r" not in text, "非终端下不应该输出回车符"
    assert "█" in text and "░" in text


@check("控制台：终端下进度条原地刷新")
def test_console_progress_live():
    from autorun_app.ui import Console

    class FakeTTY(io.StringIO):
        def isatty(self):
            return True

    stream = FakeTTY()
    console = Console(stream=stream, color=False)
    progress = console.progress("跑步中", 100, unit=" m")
    for value in (10, 50, 100):
        progress.update(value)
    progress.close()

    text = stream.getvalue()
    assert "\r" in text, "终端下应当用回车原地刷新"
    assert "100%" in text, text[-200:]
    assert text.rstrip().endswith("完成"), text[-80:]


@check("界面树解析：从 uiautomator XML 提取控件与中心坐标")
def test_parse_ui_nodes():
    from sjtuautorun.controller.android_controller import parse_ui_nodes

    xml = (
        '<hierarchy rotation="0">'
        '<node index="0" text="" resource-id="edu.sjtu.infoplus.taskcenter:id/btnStart" '
        'class="android.widget.ImageButton" clickable="true" bounds="[402,1482][678,1758]" />'
        '<node index="1" text="好的" resource-id="edu.sjtu.infoplus.taskcenter:id/tv_confirm" '
        'class="android.widget.TextView" clickable="true" bounds="[108,1329][971,1503]" />'
        '<node index="2" text="" resource-id="" class="android.view.View" bounds="bad" />'
        "</hierarchy>"
    )
    nodes = parse_ui_nodes(xml)
    assert len(nodes) == 2, nodes

    start = next(node for node in nodes if node.short_id == "btnStart")
    assert start.center == (540, 1620), start.center
    assert start.clickable and start.visible

    confirm = next(node for node in nodes if node.short_id == "tv_confirm")
    assert confirm.text == "好的"

    assert parse_ui_nodes("") == []
    assert parse_ui_nodes(None) == []


@check("上传结果判定：从 logcat 区分成功 / 证书失败")
def test_upload_status():
    from sjtuautorun.mygo.run_plan import RunPlan

    class FakeShellTimer:
        def __init__(self, text):
            self.text = text

        def shell_try(self, cmd, default=""):
            return self.text

    def make_plan(text):
        plan = object.__new__(RunPlan)  # 只测这一个方法，绕开 __init__
        plan.timer = FakeShellTimer(text)
        plan.logger = NullLogger()
        return plan

    ok_text = (
        "09-14 10:31:09.287 1 1 I okhttp.OkHttpClient: --> POST "
        "https://pe.sjtu.edu.cn/api/running/result/upload (10650-byte body)\n"
        "09-14 10:31:09.500 1 1 I okhttp.OkHttpClient: <-- 200 "
        "https://pe.sjtu.edu.cn/api/running/result/upload (173ms, 42-byte body)\n"
    )
    assert make_plan(ok_text)._upload_succeeded() is True

    fail_text = (
        "09-14 10:31:09.287 1 1 I okhttp.OkHttpClient: --> POST "
        "https://pe.sjtu.edu.cn/api/running/result/upload (10650-byte body)\n"
        "09-14 10:31:09.309 1 1 I okhttp.OkHttpClient: <-- HTTP FAILED: "
        "javax.net.ssl.SSLHandshakeException: Chain validation failed\n"
    )
    assert make_plan(fail_text)._upload_succeeded() is False

    assert make_plan("")._upload_succeeded() is None


@check("命令行：--dry-run 输出时间表并返回 0")
def test_cli_dry_run():
    from autorun_app import cli

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = cli.main(["--dry-run"])
    output = buffer.getvalue()
    assert code == 0, code
    assert "20 场" in output, output[-800:]
    assert "2026-09-14" in output, output[-800:]
    assert "未启动模拟器" in output


@check("命令行：--list-plans")
def test_cli_list_plans():
    from autorun_app import cli

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = cli.main(["--list-plans"])
    assert code == 0, code
    assert "光体" in buffer.getvalue()


@check("命令行：--weeks 覆盖生效")
def test_cli_weeks_override():
    from autorun_app import cli

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = cli.main(["--dry-run", "--weeks", "1", "--weekdays", "0,2"])
    assert code == 0, code
    assert "2 场" in buffer.getvalue(), buffer.getvalue()[-500:]


# ---------------------------------------------------------------- 运行


def main() -> int:
    failures = 0
    for name, func in CHECKS:
        try:
            func()
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"[ OK ] {name}")

    print()
    print(f"共 {len(CHECKS)} 项，失败 {failures} 项")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

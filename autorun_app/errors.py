"""把异常翻译成「发生了什么 + 该怎么办」的中文说明。

用户看到的永远是一句人话加可执行的建议；原始异常和堆栈只写进日志文件。
"""

from __future__ import annotations

from dataclasses import dataclass

from sjtuautorun.constants.custom_exceptions import (
    AppStartError,
    ClockError,
    ConfigError,
    CriticalErr,
    DeviceError,
    ImageNotFoundErr,
    NetworkErr,
    RunStartError,
    SjtuAutorunError,
)

try:  # airtest 的异常，尽量不硬依赖
    from airtest.core.error import AdbError, AdbShellError, DeviceConnectionError
except Exception:  # pragma: no cover

    class AdbError(Exception):  # type: ignore[no-redef]
        pass

    class AdbShellError(AdbError):  # type: ignore[no-redef]
        pass

    class DeviceConnectionError(Exception):  # type: ignore[no-redef]
        pass


@dataclass(frozen=True)
class FriendlyError:
    """给用户看的错误说明。"""

    title: str
    what: str
    advice: tuple[str, ...]

    def lines(self) -> list[str]:
        return [self.title, self.what, *self.advice]


_COMMON_EMULATOR_ADVICE = (
    "在模拟器里确认「设置 → 其他设置 → ADB 调试（允许远程连接）」是打开的",
    "把模拟器完全关掉（ldconsole quitall）再重开，等它进到桌面后重试",
    "关掉其它可能占用 adb 的程序（Android Studio、scrcpy、其它安卓模拟器）",
)


def explain(exc: BaseException) -> FriendlyError:
    """把一个异常翻译成中文说明。"""
    if isinstance(exc, AppStartError):
        return FriendlyError(
            title="没能打开交我办的「去跑步」页面",
            what="脚本反复尝试把交我办带到跑步入口，都没成功。",
            advice=(
                "在模拟器里手动打开交我办，确认：已登录 JAccount、首页能看到搜索框、"
                "搜索「去跑步」后能看到蓝色跑步图标",
                "确认交我办版本是 3.4.3（内置的按钮截图就是照这个版本做的；"
                "安装包在项目根目录 交我办.apk）",
                "如果交我办刚自动更新过，请卸载后重装 3.4.3 再试",
                "如果界面上有公告 / 更新 / 评分弹窗，先手动点掉再运行",
            ),
        )

    if isinstance(exc, RunStartError):
        return FriendlyError(
            title="没能开始跑步",
            what="点「开始跑步」之后，界面没有进入跑步状态。",
            advice=(
                "确认交我办停在跑步详情页（能看到蓝色「开始跑步」按钮）",
                "第一次运行时可能弹出「定位权限」，请允许；脚本会自动点掉确认框",
                "手动打开交我办并停在跑步页，再重新运行本程序",
            ),
        )

    if isinstance(exc, ClockError):
        return FriendlyError(
            title="无法修改模拟器的系统时间",
            what="模拟器没有接受脚本设置的时间，为避免跑步记录落到错误的周，已中止。",
            advice=(
                "确认模拟器已开启 ROOT（雷电：设置 → 其他设置 → ROOT 权限 → 开启）",
                "确认 ADB 调试已开启，然后重启模拟器再试",
                "用 `python main.py --log-level DEBUG` 重跑，日志里会记录执行了哪条 date 命令及其输出",
            ),
        )

    if isinstance(exc, DeviceConnectionError):
        return FriendlyError(
            title="没连上模拟器",
            what="adb 找不到可用的模拟器设备。",
            advice=_COMMON_EMULATOR_ADVICE,
        )

    if isinstance(exc, (AdbShellError, AdbError)):
        return FriendlyError(
            title="adb 命令执行失败",
            what="模拟器上的某个 adb 命令返回了错误（通常是模拟器刚启动还没稳定）。",
            advice=(
                "等模拟器完全进入桌面后重试一次，通常就好了",
                "仍然失败就关掉模拟器重开",
                *_COMMON_EMULATOR_ADVICE[2:],
            ),
        )

    if isinstance(exc, DeviceError):
        return FriendlyError(
            title="模拟器启动 / 连接失败",
            what=str(exc) or "模拟器没有正常响应。",
            advice=(
                "先手动打开雷电模拟器，确认能进入桌面并看到应用列表",
                "多开器里实例的编号要和 settings.yaml 中的 emulator_index 一致",
                *_COMMON_EMULATOR_ADVICE,
            ),
        )

    if isinstance(exc, ImageNotFoundErr):
        return FriendlyError(
            title="屏幕上看不到预期的按钮",
            what=str(exc) or "图像识别在超时时间内没有找到目标。",
            advice=(
                "确认模拟器分辨率是 1080x1920（脚本启动时会自动调整）",
                "确认交我办没有停在登录页、更新弹窗或深色模式 / 超大字体",
                "把模拟器语言保持为简体中文",
            ),
        )

    if isinstance(exc, NetworkErr):
        return FriendlyError(
            title="网络不通",
            what=str(exc) or "模拟器或宿主机访问网络失败。",
            advice=(
                "确认电脑能正常上网，且模拟器内也能打开网页",
                "如果用了代理 / VPN，先关掉再试",
            ),
        )

    if isinstance(exc, ConfigError):
        return FriendlyError(
            title="配置有问题",
            what=str(exc),
            advice=(
                "按上面的提示改 settings.yaml，或重新运行 `python main.py` 用向导重配",
                "改完可以先 `python main.py --dry-run` 预览时间表，不会动模拟器",
            ),
        )

    if isinstance(exc, CriticalErr):
        return FriendlyError(
            title="流程卡住了，已中止",
            what=str(exc) or "界面流程没有按预期推进。",
            advice=(
                "手动看一眼模拟器现在的画面，把界面恢复成「交我办首页」后重试",
                "用 --log-level DEBUG 重跑可以拿到更详细的过程日志",
            ),
        )

    if isinstance(exc, SjtuAutorunError):
        return FriendlyError(
            title="运行出错",
            what=str(exc),
            advice=("带上日志目录里的文件反馈给开发者",),
        )

    if isinstance(exc, TimeoutError):
        return FriendlyError(
            title="等待超时",
            what=str(exc) or "某个操作等待太久没有结果。",
            advice=(
                "模拟器可能太卡，等它稳定后重试；也可以把 settings.yaml 里的 DELAY 调大",
                *_COMMON_EMULATOR_ADVICE[1:],
            ),
        )

    if isinstance(exc, (OSError, ConnectionError)):
        return FriendlyError(
            title="系统 / 网络层面出错",
            what=f"{type(exc).__name__}: {exc}",
            advice=(
                "检查网络连接；如果提示文件被占用，先关掉其它正在运行的本程序实例",
                "重启电脑后仍然出现，请把日志目录发给开发者",
            ),
        )

    return FriendlyError(
        title="出现了未预期的错误",
        what=f"{type(exc).__name__}: {exc}",
        advice=(
            "先重试一次；如果每次都这样，请把日志目录里的文件发给开发者",
            "日志目录在项目根目录的 log/ 下（最新的那个文件夹）",
        ),
    )


def format_error(exc: BaseException, *, hint: str | None = None) -> list[str]:
    """生成可直接打印的多行文本（不带颜色）。"""
    friendly = explain(exc)
    lines = [f"✗ {friendly.title}", f"  {friendly.what}"]
    if friendly.advice:
        lines.append("  排查建议：")
        for index, item in enumerate(friendly.advice, 1):
            lines.append(f"    {index}. {item}")
    if hint:
        lines.append(f"  {hint}")
    return lines


def print_error(console, exc: BaseException, *, log_path=None) -> FriendlyError:
    """把异常打印成「中文说明 + 建议」。"""
    friendly = explain(exc)
    console.blank()
    console.fail(friendly.title)
    if friendly.what:
        console.note(f"   {friendly.what}")
    if friendly.advice:
        console.note("   可以这样排查：")
        for index, item in enumerate(friendly.advice, 1):
            console.note(f"     {index}. {item}")
    if log_path:
        console.note(f"   详细日志：{log_path}")
    return friendly


__all__ = ["FriendlyError", "explain", "format_error", "print_error"]

"""交互式提问：优先用 inquirer（方向键 + 空格多选），不可用时退化为编号菜单。

两种后端实现同一套接口，向导逻辑只依赖接口，因此：

* 有终端 + 装了 inquirer 时，是好看的 TUI；
* 输出被重定向 / 没装 inquirer 时，退化成 `input()` 问答（纯文本，脚本也能喂）。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Any, Callable, Sequence

try:  # inquirer 是可选的：装了就用漂亮的 TUI
    import inquirer
except Exception:  # pragma: no cover - 环境里没装
    inquirer = None


class Cancelled(Exception):
    """用户取消（Ctrl+C / Ctrl+D）。"""


@dataclass(frozen=True)
class Choice:
    """一个选项：显示 label，返回 value。"""

    label: str
    value: Any


Validate = Callable[[str], str | None]
"""校验函数：返回错误提示（str）表示不合法，返回 None 表示合法。"""


class Prompter:
    """提问接口。"""

    fancy = False

    def select(self, message: str, choices: Sequence[Choice], default: Any = None) -> Any:
        raise NotImplementedError

    def multi_select(self, message: str, choices: Sequence[Choice], default: Sequence[Any] = ()) -> list[Any]:
        raise NotImplementedError

    def text(self, message: str, default: str = "", validate: Validate | None = None) -> str:
        raise NotImplementedError

    def confirm(self, message: str, default: bool = True) -> bool:
        raise NotImplementedError


# --------------------------------------------------------------------------- inquirer


class InquirerPrompter(Prompter):
    """基于 inquirer 的 TUI。"""

    fancy = True

    def _ask(self, question):
        try:
            answers = inquirer.prompt([question], raise_keyboard_interrupt=True)
        except KeyboardInterrupt:
            raise Cancelled from None
        if not answers:
            raise Cancelled
        return answers[question.name]

    def select(self, message, choices, default=None):
        pairs = [(choice.label, choice.value) for choice in choices]
        values = [choice.value for choice in choices]
        default = default if default in values else (values[0] if values else None)
        question = inquirer.List(
            "value", message=f"{message}（↑↓ 选择，回车确认）", choices=pairs, default=default
        )
        return self._ask(question)

    def multi_select(self, message, choices, default=()):
        pairs = [(choice.label, choice.value) for choice in choices]
        values = [choice.value for choice in choices]
        selected = [value for value in default if value in values]
        question = inquirer.Checkbox(
            "value",
            message=f"{message}（空格勾选，回车确认）",
            choices=pairs,
            default=selected,
        )
        return list(self._ask(question))

    def text(self, message, default="", validate=None):
        while True:
            value = self._ask(inquirer.Text("value", message=message, default=default))
            value = (value or "").strip() or str(default)
            problem = validate(value) if validate else None
            if problem is None:
                return value
            print(f"  ✗ {problem}")

    def confirm(self, message, default=True):
        return bool(self._ask(inquirer.Confirm("value", message=message, default=default)))


# --------------------------------------------------------------------------- 纯文本


def _split_tokens(raw: str) -> list[str]:
    return [token for token in re.split(r"[,，、\s]+", raw.strip()) if token]


class PlainPrompter(Prompter):
    """只用 input() 的实现（无着色、无光标键）。"""

    def _read(self, prompt: str) -> str:
        try:
            return input(prompt)
        except (EOFError, KeyboardInterrupt):
            raise Cancelled from None

    def select(self, message, choices, default=None):
        values = [choice.value for choice in choices]
        if not values:
            raise Cancelled("没有可选项")
        default = default if default in values else values[0]
        print()
        print(message)
        for index, choice in enumerate(choices, 1):
            suffix = "  ← 默认" if choice.value == default else ""
            print(f"  {index}) {choice.label}{suffix}")
        while True:
            raw = self._read(f"请输入序号 [1-{len(choices)}]，直接回车=第 {values.index(default) + 1} 项: ").strip()
            if not raw:
                return default
            if raw.isdigit() and 1 <= int(raw) <= len(choices):
                return choices[int(raw) - 1].value
            print("  ✗ 输入无效，请输入列表中的序号")

    def multi_select(self, message, choices, default=()):
        values = [choice.value for choice in choices]
        selected = [value for value in default if value in values]
        print()
        print(message)
        print("  直接输入要选的序号（空格或逗号分隔）；直接回车 = 沿用下面 [x] 标记的项")
        for index, choice in enumerate(choices, 1):
            mark = "[x]" if choice.value in selected else "[ ]"
            print(f"  {mark} {index}) {choice.label}")
        while True:
            raw = self._read(f"请输入序号（1-{len(choices)}，空格或逗号分隔）> ").strip()
            if not raw:
                if selected:
                    return selected
                print("  ✗ 至少要选择一项")
                continue
            picked: list[Any] = []
            bad: list[str] = []
            for token in _split_tokens(raw):
                if token.isdigit() and 1 <= int(token) <= len(choices):
                    value = choices[int(token) - 1].value
                    if value not in picked:
                        picked.append(value)
                else:
                    bad.append(token)
            if bad:
                print(f"  ✗ 无效序号: {', '.join(bad)}")
                continue
            if not picked:
                print("  ✗ 至少要选择一项")
                continue
            return picked

    def text(self, message, default="", validate=None):
        while True:
            raw = self._read(f"{message} [{default}]: ").strip()
            value = raw or str(default)
            problem = validate(value) if validate else None
            if problem is None:
                return value
            print(f"  ✗ {problem}")

    def confirm(self, message, default=True):
        hint = "Y/n" if default else "y/N"
        raw = self._read(f"{message} [{hint}]: ").strip().lower()
        if not raw:
            return default
        return raw in ("y", "yes", "是", "1")


# --------------------------------------------------------------------------- 工厂


def can_use_tui() -> bool:
    """判断能否使用 inquirer 的 TUI（需要真终端）。"""
    if inquirer is None:
        return False
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except Exception:  # pragma: no cover
        return False


def make_prompter(force_plain: bool = False) -> Prompter:
    """返回合适的提问实现。"""
    if force_plain or not can_use_tui():
        return PlainPrompter()
    return InquirerPrompter()


__all__ = [
    "Cancelled",
    "Choice",
    "InquirerPrompter",
    "PlainPrompter",
    "Prompter",
    "Validate",
    "can_use_tui",
    "make_prompter",
]

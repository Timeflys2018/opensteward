"""外部（Muse）工具到本产品工具的语义映射。

判据是**行为等价**，不是名字相近：`connector_search` 与 `muse.connector_search`
签名一样，但 Muse 枚举的是 211 个宿主连接器、本产品只登记 3 个，答案集差两个数量级，
所以只能记近似。

实际级别由两张表决定：声明表给"期望级别"，运行时再按"目标工具此刻在不在注册表里"
降级为"无"。这样 P2 的 cron、P3 的 browser 落地后分级会自动翻转，不必回头改这张表。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Level(Enum):
    EQUIVALENT = "equivalent"
    APPROXIMATE = "approximate"
    NONE = "none"


@dataclass(frozen=True)
class Resolution:
    level: Level
    target: str | None = None


@dataclass(frozen=True)
class _Entry:
    target: str | None
    level: Level
    prefix: bool = False


# 首段命名空间白名单：来自对真实导出的穷举与逐个人工判定。
# 不在白名单里的点号标识符（文件名、数据键、带查询串的伪工具名）不算工具引用。
TOOL_NAMESPACES = frozenset(
    {
        "muse",
        "browser",
        "cron",
        "device",
        "shopping",
        "map",
        "artifact",
        "wearables",
        "idea",
        "user_goal",
        "tracking",
        "media",
        "credentials",
        "forget",
        "todo",
        "connection",
        "traveler_details",
        "trip",
        "ui",
        "podcast",
        "photos",
        "chat",
        "tool_search",
        "widget",
        "contacts",
        "calendar",
        "app",
        "phone",
        "geofence",
    }
)

# 文件扩展名：`INDEX.md`、`tea-recipe-note.mp3` 这类不是工具。
_FILE_SUFFIXES = frozenset(
    {
        "md", "py", "json", "yaml", "yml", "toml", "txt", "csv", "html", "sh", "css", "js",
        "mp3", "mp4", "png", "jpg", "pdf",
    }
)

_SIMPLE_RE = re.compile(r"^([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*)$")


@dataclass(frozen=True)
class ExternalTool:
    head: str
    key: str

    @staticmethod
    def parse(raw: str) -> ExternalTool | None:
        """把反引号里的一个字符串解析成外部工具名；不是工具就返回 ``None``。"""
        text = (raw or "").strip()
        match = _SIMPLE_RE.match(text)
        if match is None:
            return None
        head = match.group(1)
        if head not in TOOL_NAMESPACES:
            return None
        if match.group(2).split(".")[-1] in _FILE_SUFFIXES:
            return None
        return ExternalTool(head=head, key=text)


_DECLARED: dict[str, _Entry] = {
    # P0 已提供
    "muse.memory_search": _Entry("memory_search", Level.EQUIVALENT),
    "muse.memory_explain": _Entry("memory_explain", Level.EQUIVALENT),
    "muse.memory_get": _Entry("memory_get", Level.EQUIVALENT),
    "muse.read": _Entry("read", Level.EQUIVALENT),
    # 本 change 提供，但覆盖范围不同
    "muse.connector_search": _Entry("connector_search", Level.APPROXIMATE),
    "muse.skill_search": _Entry("skill_search", Level.APPROXIMATE),
    "muse.exec": _Entry("bash", Level.APPROXIMATE),
    # 没有对应物
    "muse.create_options": _Entry(None, Level.NONE),
    "muse.db": _Entry(None, Level.NONE),
    "muse.ai": _Entry(None, Level.NONE),
    "forget.plan": _Entry(None, Level.NONE),
    "forget.confirm": _Entry(None, Level.NONE),
}

_FAMILIES: dict[str, _Entry] = {
    "browser": _Entry("browser_", Level.EQUIVALENT, prefix=True),
    "cron": _Entry("cron_", Level.EQUIVALENT, prefix=True),
}


def resolve(name: str, available_tools: set[str] | frozenset[str]) -> Resolution:
    """给出某个外部工具在本产品的**实际**级别。"""
    tool = ExternalTool.parse(name)
    if tool is None:
        return Resolution(Level.NONE)

    declared = _DECLARED.get(tool.key)
    if declared is not None:
        return _apply(declared, available_tools)

    family = _FAMILIES.get(tool.head)
    if family is not None:
        return _apply(family, available_tools)

    return Resolution(Level.NONE)


def _apply(entry: _Entry, available_tools: set[str] | frozenset[str]) -> Resolution:
    if entry.target is None:
        return Resolution(Level.NONE)
    if entry.prefix:
        if any(t.startswith(entry.target) for t in available_tools):
            return Resolution(entry.level, entry.target)
        return Resolution(Level.NONE)
    if entry.target in available_tools:
        return Resolution(entry.level, entry.target)
    return Resolution(Level.NONE)


def unmapped_names(names: list[str]) -> list[str]:
    """命名空间是工具但本产品没有声明过的名字（供报告提示将来要补什么）。

    白名单外的点号串（`cache.coverage` 这类数据键、`INDEX.md` 这类文件名）不是工具，
    既不计入映射也不上报——把它们当成工具会让技能平白被判不可用。
    """
    out: list[str] = []
    for name in names:
        tool = ExternalTool.parse(name)
        if tool is None:
            continue
        if tool.key in _DECLARED or tool.head in _FAMILIES:
            continue
        out.append(tool.key)
    return sorted(set(out))

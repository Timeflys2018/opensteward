"""技能分级：把一份技能正文判成四档之一，并给出可审计的理由。

分层判据（design D6）：

- 「没有对应物」的工具在**全文**判定——任何位置出现都说明这个技能要的东西我们没有。
- 「只有近似实现」的工具只按**主流程**判定——近似仍能完成主要目的，出现在候选项列举里
  说明那是可选路径，不该把技能降级。
- 缺失可执行文件只按主流程判定，避免列举章节里的一长串 CLI 把技能一键判死。
- 缺失资源与锚点未命中按全文记录，并降级到部分可用（可见而不是静默）。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

from opensteward.skills.mapping import ExternalTool, resolve, unmapped_names
from opensteward.skills.mapping import Level as ToolLevel

# 实测真名（G23）：`Available connectors` 67、`Alternatives for better results` 49、
# `Websites` 41、`When available` 44。必须按名字精确匹配，不能按位置截断——
# `Available connectors` 在 49 个技能里不是最后一章，其后仍有真主流程。
LISTING_SECTIONS = frozenset(
    {
        "Available connectors",
        "Alternatives for better results",
        "Websites",
        "When available",
    }
)

_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
# 反引号不是硬约定：实测 `transcribe-recordings` 直接写 "Run it through muse.exec"。
# 这条先按"超集"匹配，再交给 ExternalTool.parse 判定——带 `/` 或 `?` 的伪工具名会被它拒掉。
_BARE_MUSE_RE = re.compile(r"\bmuse\.[A-Za-z0-9_./?=&#-]+")
_HATCH_BIN_RE = re.compile(r"/opt/hatch/bin/([A-Za-z0-9_.\-]+)")
_MUSE_PATH_RE = re.compile(r"/opt/muse/[^\s)\]}'\"`>]+")
_ANCHOR_RE = re.compile(r"#([A-Za-z0-9_.\-]+)\s*$")


class Level(Enum):
    DIRECT = "direct"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    METADATA_MISSING = "metadata-missing"
    PARSE_ERROR = "parse-error"


@dataclass
class Grade:
    level: Level
    reasons: list[str] = field(default_factory=list)
    missing_assets: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    required_bins: list[str] = field(default_factory=list)
    approximations: list[str] = field(default_factory=list)
    mapped_tools: dict[str, str] = field(default_factory=dict)
    unmapped_tools: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def binary_references(text: str) -> set[str]:
    """正文里引用到的 `/opt/hatch/bin/<name>` 可执行文件。

    提供者用它算缓存签名：这些文件的可用性变了，分级必须跟着变。
    """
    return set(_HATCH_BIN_RE.findall(text))


def main_flow_text(text: str) -> str:
    """返回主流程：整篇正文减去候选项列举章节（按章节名精确匹配）。"""
    kept: list[str] = []
    skipping = False
    for line in text.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            skipping = match.group(2).strip() in LISTING_SECTIONS
        if not skipping:
            kept.append(line)
    return "\n".join(kept)


def tool_references(text: str) -> set[str]:
    """反引号里的外部工具名；文件名、数据键、带查询串的伪工具名都不算。"""
    found: set[str] = set()
    for match in _BACKTICK_RE.finditer(text):
        tool = ExternalTool.parse(match.group(1))
        if tool is not None:
            found.add(tool.key)
    for match in _BARE_MUSE_RE.finditer(text):
        tool = ExternalTool.parse(match.group(0))
        if tool is not None:
            found.add(tool.key)
    return found


def grade_skill(
    text: str,
    *,
    meta: dict[str, object] | None,
    available_tools: set[str] | frozenset[str],
    path_exists: Callable[[str], bool],
) -> Grade:
    name = str((meta or {}).get("name") or "").strip()
    if not name:
        return Grade(level=Level.METADATA_MISSING, reasons=["metadata-missing:name"])

    flow = main_flow_text(text)
    in_flow = tool_references(flow)
    anywhere = tool_references(text) | in_flow

    reasons: list[str] = []
    approximations: list[str] = []
    mapped: dict[str, str] = {}

    for tool in sorted(anywhere):
        resolution = resolve(tool, available_tools)
        mapped[tool] = resolution.level.value
        if resolution.level is ToolLevel.NONE:
            reasons.append(f"none:{tool}")
        elif resolution.level is ToolLevel.APPROXIMATE and tool in in_flow:
            approximations.append(tool)

    required_bins = sorted({b for b in _HATCH_BIN_RE.findall(text)})
    missing_bins = sorted({b for b in _HATCH_BIN_RE.findall(flow) if not path_exists(b)})

    missing_assets: list[str] = []
    anchors: list[str] = []
    for match in _MUSE_PATH_RE.finditer(text):
        raw = match.group(0).rstrip(".,;:!?)")
        anchor_match = _ANCHOR_RE.search(raw)
        path = _ANCHOR_RE.sub("", raw) if anchor_match else raw
        if not path_exists(path):
            missing_assets.append(path)
        elif anchor_match:
            anchors.append(f"{path}#{anchor_match.group(1)}")

    if reasons:
        level = Level.UNAVAILABLE
    elif missing_bins:
        level = Level.UNAVAILABLE
        reasons.extend(f"missing-bin:{b}" for b in missing_bins)
    elif approximations or missing_assets or anchors:
        level = Level.PARTIAL
        reasons.extend(f"approx:{t}" for t in approximations)
        reasons.extend(f"missing-asset:{p}" for p in missing_assets)
        reasons.extend(f"anchor-unresolved:{a}" for a in anchors)
    else:
        level = Level.DIRECT

    listed = sorted(anywhere)
    return Grade(
        level=level,
        reasons=sorted(set(reasons)),
        missing_assets=sorted(set(missing_assets)),
        anchors=sorted(set(anchors)),
        required_bins=required_bins,
        approximations=sorted(set(approximations)),
        mapped_tools=dict(sorted(mapped.items())),
        unmapped_tools=unmapped_names(listed),
    )

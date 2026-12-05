"""分级报告：确定性地写出"哪些技能能用、为什么"。

两条性质是刻意的：

- **跨进程逐字节可复现**。所以每个数组都排序、映射按 key 排序、序列化用
  ``sort_keys``；否则不同进程的字符串哈希种子会让同一台机器产出两份不同报告，
  而"报告是唯一真相源"就无从核对。
- **重名技能保留一行一目录**。索引按技能名折叠，报告不折叠——否则 10 组重名里
  被挤掉的那份就再也查不到自己为什么没进索引。

`report_error` 刻意**不是**报告里的字段：报告写失败时它落不了盘，写成功时它恒为
空。写失败由调用方转成 ``skill_search`` 的可见标记与日志。
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPORT_FILENAME = "skills-report.json"

_ARRAY_FIELDS = (
    "reasons",
    "missing_assets",
    "anchors",
    "required_bins",
    "approximations",
    "notes",
)


def build_report(
    *,
    workspace: str,
    source_dirs: list[str],
    toolset: list[str],
    rows: list[dict[str, Any]],
    source_error: str | None = None,
    mirror_error: str | None = None,
    unmapped_tools: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "workspace": workspace,
        "source_dirs": sorted(source_dirs),
        "toolset": sorted(toolset),
        "source_error": source_error,
        "mirror_error": mirror_error,
        "skills": sorted(
            (_normalise_row(row) for row in rows),
            key=lambda r: (r["name"], r["dir"]),
        ),
        "unmapped_tools": sorted(unmapped_tools or []),
    }


def _normalise_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for field in _ARRAY_FIELDS:
        out[field] = sorted(out.get(field) or [])
    out["mapped_tools"] = {
        key: out["mapped_tools"][key] for key in sorted(out.get("mapped_tools") or {})
    }
    return out


def write_report(path: str | Path, report: dict[str, Any]) -> None:
    """写出报告；失败时抛 ``OSError``，由调用方决定如何呈现。

    先写临时文件再 ``os.replace``：读侧永远看到完整文件，两个 worker 同时写也不会
    出现半份报告。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"

    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".skills-report.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.replace(tmp_path, target)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise

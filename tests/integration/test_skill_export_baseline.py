"""真实导出基线：用**实现**在真数据上跑出的分布，而不是手算估值。

`OPENSTEWARD_TEST_EXPORT` 未设时整个文件跳过——真导出不在仓库里，CI 上没有。
设了就必须断言到具体数字：这是"分级判据没写歪"的唯一硬证据。

基线来自 design G30（v4 实算）：direct 5 / partial 2 / unavailable 60。
偏差不靠改断言消化——偏差要么是实现坏了，要么是基线过期，两种都得查。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from opensteward.skills.grading import Level
from opensteward.skills.mirror import build_mirror
from opensteward.skills.provider import ProductSkillProvider
from zeyi.infra.settings import Settings

EXPORT = os.environ.get("OPENSTEWARD_TEST_EXPORT", "")

pytestmark = pytest.mark.skipif(
    not EXPORT, reason="未设 OPENSTEWARD_TEST_EXPORT（真实导出不在仓库内）"
)

# 产品今天的工具面（含本 change 新增的两个工具）。
PRODUCT_TOOLS = {
    "bash",
    "read",
    "write",
    "edit",
    "glob",
    "grep",
    "memory_search",
    "memory_get",
    "memory_explain",
    "connector_search",
    "skill_search",
}

EXPECTED = {Level.DIRECT: 5, Level.PARTIAL: 2, Level.UNAVAILABLE: 60}


class _Registry:
    def __init__(self, names: set[str]) -> None:
        self._names = set(names)

    def names(self) -> list[str]:
        return sorted(self._names)


def _mirror(tmp_path: Path):
    export = Path(EXPORT)
    data_root = tmp_path / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    return build_mirror(
        sources=[export],
        mirror_root=data_root / "skills-mirror",
        data_root=data_root,
    )


def _provider(mirror, tools: set[str]) -> ProductSkillProvider:
    provider = ProductSkillProvider(settings=Settings(), mirrored=mirror.skills)
    provider.bind_tools(_Registry(tools))
    return provider


class TestRealExport:
    def test_distribution_matches_baseline(self, tmp_path: Path) -> None:
        mirror = _mirror(tmp_path)
        assert mirror.source_error is None, mirror.source_error
        assert len(mirror.skills) == 67, f"技能目录数量从 67 变成了 {len(mirror.skills)}"

        provider = _provider(mirror, PRODUCT_TOOLS)
        provider.resolve_skills_prompt("")
        rows = provider.report_rows()

        counts: dict[Level, int] = {level: 0 for level in EXPECTED}
        for row in rows:
            counts[Level(row["level"])] += 1

        assert counts == EXPECTED, f"分级分布与基线不符：{ {k.value: v for k, v in counts.items()} }"

    def test_capability_growth_flips_grades(self, tmp_path: Path) -> None:
        """把 browser 族工具塞进工具表，原来因 `browser.*` 判不可用的真实技能必须翻档。

        锁的是"实际级别跟注册表走"：能力长出来之后，技能不能永远停在不可用。
        """
        mirror = _mirror(tmp_path)
        before = {r["dir"]: r["level"] for r in _provider(mirror, PRODUCT_TOOLS).report_rows()}

        grown = _provider(
            mirror,
            PRODUCT_TOOLS
            | {
                "browser_open",
                "browser_click",
                "browser_type",
                "browser_screenshot",
                "browser_extract",
                "browser_navigate",
            },
        )
        after = {r["dir"]: r["level"] for r in grown.report_rows()}

        flipped = [d for d, level in before.items() if after[d] != level]
        assert flipped, "cron 工具进表后应有技能翻档，否则说明分级没有跟着注册表走"
        assert all(
            before[d] in {"unavailable", "partial"} for d in flipped
        ), f"翻档方向错误：{[(d, before[d], after[d]) for d in flipped if before[d] == 'direct']}"

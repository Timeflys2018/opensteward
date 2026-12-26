"""技能分级：主流程切分、工具抽取、四档判定。

两条判据的分层是刻意的——「完全没有对应物」按全文算（保守），「只有近似实现」只按
主流程算（近似仍能完成主要目的，出现在候选列举里说明那是可选路径）。
"""

from __future__ import annotations

import os

from pathlib import Path

import pytest

from opensteward.skills.grading import Grade, Level, grade_skill, main_flow_text, tool_references

SECTION_SAMPLE = """# Title

Intro line that is part of the flow.

## Start from the user

- Ask one question.
- Use `muse.connector_search` to find sources.

## Available connectors

- `muse.skill_search` lists everything.
- [Adobe](/opt/hatch/connectors/adobe/CONNECTOR.md)

## Alternatives for better results

- Try `/opt/hatch/bin/officecli convert`.
"""


class TestSectionSplit:
    def test_listing_sections_are_excluded(self) -> None:
        flow = main_flow_text(SECTION_SAMPLE)

        assert "Start from the user" in flow
        assert "Intro line" in flow
        assert "Available connectors" not in flow
        assert "Alternatives for better results" not in flow

    def test_sections_after_a_listing_section_are_kept(self) -> None:
        """列举章节在 49 个真实技能里都不是最后一章，不能按位置截断。"""
        text = """# T

## Available connectors

- stuff

## Deliver it

- do `muse.read` here
"""
        assert "Deliver it" in main_flow_text(text)

    def test_preamble_before_first_section_counts_as_flow(self) -> None:
        text = "# T\n\nUse `user_goal.create` first.\n\n## Available connectors\n\n- x\n"
        assert "user_goal.create" in main_flow_text(text)


class TestToolExtraction:
    def test_plain_tools_are_found(self) -> None:
        assert tool_references("use `cron.add` and `muse.read`") == {"cron.add", "muse.read"}

    def test_filenames_are_not_tools(self) -> None:
        assert tool_references("see `INDEX.md` and `tea-recipe-note.mp3`") == set()

    def test_data_keys_are_not_tools(self) -> None:
        assert tool_references("check `cache.coverage` then `first_observed.departure_gate`") == set()

    def test_query_strings_are_not_tools(self) -> None:
        assert tool_references("open `muse.ai/ideas?id=3`") == set()

    def test_unquoted_text_is_not_scanned(self) -> None:
        assert tool_references("just mention wallet.pay in prose") == set()


class TestGrading:
    def _grade(self, text: str, *, tools: set[str], meta: dict | None = None, exists=lambda p: True) -> Grade:
        return grade_skill(
            text,
            meta=meta or {"name": "s", "description": "d"},
            available_tools=tools,
            path_exists=exists,
        )

    def test_preamble_only_tool_makes_it_unavailable(self) -> None:
        """`goals` 的真实形态：唯一章节是列举，可执行内容在第一个 ## 之前。"""
        text = "# Goals\n\nUse `user_goal.create` first.\n\n## Available connectors\n\n- x\n"
        got = self._grade(text, tools=set())

        assert got.level is Level.UNAVAILABLE
        assert any("user_goal.create" in r for r in got.reasons)

    def test_approximate_in_main_flow_is_partial(self) -> None:
        got = self._grade(
            "## Start\n\n- use `muse.connector_search`\n\n## Available connectors\n\n- x\n",
            tools={"connector_search"},
        )
        assert got.level is Level.PARTIAL
        assert "muse.connector_search" in got.approximations

    def test_approximate_only_in_listing_does_not_downgrade(self) -> None:
        got = self._grade(
            "## Start\n\n- ask the user\n\n## Available connectors\n\n- use `muse.connector_search`\n",
            tools={"connector_search"},
        )
        assert got.level is Level.DIRECT

    def test_missing_binary_in_main_flow_is_unavailable(self) -> None:
        got = grade_skill(
            "## Start\n\n- run `/opt/hatch/bin/officecli convert`\n",
            meta={"name": "s", "description": "d"},
            available_tools={"bash"},
            path_exists=lambda p: False,
        )
        assert got.level is Level.UNAVAILABLE
        assert any(r.startswith("missing-bin:officecli") for r in got.reasons)

    def test_missing_binary_in_listing_is_ignored(self) -> None:
        got = self._grade(
            "## Start\n\n- ask the user\n\n## Alternatives for better results\n\n- `/opt/hatch/bin/officecli`\n",
            tools=set(),
        )
        assert got.level is Level.DIRECT

    def test_metadata_missing(self) -> None:
        got = grade_skill("## x\n", meta={}, available_tools=set(), path_exists=lambda p: True)
        assert got.level is Level.METADATA_MISSING

    def test_anchors_are_reported_separately(self) -> None:
        text = "## Start\n\n- see `/opt/muse/skills/other/references/a.md#refusals`\n"
        got = self._grade(
            text,
            tools=set(),
            exists=lambda p: str(p).endswith("a.md"),
        )
        assert got.anchors and "refusals" in got.anchors[0]
        assert got.missing_assets == []


_REAL_EXPORT = os.environ.get("OPENSTEWARD_REAL_SKILLS_EXPORT", "")


@pytest.mark.skipif(
    not _REAL_EXPORT or not Path(_REAL_EXPORT).expanduser().is_dir(),
    reason="设置 OPENSTEWARD_REAL_SKILLS_EXPORT 指向一份真实技能导出目录才跑",
)
class TestAgainstRealExport:
    def test_tts_is_not_killed_by_a_filename(self) -> None:
        import json

        from opensteward.skills.grading import grade_skill as g

        root = Path(_REAL_EXPORT).expanduser()
        text = (root / "tts" / "SKILL.md").read_text(encoding="utf-8")
        meta = json.loads("{}")  # 占位，下面用真实 skill.yaml
        import yaml

        meta = yaml.safe_load((root / "tts" / "skill.yaml").read_text(encoding="utf-8"))
        got = g(text, meta=meta, available_tools={"bash", "read"}, path_exists=lambda p: True)
        assert got.level is not Level.METADATA_MISSING

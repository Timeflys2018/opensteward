"""`skill_search`：在可用技能里按关键词检索。

三条口径：

- 不返回**不可用**的技能（返回了等于承诺它能用）。
- 空结果必须说明**为什么**空：没配置导出、配置了读不出、配置了但没有可用技能，
  这三种的下一步完全不同，不能共用一句话。
- 不进入提示词的技能仍可被检索到，带 `disabled` 标记——检索是模型主动查询，
  和"默认塞进提示词"不是一回事。
"""

from __future__ import annotations

from typing import Any

from opensteward.tools.skill_search import SkillSearchTool


class _Provider:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def report_rows(self) -> list[dict[str, Any]]:
        return list(self._rows)


def _row(name: str, level: str = "direct", *, in_prompt: bool = True, description: str = "") -> dict:
    return {
        "dir": name,
        "name": name,
        "source": f"mirror:{name}",
        "level": level,
        "in_prompt": in_prompt,
        "collapsed_into": None,
        "reasons": [],
        "missing_assets": [],
        "anchors": [],
        "required_bins": [],
        "approximations": [],
        "mapped_tools": {},
        "notes": [],
        "description": description or f"{name} 的说明",
        "file_path": f"/mirror/{name}/SKILL.md",
    }


class TestSearch:
    def test_matches_name_and_description(self) -> None:
        tool = SkillSearchTool(_Provider([_row("travel_planning", description="规划行程")]))

        assert tool.search("travel")["results"]
        assert tool.search("行程")["results"]

    def test_unavailable_is_not_returned(self) -> None:
        tool = SkillSearchTool(
            _Provider([_row("good"), _row("bad", level="unavailable", description="good 也很好")])
        )

        names = [r["name"] for r in tool.search("good")["results"]]

        assert names == ["good"]

    def test_level_matches_report(self) -> None:
        tool = SkillSearchTool(_Provider([_row("part", level="partial")]))

        assert tool.search("part")["results"][0]["level"] == "partial"

    def test_disabled_skill_is_searchable_with_flag(self) -> None:
        tool = SkillSearchTool(_Provider([_row("quiet", in_prompt=False)]))

        result = tool.search("quiet")["results"][0]

        assert result["disabled"] is True

    def test_no_match_explains_scope(self) -> None:
        tool = SkillSearchTool(_Provider([_row("alpha"), _row("beta")]))

        payload = tool.search("zzz")

        assert payload["results"] == []
        assert "2" in payload["note"]


class TestEmptyReasons:
    def test_unconfigured(self) -> None:
        tool = SkillSearchTool(None, configured=False, source_error=None)

        note = tool.search("x")["note"]

        assert "未配置" in note and "skills_dirs" in note

    def test_unreadable(self) -> None:
        tool = SkillSearchTool(None, configured=True, source_error="目录不可读：/nope")

        note = tool.search("x")["note"]

        assert "读不出" in note and "/nope" in note

    def test_configured_but_empty(self) -> None:
        tool = SkillSearchTool(_Provider([]), configured=True, source_error=None)

        note = tool.search("x")["note"]

        assert "没有可用技能" in note

    def test_three_reasons_are_distinct(self) -> None:
        notes = {
            SkillSearchTool(None, configured=False).search("x")["note"],
            SkillSearchTool(None, configured=True, source_error="e").search("x")["note"],
            SkillSearchTool(_Provider([]), configured=True).search("x")["note"],
        }

        assert len(notes) == 3


class TestReportNotWritable:
    def test_flag_is_visible(self) -> None:
        tool = SkillSearchTool(
            _Provider([_row("alpha")]), configured=True, report_error="PermissionError"
        )

        payload = tool.search("alpha")

        assert payload["degraded"]
        assert "不可写" in payload["degraded"]

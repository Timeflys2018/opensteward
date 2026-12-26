"""产品级技能提供者：合并"引擎原生技能"与"镜像技能"，按分级过滤。

四条关键性质：

- 未配置导出时，产物必须与引擎默认提供者**逐字相同**（否则引入本能力就改变了
  既有行为）。
- 未绑定注册表时**不猜**工具集，只返回原生技能——猜出来的分级是假的。
- 同名时镜像优先；镜像内部重名按可用级别折叠（能用的不能被不能用的挤掉）。
- 内部异常必须降级到原生结果，不能让人连话都说不了。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from opensteward.skills.mirror import MirroredSkill
from opensteward.skills.provider import ProductSkillProvider
from zeyi.infra.settings import Settings
from zeyi.skills.discovery import discover_skills
from zeyi.skills.eligibility import filter_eligible
from zeyi.skills.prompt import format_skills_index

TOOLS = {"bash", "read", "connector_search", "skill_search", "memory_search"}


def _mirrored(
    dir_name: str,
    name: str,
    *,
    body: str = "# Title\n\nDo the thing.\n",
    include_in_prompt: bool = True,
    missing: list[str] | None = None,
) -> MirroredSkill:
    return MirroredSkill(
        dir=dir_name,
        name=name,
        description=f"{name} description",
        include_in_prompt=include_in_prompt,
        body=body,
        file_path=f"/mirror/{dir_name}/SKILL.md",
        missing_assets=list(missing or []),
        source_dir=f"/export/{dir_name}",
    )


def _provider(skills: list[MirroredSkill], *, tools: set[str] | None = None) -> ProductSkillProvider:
    provider = ProductSkillProvider(settings=Settings(), mirrored=skills)
    if tools is not None:
        provider.bind_tools(_Registry(tools))
    return provider


class _Registry:
    def __init__(self, names: set[str]) -> None:
        self._names = set(names)

    def names(self) -> list[str]:
        return sorted(self._names)


class TestUnconfigured:
    def test_output_matches_engine_default(self, tmp_path: Path) -> None:
        provider = _provider([])
        settings = Settings()

        got = provider.resolve_skills_prompt(str(tmp_path))

        expected_skills = filter_eligible(discover_skills(tmp_path, settings.skills))
        expected = format_skills_index(expected_skills) if expected_skills else None
        assert got == expected

    def test_no_grading_without_registry_binding(self) -> None:
        provider = _provider([_mirrored("alpha", "alpha")])

        assert provider.resolve_skills_prompt("/tmp") is None or "alpha" not in (
            provider.resolve_skills_prompt("/tmp") or ""
        )


class TestFiltering:
    def test_unavailable_skills_are_hidden(self) -> None:
        good = _mirrored("good", "good_skill")
        bad = _mirrored("bad", "bad_skill", body="Use `user_goal.create`.\n")
        provider = _provider([good, bad], tools=TOOLS)

        index = provider.resolve_skills_prompt("/tmp") or ""

        assert "good_skill" in index
        assert "bad_skill" not in index

    def test_partial_skill_is_listed_and_annotated_on_read(self) -> None:
        partial = _mirrored(
            "part", "part_skill", body="Use `muse.connector_search` to find sources.\n"
        )
        provider = _provider([partial], tools=TOOLS)

        index = provider.resolve_skills_prompt("/tmp") or ""
        body = provider.get_skill_detail("part_skill") or ""

        assert "part_skill" in index
        assert body.startswith("> 本技能来自外部导出")
        assert "/export/part" in body

    def test_direct_skill_body_has_no_annotation(self) -> None:
        provider = _provider([_mirrored("plain", "plain_skill")], tools=TOOLS)

        body = provider.get_skill_detail("plain_skill") or ""

        assert not body.startswith("> 本技能来自外部导出")

    def test_include_in_prompt_false_is_not_listed(self) -> None:
        provider = _provider(
            [_mirrored("quiet", "quiet_skill", include_in_prompt=False)], tools=TOOLS
        )

        index = provider.resolve_skills_prompt("/tmp") or ""

        assert "quiet_skill" not in index

    def test_unknown_skill_returns_none(self) -> None:
        assert _provider([], tools=TOOLS).get_skill_detail("nope") is None


class TestMerge:
    def test_duplicate_names_collapse_preferring_usable_one(self) -> None:
        unusable = _mirrored("a-low", "dup", body="Use `user_goal.create`.\n")
        usable = _mirrored("b-high", "dup")
        provider = _provider([unusable, usable], tools=TOOLS)

        index = provider.resolve_skills_prompt("/tmp") or ""
        places = provider.report_rows()

        assert index.count("<name>dup</name>") == 1, "索引里同名应折叠成一条"
        collapsed = [r for r in places if r["name"] == "dup"]
        assert len(collapsed) == 2, "报告必须保留两个目录"
        assert any(r["collapsed_into"] == "dup" for r in collapsed)
        assert provider.get_skill_detail("dup")


class TestDegradation:
    def test_internal_error_falls_back_to_native(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        # 工作区里放一个原生技能：降级结果非空要靠它，不能靠贡献者本机的个人技能目录。
        native = tmp_path / "skills" / "fallback-native"
        native.mkdir(parents=True)
        (native / "SKILL.md").write_text(
            "---\nname: fallback-native\ndescription: \"Native skill\"\n---\nBody.\n",
            encoding="utf-8",
        )
        provider = _provider([_mirrored("alpha", "alpha")], tools=TOOLS)

        def boom(*args: object, **kwargs: object) -> None:
            raise RuntimeError("mirror exploded")

        monkeypatch.setattr(provider, "_merge", boom)

        index = provider.resolve_skills_prompt(str(tmp_path))

        assert index is not None
        assert "fallback-native" in index
        assert "alpha" not in index


class TestReportRows:
    def test_rows_carry_dir_level_and_source(self) -> None:
        provider = _provider(
            [_mirrored("alpha", "alpha_skill")], tools=TOOLS
        )
        provider.resolve_skills_prompt("/tmp")

        row = provider.report_rows()[0]

        assert row["dir"] == "alpha"
        assert row["level"] in {"direct", "partial"}
        assert row["source"].startswith("mirror:")
        assert row["in_prompt"] is True


class TestRecomputeTriggers:
    """分级缓存的失效条件：任何一条漏了，用户看到的就是陈旧级别。"""

    def _counting(self, skills: list[MirroredSkill]) -> tuple[ProductSkillProvider, list[int]]:
        calls: list[int] = []
        rows: list[list[dict]] = []
        provider = ProductSkillProvider(
            settings=Settings(),
            mirrored=skills,
            report_writer=lambda r, w: (calls.append(1), rows.append(r)),
        )
        provider._test_rows = rows  # type: ignore[attr-defined]
        return provider, calls

    def test_toolset_change_recomputes(self) -> None:
        skills = [_mirrored("a", "alpha", body="# A\n\nRun `cron.add` daily.\n")]
        provider, calls = self._counting(skills)
        provider.bind_tools(_Registry({"bash"}))

        provider.resolve_skills_prompt("")
        assert calls == [1], "首次解析应写出一次报告"
        provider.resolve_skills_prompt("")
        assert calls == [1], "工具集未变时不应重算"

        # `cron.add` 的真实目标名是 `cron_add`：该工具进表后，级别从不可用翻成可用。
        assert provider._test_rows[-1][0]["level"] == "unavailable"
        provider._registry._names = {"bash", "cron_add"}
        provider.resolve_skills_prompt("")
        assert len(calls) == 2, "工具集变化必须重算"
        assert provider._test_rows[-1][0]["level"] == "direct"

    def test_bin_availability_change_recomputes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        body = "# A\n\nRun `/opt/hatch/bin/somebin --now`.\n"
        skills = [_mirrored("a", "alpha", body=body)]
        provider, calls = self._counting(skills)
        provider.bind_tools(_Registry({"bash"}))

        monkeypatch.setattr("opensteward.skills.provider.shutil.which", lambda _: None)
        provider.resolve_skills_prompt("")
        assert provider._test_rows[-1][0]["level"] == "unavailable"
        assert len(calls) == 1

        monkeypatch.setattr("opensteward.skills.provider.shutil.which", lambda _: "/usr/bin/somebin")
        provider.resolve_skills_prompt("")
        assert len(calls) == 2, "可执行文件可用性变化必须重算"
        assert provider._test_rows[-1][0]["level"] == "direct"

    def test_workspace_change_recomputes(self) -> None:
        skills = [_mirrored("a", "alpha")]
        provider, calls = self._counting(skills)
        provider.bind_tools(_Registry({"bash"}))

        provider.resolve_skills_prompt("/ws/one")
        provider.resolve_skills_prompt("/ws/two")
        assert len(calls) == 2, "workspace 变化必须重算（原生技能按 workspace 发现）"

    def test_alternating_workspaces_never_cross_contaminate(self, tmp_path: Path) -> None:
        one = tmp_path / "one"
        two = tmp_path / "two"
        for root, skill in ((one, "only-in-one"), (two, "only-in-two")):
            d = root / ".agents" / "skills" / skill
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(
                f"---\nname: {skill}\ndescription: d\n---\n\n# {skill}\n", encoding="utf-8"
            )

        provider = ProductSkillProvider(
            settings=Settings(), mirrored=[_mirrored("a", "alpha")]
        )
        provider.bind_tools(_Registry({"bash"}))

        first = provider.resolve_skills_prompt(str(one))
        second = provider.resolve_skills_prompt(str(two))
        third = provider.resolve_skills_prompt(str(one))

        assert "only-in-one" in (first or "") and "only-in-two" not in (first or "")
        assert "only-in-two" in (second or "") and "only-in-one" not in (second or "")
        assert third == first, "交替请求必须各自正确，不能串味"


class TestMissingAssetsDowngrade:
    """镜像说缺东西，级别就不能是「直接可用」。

    分级器只认 `/opt/muse/...` 的缺失；连接器文档（`/opt/hatch/connectors/...`）缺失
    它看不见——不补这一刀，用户点进 direct 技能拿到的就是断链。
    """

    def test_direct_with_missing_assets_becomes_partial(self) -> None:
        provider = ProductSkillProvider(
            settings=Settings(),
            mirrored=[
                _mirrored(
                    "a",
                    "alpha",
                    body="# A\n\nDo it.\n",
                    missing=["/opt/hatch/connectors/heygen/CONNECTOR.md"],
                )
            ],
        )
        provider.bind_tools(_Registry(TOOLS))

        rows = provider.report_rows()

        assert rows[0]["level"] == "partial"
        assert any(r.startswith("missing-asset:") for r in rows[0]["reasons"])

    def test_clean_skill_stays_direct(self) -> None:
        provider = ProductSkillProvider(
            settings=Settings(), mirrored=[_mirrored("a", "alpha", body="# A\n\nDo it.\n")]
        )
        provider.bind_tools(_Registry(TOOLS))

        assert provider.report_rows()[0]["level"] == "direct"


class TestDetailRespectsLevel:
    """读正文也必须按级别过滤：索引里藏起来的技能，正文不能照样读得到。

    真机发现：`goals` 判 unavailable，但 `skill_view goals` 把整篇正文返回了，
    而正文里引用的 `/opt/muse/skills/goals/...` 在本机根本不存在——用户会照着走死路。
    """

    def test_unavailable_detail_is_none(self) -> None:
        provider = ProductSkillProvider(
            settings=Settings(),
            mirrored=[_mirrored("g", "goals", body="# Goals\n\nUse `user_goal.create`.\n")],
        )
        provider.bind_tools(_Registry(TOOLS))

        assert provider.get_skill_detail("goals") is None

    def test_available_detail_is_readable(self) -> None:
        provider = ProductSkillProvider(
            settings=Settings(), mirrored=[_mirrored("a", "alpha", body="# A\n\nDo it.\n")]
        )
        provider.bind_tools(_Registry(TOOLS))

        assert provider.get_skill_detail("alpha") == "# A\n\nDo it.\n"

    def test_collapsed_loser_detail_falls_through(self) -> None:
        """同名里被折叠掉的那个不可用时，读名字应拿到可用的那个。"""
        provider = ProductSkillProvider(
            settings=Settings(),
            mirrored=[
                _mirrored("x", "dup", body="# Usable\n\nUse `memory_search`.\n"),
                _mirrored("y", "dup", body="# Dead\n\nUse `user_goal.create`.\n"),
            ],
        )
        provider.bind_tools(_Registry(TOOLS))

        assert provider.get_skill_detail("dup") == "# Usable\n\nUse `memory_search`.\n"


class TestReportInPrompt:
    """报告的 `in_prompt` 必须等于"真的进了模型可见索引"。

    真机发现：报告给 40 个技能标了 `in_prompt=true`，而实际提示词里只有 4 个（含
    原生技能）。报告的用途就是审计，标错了比不标更糟——核对的人会以为技能已经生效。
    """

    def test_unavailable_is_not_marked_in_prompt(self) -> None:
        provider = ProductSkillProvider(
            settings=Settings(),
            mirrored=[_mirrored("g", "goals", body="# Goals\n\nUse `user_goal.create`.\n")],
        )
        provider.bind_tools(_Registry(TOOLS))

        row = provider.report_rows()[0]

        assert row["level"] == "unavailable"
        assert row["in_prompt"] is False

    def test_include_false_is_not_marked_in_prompt(self) -> None:
        provider = ProductSkillProvider(
            settings=Settings(),
            mirrored=[_mirrored("a", "alpha", include_in_prompt=False)],
        )
        provider.bind_tools(_Registry(TOOLS))

        row = provider.report_rows()[0]

        assert row["level"] == "direct"
        assert row["in_prompt"] is False

    def test_visible_direct_is_marked_in_prompt(self) -> None:
        provider = ProductSkillProvider(
            settings=Settings(), mirrored=[_mirrored("a", "alpha")]
        )
        provider.bind_tools(_Registry(TOOLS))

        assert provider.report_rows()[0]["in_prompt"] is True

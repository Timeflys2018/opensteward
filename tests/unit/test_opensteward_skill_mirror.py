"""技能镜像：把只读导出变成可解析、链接可用的运行时副本。

覆盖的九条性质来自真实数据：链接改写（含连接器文档与自身在 `skills/<x>/` 下的
引用）、锚点保留、二进制复制而非符号链接、权限位保留、内容未变不重写，以及一条
粒度约束——资源目录只复制**被引用**的子路径（否则会把上万个文件搬进数据根）。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from opensteward.skills.mirror import MirrorError, build_mirror

ALPHA_BODY = """# Alpha

Read [beta](/opt/muse/skills/beta/SKILL.md) first.
Then the [doc](/opt/muse/assets/res/keep.md) and [langs](/opt/muse/skills/beta/references/l.md#refusals).
Run `/opt/hatch/bin/officecli convert` and see [adobe](/opt/hatch/connectors/adobe/CONNECTOR.md).
Missing: [gone](/opt/muse/assets/res/absent.md) and [ghost](/opt/hatch/connectors/ghost/CONNECTOR.md).
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_export(root: Path) -> Path:
    export = root / "export"
    skills = export / "skills"

    _write(skills / "alpha" / "SKILL.md", ALPHA_BODY)
    _write(skills / "alpha" / "skill.yaml", "name: alpha_skill\ndescription: does alpha\ninclude_in_prompt: true\n")
    _write(skills / "alpha" / "scripts" / "run.sh", "#!/bin/sh\necho hi\n")
    os.chmod(skills / "alpha" / "scripts" / "run.sh", 0o755)
    _write(skills / "alpha" / "cards.md", "root level doc\n")
    (skills / "alpha" / "icon.png").write_bytes(b"\x89PNG\x00\x01\x02binary")

    _write(skills / "beta" / "SKILL.md", "# Beta\n\nUse `muse.read`.\n")
    _write(skills / "beta" / "skill.yaml", "name: beta_skill\ndescription: does beta\n")
    _write(skills / "beta" / "references" / "l.md", "# langs\n")

    # 资源目录：没有 SKILL.md，只有被引用的 keep.md 与一个没被引用的 unused.md
    _write(skills / "res" / "keep.md", "keep me\n")
    _write(skills / "res" / "unused.md", "do not copy me\n")

    _write(export / "connectors" / "adobe" / "CONNECTOR.md", "# Adobe\n")
    _write(export / "connectors" / "unused" / "CONNECTOR.md", "# Unused\n")
    return export


@pytest.fixture
def built(tmp_path: Path) -> tuple[Path, object]:
    export = make_export(tmp_path)
    data_root = tmp_path / "data"
    data_root.mkdir()
    mirror_root = data_root / "skills-mirror"

    result = build_mirror(
        sources=[export / "skills"],
        mirror_root=mirror_root,
        data_root=data_root,
    )
    return mirror_root, result


def _alpha(result: object) -> object:
    return next(s for s in result.skills if s.dir == "alpha")


class TestRewriting:
    def test_skill_link_points_at_mirror(self, built: tuple[Path, object]) -> None:
        mirror, result = built
        body = _alpha(result).body

        assert str(mirror / "beta" / "SKILL.md") in body
        assert (mirror / "beta" / "SKILL.md").is_file()

    def test_anchor_suffix_is_preserved(self, built: tuple[Path, object]) -> None:
        _, result = built

        assert "#refusals" in _alpha(result).body

    def test_assets_path_resolves_under_skills(self, built: tuple[Path, object]) -> None:
        mirror, result = built

        assert str(mirror / "res" / "keep.md") in _alpha(result).body
        assert (mirror / "res" / "keep.md").is_file()

    def test_connector_doc_is_mirrored(self, built: tuple[Path, object]) -> None:
        mirror, result = built
        body = _alpha(result).body

        assert str(mirror / "connectors" / "adobe" / "CONNECTOR.md") in body
        assert (mirror / "connectors" / "adobe" / "CONNECTOR.md").is_file()

    def test_missing_targets_are_recorded_not_silently_kept(self, built: tuple[Path, object]) -> None:
        _, result = built
        skill = _alpha(result)

        assert any("absent.md" in p for p in skill.missing_assets)
        assert any("ghost" in p for p in skill.missing_assets)

    def test_hatch_bin_is_recorded_and_left_alone(self, built: tuple[Path, object]) -> None:
        _, result = built
        skill = _alpha(result)

        assert "officecli" in skill.required_bins
        assert "/opt/hatch/bin/officecli" in skill.body


class TestCopySet:
    def test_non_references_resources_are_copied(self, built: tuple[Path, object]) -> None:
        mirror, _ = built

        assert (mirror / "alpha" / "scripts" / "run.sh").is_file()
        assert (mirror / "alpha" / "cards.md").is_file()

    def test_binary_is_copied_not_linked(self, built: tuple[Path, object]) -> None:
        mirror, _ = built
        icon = mirror / "alpha" / "icon.png"

        assert icon.is_file()
        assert not icon.is_symlink()
        assert icon.read_bytes().endswith(b"binary")

    def test_executable_bit_is_preserved(self, built: tuple[Path, object]) -> None:
        mirror, _ = built
        mode = (mirror / "alpha" / "scripts" / "run.sh").stat().st_mode

        assert mode & 0o111, "镜像里的脚本丢了可执行位"

    def test_only_referenced_resource_subpaths_are_copied(self, built: tuple[Path, object]) -> None:
        mirror, _ = built

        assert (mirror / "res" / "keep.md").is_file()
        assert not (mirror / "res" / "unused.md").exists(), "未被引用的资源不该被搬进数据根"

    def test_only_referenced_connectors_are_mirrored(self, built: tuple[Path, object]) -> None:
        mirror, _ = built

        assert not (mirror / "connectors" / "unused").exists()


class TestIncremental:
    def test_unchanged_files_are_not_rewritten(self, built: tuple[Path, object], tmp_path: Path) -> None:
        mirror, result = built
        target = mirror / "beta" / "SKILL.md"
        before = target.stat().st_mtime_ns

        build_mirror(
            sources=[tmp_path / "export" / "skills"],
            mirror_root=mirror,
            data_root=tmp_path / "data",
        )

        assert target.stat().st_mtime_ns == before


class TestFailures:
    def test_missing_source_is_reported_not_raised(self, tmp_path: Path) -> None:
        data_root = tmp_path / "data"
        data_root.mkdir()

        result = build_mirror(
            sources=[tmp_path / "nope"],
            mirror_root=data_root / "skills-mirror",
            data_root=data_root,
        )

        assert result.source_error is not None
        assert result.skills == []

    def test_mirror_root_outside_data_root_is_refused(self, tmp_path: Path) -> None:
        export = make_export(tmp_path)
        data_root = tmp_path / "data"
        data_root.mkdir()

        with pytest.raises(MirrorError):
            build_mirror(
                sources=[export / "skills"],
                mirror_root=tmp_path / "elsewhere",
                data_root=data_root,
            )


def _build(export: Path, tmp_path: Path):
    from opensteward.skills.mirror import build_mirror

    data_root = tmp_path / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    return build_mirror(
        sources=[export], mirror_root=data_root / "skills-mirror", data_root=data_root
    )


class TestDirectoryReferences:
    """目录型引用不算缺失：镜像只搬文件，但正文指的目录真实存在。"""

    def _export(self, tmp_path: Path, body: str) -> Path:
        export = tmp_path / "export"
        skill = export / "alpha"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(body, encoding="utf-8")
        (skill / "skill.yaml").write_text("name: alpha\ndescription: d\n", encoding="utf-8")
        return export

    def test_existing_asset_directory_is_not_missing(self, tmp_path: Path) -> None:
        export = self._export(
            tmp_path, "# A\n\n卡片在 `/opt/muse/assets/cards/` 目录下。\n"
        )
        (export / "cards").mkdir()

        result = _build(export, tmp_path)

        assert result.skills[0].missing_assets == []

    def test_missing_asset_directory_is_still_missing(self, tmp_path: Path) -> None:
        export = self._export(
            tmp_path, "# A\n\n卡片在 `/opt/muse/assets/gone/` 目录下。\n"
        )

        result = _build(export, tmp_path)

        assert "/opt/muse/assets/gone/" in result.skills[0].missing_assets

    def test_skills_root_reference_is_not_missing(self, tmp_path: Path) -> None:
        export = self._export(tmp_path, "# A\n\n所有技能在 `/opt/muse/skills/` 下。\n")

        result = _build(export, tmp_path)

        assert result.skills[0].missing_assets == []

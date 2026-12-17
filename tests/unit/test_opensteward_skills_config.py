"""技能导出目录的配置解析。

四条边界都来自实测：引擎 `Settings` 是 `extra=forbid`（多一个键就启动失败）、`SkillSettings`
是 `extra=ignore`（塞错地方会被静默丢弃）、环境变量可能是空串、相对路径不能让 CWD 决定结果。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opensteward.config import ConfigError
from opensteward.settings import load, load_with_skills


def _write(tmp_path: Path, body: dict) -> Path:
    cfg = tmp_path / "opensteward.json"
    cfg.write_text(json.dumps(body), encoding="utf-8")
    return cfg


class TestSkillsDirs:
    def test_config_key_is_accepted_and_expanded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENSTEWARD_SKILLS_DIRS", raising=False)
        export = tmp_path / "export"
        export.mkdir()
        cfg = _write(tmp_path, {"skills_dirs": ["~/muse-skills"]})

        settings, skills = load_with_skills(cfg)

        assert settings.agent.default_model
        assert skills.dirs == [Path("~/muse-skills").expanduser()]
        assert all(d.is_absolute() for d in skills.dirs)

    def test_env_var_overrides_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _write(tmp_path, {"skills_dirs": ["/from/config"]})
        monkeypatch.setenv("OPENSTEWARD_SKILLS_DIRS", "/from/env/a:/from/env/b")

        _, skills = load_with_skills(cfg)

        assert skills.dirs == [Path("/from/env/a"), Path("/from/env/b")]

    def test_empty_env_var_counts_as_unset_with_a_warning(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _write(tmp_path, {"skills_dirs": ["/from/config"]})
        monkeypatch.setenv("OPENSTEWARD_SKILLS_DIRS", "   ")

        _, skills = load_with_skills(cfg)

        assert skills.dirs == [Path("/from/config")]
        assert skills.warning is not None and "空" in skills.warning

    def test_explicit_empty_list_counts_as_unset(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENSTEWARD_SKILLS_DIRS", raising=False)
        cfg = _write(tmp_path, {"skills_dirs": []})

        _, skills = load_with_skills(cfg)

        assert skills.dirs == []

    def test_relative_path_resolves_against_config_file_not_cwd(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENSTEWARD_SKILLS_DIRS", raising=False)
        sub = tmp_path / "confdir"
        sub.mkdir()
        cfg = _write(sub, {"skills_dirs": ["../export"]})

        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        _, from_elsewhere = load_with_skills(cfg)

        monkeypatch.chdir(tmp_path)
        _, from_here = load_with_skills(cfg)

        assert from_elsewhere.dirs == from_here.dirs
        assert from_elsewhere.dirs == [(sub / "../export").resolve()]

    def test_plain_load_still_works_for_callers_that_do_not_need_skills(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENSTEWARD_SKILLS_DIRS", raising=False)
        cfg = _write(tmp_path, {"skills_dirs": ["/x"]})

        settings = load(cfg)

        assert settings.channels.web.enabled is True


class TestCarrierIsNotSilent:
    def test_unknown_top_level_key_still_fails_loudly(self, tmp_path: Path) -> None:
        """`skills_dirs` 是唯一被剥离的键；别的未知键必须继续报错，不能一起放过。"""
        cfg = _write(tmp_path, {"skills_dir": ["typo"]})

        with pytest.raises(Exception) as exc:
            load(cfg)

        assert "skills_dir" in str(exc.value)

    def test_putting_it_in_the_skills_section_is_not_silently_accepted(
        self, tmp_path: Path
    ) -> None:
        """塞进 `skills` 段会被 `extra=ignore` 静默丢弃——所以必须从顶层读，且本测试锁住这点。"""
        cfg = _write(tmp_path, {"skills": {"skills_dirs": ["/silently/dropped"]}})

        _, skills = load_with_skills(cfg)

        assert skills.dirs == []


def test_config_error_is_importable() -> None:
    assert ConfigError.__name__ == "ConfigError"

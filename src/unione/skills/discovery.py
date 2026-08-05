from __future__ import annotations

import logging
import os
from pathlib import Path

from unione.discovery_helpers import (
    _is_valid_entry_name,
    _scan_directory,
    _validate_path_containment,
)
from unione.infra.settings import SkillSettings
from unione.skills.models import SkillManifest
from unione.skills.parser import parse_skill_file

logger = logging.getLogger(__name__)


_is_valid_skill_dir = _is_valid_entry_name

_DISABLE_CLAUDE_SKILLS_ENV = "UNIONE_DISABLE_CLAUDE_SKILLS"
_TRUTHY = frozenset({"1", "true", "True", "TRUE", "yes", "Yes", "YES", "on", "On", "ON"})


def _claude_skills_disabled() -> bool:
    return os.environ.get(_DISABLE_CLAUDE_SKILLS_ENV, "") in _TRUTHY


def _scan_skills_directory(
    root: Path,
    max_file_bytes: int,
    max_candidates: int,
    max_skills_loaded: int,
) -> list[SkillManifest]:
    return _scan_directory(
        root,
        parse_skill_file,
        manifest_filename="SKILL.md",
        max_file_bytes=max_file_bytes,
        max_candidates=max_candidates,
        max_loaded=max_skills_loaded,
    )


__all__ = [
    "discover_skills",
    "_scan_skills_directory",
    "_is_valid_skill_dir",
    "_validate_path_containment",
]


def discover_skills(
    workspace_path: str | Path,
    settings: SkillSettings | None = None,
) -> list[SkillManifest]:
    if settings is None:
        settings = SkillSettings()

    ws = Path(workspace_path)

    claude_disabled = _claude_skills_disabled()

    sources: list[tuple[str, Path | None]] = [
        (
            "bundled",
            Path(settings.bundled_skills_dir) if settings.bundled_skills_dir else None,
        ),
        (
            "personal-claude",
            None
            if claude_disabled
            else Path(settings.personal_claude_skills_dir).expanduser(),
        ),
        (
            "personal-agents",
            Path(settings.personal_agents_skills_dir).expanduser(),
        ),
        (
            "managed",
            Path(settings.managed_skills_dir).expanduser(),
        ),
        (
            "project-claude",
            None
            if claude_disabled
            else ws / settings.project_claude_skills_dir,
        ),
        (
            "project-agents",
            ws / settings.project_agents_skills_dir,
        ),
        (
            "workspace",
            ws / settings.workspace_skills_dir,
        ),
    ]

    merged: dict[str, SkillManifest] = {}

    for _label, directory in sources:
        if directory is None:
            continue
        if not directory.is_dir():
            continue

        skills = _scan_skills_directory(
            directory,
            max_file_bytes=settings.max_skill_file_bytes,
            max_candidates=settings.max_candidates_per_root,
            max_skills_loaded=settings.max_skills_loaded_per_source,
        )
        for skill in skills:
            merged[skill.name] = skill

    return sorted(merged.values(), key=lambda s: s.name)

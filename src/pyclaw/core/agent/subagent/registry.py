"""Sub-agent registry with five-layer discovery.

Per ``openspec/changes/add-subagent-system/specs/subagent-system/spec.md``
ADDED Requirement "SubAgentRegistry discovers manifests from five layers...".

The merge order (lowest priority first; later wins) is:

1. ``~/.agents/agents/`` (personal cross-agent — broadest fallback)
2. ``~/.pyclaw/agents/`` (managed; was ``~/.openclaw/agents/`` before
   the cleanup-home-dir-naming change. The legacy path is still honored
   if explicitly set via ``managedSubagentsDir``.)
3. ``<workspace>/.claude/agents/`` (project-level Claude Code ecosystem compat)
4. ``<workspace>/.agents/agents/`` (project-level cross-agent standard)
5. ``<workspace>/agents/`` (project-local — highest priority)

Note: ``design.md`` D2 documents the same merge as a "highest-first wins"
``dict.setdefault``-style list. The two representations describe identical
behavior; the spec.md "later wins" form is normative and used here.

Sub-agent manifests are flat ``<name>.md`` files at the directory's top
level (NOT ``<dir>/SKILL.md`` like skills), so this module implements its
own scanner rather than reusing ``discovery_helpers._scan_directory``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable

from pyclaw.core.agent.subagent.manifest import AgentManifest
from pyclaw.core.agent.subagent.parser import parse_agent_md
from pyclaw.discovery_helpers import (
    _is_valid_entry_name,
    _validate_path_containment,
)
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.skills.models import SkillParseError

logger = logging.getLogger(__name__)


_MAX_FILES_PER_LAYER = 200
_MAX_FILE_BYTES = 256_000


class SubAgentRegistry:
    """Discover ``<name>.md`` manifests from five directories with priority merge.

    Construction-time semantics:

    - Each layer is scanned in ascending priority order; later layers override
      earlier ones for the same persona ``name``.
    - Parse errors are logged at ``WARNING`` and the offending file is skipped
      (the rest of the layer continues to be scanned).
    - An entirely missing directory is silently skipped (zero log noise).
    - The registry is fully populated after ``__init__`` returns; there is no
      lazy-load. Reload is a future concern (``/agents reload`` slash command).
    """

    def __init__(
        self,
        settings: SubAgentSettings,
        workspace_path: Path,
    ) -> None:
        self._settings = settings
        self._workspace_path = Path(workspace_path)
        self._manifests: dict[str, AgentManifest] = {}

        self._sources_in_order: list[tuple[str, Path]] = [
            (
                "personal_agents",
                Path(settings.personal_subagents_dir).expanduser(),
            ),
            (
                "managed",
                Path(settings.managed_subagents_dir).expanduser(),
            ),
            (
                "project_claude",
                self._workspace_path / settings.project_claude_subagents_dir,
            ),
            (
                "project_agents",
                self._workspace_path / settings.project_subagents_dir,
            ),
            (
                "workspace",
                self._workspace_path / settings.workspace_subagents_dir,
            ),
        ]

        for source, directory in self._sources_in_order:
            for manifest in self._scan_layer(directory, source):
                self._manifests[manifest.name] = manifest

        self._warn_can_handoff_to_typos()

    def _warn_can_handoff_to_typos(self) -> None:
        registered_names = set(self._manifests.keys())
        for manifest in self._manifests.values():
            if manifest.can_handoff_to is None:
                continue
            for entry in manifest.can_handoff_to:
                if entry in registered_names:
                    continue
                suggestion = _closest_match(entry, registered_names, max_dist=2)
                hint = f" Did you mean '{suggestion}'?" if suggestion else ""
                logger.warning(
                    "subagent.can_handoff_to.unknown_target manifest=%s entry=%s%s",
                    manifest.name,
                    entry,
                    hint,
                )

    def register(
        self,
        name: str,
        manifest: AgentManifest,
        source: str = "user",
    ) -> None:
        """Register or override a manifest programmatically.

        The ``source`` discriminator is the entire forward-compat tax for
        option B (plugin protocol). Test code typically uses the default
        ``"user"`` label; future plugin loaders pass ``f"plugin:{name}"``.
        """
        if manifest.name != name:
            raise ValueError(
                f"manifest.name {manifest.name!r} does not match registered name {name!r}"
            )
        self._manifests[name] = manifest.model_copy(update={"source": source})

    def get(self, name: str) -> AgentManifest | None:
        return self._manifests.get(name)

    def list_all(self) -> list[AgentManifest]:
        return sorted(self._manifests.values(), key=lambda m: m.name)

    def list_by_source(self) -> dict[str, list[AgentManifest]]:
        grouped: dict[str, list[AgentManifest]] = {}
        for manifest in self.list_all():
            grouped.setdefault(manifest.source, []).append(manifest)
        return grouped

    def __len__(self) -> int:
        return len(self._manifests)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._manifests

    def _scan_layer(self, directory: Path, source: str) -> Iterable[AgentManifest]:
        if not directory.is_dir():
            return []

        try:
            entries = sorted(
                p for p in directory.iterdir() if p.is_file() and p.suffix == ".md"
            )
        except OSError:
            logger.warning("subagent.discovery.scan_error path=%s", directory)
            return []

        if len(entries) > _MAX_FILES_PER_LAYER:
            logger.warning(
                "subagent.discovery.cap path=%s found=%d max=%d",
                directory,
                len(entries),
                _MAX_FILES_PER_LAYER,
            )
            entries = entries[:_MAX_FILES_PER_LAYER]

        loaded: list[AgentManifest] = []
        for path in entries:
            if not _is_valid_entry_name(path.name):
                continue

            try:
                size = path.stat().st_size
            except OSError:
                logger.warning("subagent.discovery.stat_error path=%s", path)
                continue

            if size > _MAX_FILE_BYTES:
                logger.warning(
                    "subagent.discovery.too_large path=%s size=%d max=%d",
                    path,
                    size,
                    _MAX_FILE_BYTES,
                )
                continue

            if not _validate_path_containment(path, directory):
                logger.warning(
                    "subagent.discovery.escape path=%s root=%s", path, directory
                )
                continue

            try:
                manifest = parse_agent_md(path)
            except (SkillParseError, ValueError) as exc:
                logger.warning(
                    "subagent.discovery.parse_error path=%s error=%s", path, exc
                )
                continue

            loaded.append(manifest.model_copy(update={"source": source}))

        return loaded


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr[j] = min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def _closest_match(
    target: str, candidates: set[str], *, max_dist: int = 2
) -> str | None:
    best: str | None = None
    best_dist = max_dist + 1
    for cand in candidates:
        dist = _levenshtein(target, cand)
        if dist < best_dist:
            best_dist = dist
            best = cand
    if best_dist > max_dist:
        return None
    return best


__all__ = ["SubAgentRegistry"]

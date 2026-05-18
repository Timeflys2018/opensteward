"""Shared discovery helpers used by both skill discovery and sub-agent discovery.

Extracted in change ``add-subagent-system`` (tasks.md §0) so the same scan +
frontmatter parsing logic powers both:

- ``src/pyclaw/skills/discovery.py`` (skills, looking for ``SKILL.md`` per dir)
- ``src/pyclaw/core/agent/subagent/registry.py`` (sub-agents, parsing ``<name>.md``
  files at the directory's top level — different layout, same primitives)

Behavior of the original module-private helpers is preserved verbatim; only the
shape is generalized:

- ``_extract_frontmatter`` is moved verbatim from ``skills/parser.py`` (still
  raises ``SkillParseError`` for backward compat with skill tests).
- ``_scan_directory`` is generalized from a ``list[SkillManifest]`` return into
  a generic ``list[T]`` with a caller-supplied ``parse`` callable, and the
  hard-coded ``SKILL.md`` filename becomes a ``manifest_filename`` parameter
  (still defaulting to ``SKILL.md`` so the skills call site does not change
  semantics). Sub-agent discovery uses a different layout (manifest at the
  top level, name from filename) and is therefore expected to use a thin
  wrapper rather than calling ``_scan_directory`` directly.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, TypeVar

logger = logging.getLogger(__name__)

_BLOCKED_NAMES = frozenset({"node_modules"})

T = TypeVar("T")


def _is_valid_entry_name(entry_name: str) -> bool:
    if entry_name.startswith("."):
        return False
    return entry_name not in _BLOCKED_NAMES


def _validate_path_containment(child_path: Path, root: Path) -> bool:
    try:
        resolved = child_path.resolve()
        root_resolved = root.resolve()
        return resolved.is_relative_to(root_resolved)
    except (OSError, ValueError):
        return False


def _extract_frontmatter(content: str) -> tuple[str, str]:
    # Raises SkillParseError (not ValueError) for backward compat with skill
    # callers that catch the typed exception. Lazy import avoids a circular
    # dependency: pyclaw.skills.__init__ imports pyclaw.skills.discovery, which
    # in turn imports from this helpers module — pulling SkillParseError at
    # module-init time creates a cycle when this module is loaded by
    # pyclaw.core.agent.subagent.parser before pyclaw.skills is initialized.
    from pyclaw.skills.models import SkillParseError

    if not content.startswith("---"):
        raise SkillParseError("No YAML frontmatter found (file must start with ---)")

    end_index = content.find("---", 3)
    if end_index == -1:
        raise SkillParseError("No closing --- for YAML frontmatter")

    frontmatter = content[3:end_index].strip()
    body = content[end_index + 3 :].strip()
    return frontmatter, body


def _scan_directory(
    root: Path,
    parse: Callable[[Path], T],
    *,
    manifest_filename: str = "SKILL.md",
    max_file_bytes: int,
    max_candidates: int,
    max_loaded: int,
) -> list[T]:
    """Scan immediate subdirectories of ``root``, parse manifests, return a list.

    For each immediate subdirectory ``D`` of ``root``:

    1. Skip if ``D.name`` starts with ``.`` or equals ``node_modules``.
    2. Skip if ``D / manifest_filename`` does not exist.
    3. Skip if the manifest file exceeds ``max_file_bytes`` (logged WARNING).
    4. Skip if the manifest path resolves outside ``root`` (symlink escape).
    5. Otherwise call ``parse(manifest_path)``; on raised ``SkillParseError`` or
       any subclass, log WARNING and skip. Other exceptions propagate.

    Caps: at most ``max_candidates`` subdirectories are inspected (sorted
    alphabetically, deterministic) and at most ``max_loaded`` successful
    manifests are returned.

    The signature replaces the original ``parse_skill_file``-hardcoded form. The
    skills call site adapts via a thin ``parse=parse_skill_file`` lambda; the
    sub-agent registry will use a different scanning strategy (per-file, not
    per-dir) since sub-agent manifests live as ``<name>.md`` files at the
    directory's top level rather than as ``<dir>/SKILL.md``.
    """
    try:
        entries = sorted([e.name for e in root.iterdir() if e.is_dir()])
    except OSError:
        logger.warning("Cannot list directory: %s", root)
        return []

    valid = [name for name in entries if _is_valid_entry_name(name)]

    if len(valid) > max_candidates:
        logger.warning(
            "Directory %s has %d candidates, capping at %d",
            root,
            len(valid),
            max_candidates,
        )
        valid = valid[:max_candidates]

    results: list[T] = []
    for name in valid:
        if len(results) >= max_loaded:
            break

        manifest_path = root / name / manifest_filename
        if not manifest_path.exists():
            continue

        try:
            size = manifest_path.stat().st_size
        except OSError:
            logger.warning("Cannot stat %s, skipping", manifest_path)
            continue

        if size > max_file_bytes:
            logger.warning(
                "Manifest %s is %d bytes (limit %d), skipping",
                manifest_path,
                size,
                max_file_bytes,
            )
            continue

        if not _validate_path_containment(manifest_path, root):
            logger.warning(
                "Manifest %s escapes root directory %s, skipping",
                manifest_path,
                root,
            )
            continue

        from pyclaw.skills.models import SkillParseError

        from pyclaw.skills.models import SkillParseError

        try:
            manifest = parse(manifest_path)
        except SkillParseError as exc:
            logger.warning("Failed to parse %s: %s", manifest_path, exc)
            continue

        results.append(manifest)

    return results

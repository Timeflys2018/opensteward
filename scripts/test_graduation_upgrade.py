#!/usr/bin/env python3
"""Test script for skill graduation version evolution (Follow-up B).

Simulates: an improved SOP with the same name "debug-pytest" gets graduated,
should overwrite the auto_generated SKILL.md and backup the old one.

Usage:
    .venv/bin/python scripts/test_graduation_upgrade.py
"""
from pathlib import Path

from unione.core.skill_graduation import graduate_single_sop

WORKSPACE_BASE = Path.home() / ".unione" / "workspaces"

# Improved SOP content (name\ndescription\nprocedure format)
IMPROVED_SOP = """debug-pytest
Debug pytest failures with isolation and verbose output
1. Run failing test in isolation: pytest path/to/test.py::TestClass::test_method -x --tb=long -vv
2. If fixture issue: add --setup-show to trace fixture lifecycle
3. Read the full traceback, identify the assertion line
4. Check if the test depends on external state (Redis, filesystem, env vars)
5. Add breakpoint() before the failing assertion if unclear
6. Fix the root cause, not the symptom
7. Re-run full suite to confirm no regressions: pytest tests/ --ignore=tests/e2e -x"""

print("=" * 60)
print("Testing Skill Graduation Version Evolution")
print("=" * 60)

# Show current state
skill_file = WORKSPACE_BASE / "web_admin" / "skills" / "debug-pytest" / "SKILL.md"
print(f"\n[Before] SKILL.md exists: {skill_file.exists()}")
if skill_file.exists():
    content = skill_file.read_text()
    print(f"[Before] Content preview: {content[:200]}...")
    print(f"[Before] Has 'auto_generated: true': {'auto_generated: true' in content}")

# Attempt graduation with improved content
print("\n--- Graduating improved SOP ---")
success, path = graduate_single_sop(
    entry_id="test-upgrade-001",
    content=IMPROVED_SOP,
    session_key="web:admin:s:002",
    workspace_base_dir=WORKSPACE_BASE,
)

print(f"\n[Result] Success: {success}")
print(f"[Result] Path: {path}")

if success and path:
    new_content = Path(path).read_text()
    print(f"\n[After] New SKILL.md preview:\n{new_content[:500]}")

    history_dir = skill_file.parent / "skill_history"
    if history_dir.exists():
        backups = list(history_dir.iterdir())
        print(f"\n[After] Backup count: {len(backups)}")
        for b in backups:
            print(f"  - {b.name} ({b.stat().st_size} bytes)")
    else:
        print("\n[After] No skill_history directory (unexpected!)")
else:
    print("\n[After] Graduation did not succeed. Possible reasons:")
    print("  - Content body unchanged from existing SKILL.md")
    print("  - SKILL.md is user-authored (no auto_generated: true)")
    print("  - SOP name format invalid")

print("\n" + "=" * 60)
print("Done. Run again to verify 'unchanged content skips' behavior.")
print("=" * 60)

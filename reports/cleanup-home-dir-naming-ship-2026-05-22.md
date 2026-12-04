# Cleanup Home Dir Naming — Ship Report

**Date**: 2026-05-22
**Branch**: `feat/cleanup-home-dir-naming` (off `feat/multi-agent-delegate-v1.5-phase2`)
**Source change**: `openspec/changes/cleanup-home-dir-naming/`
**Pre-impl review**: Oracle architecture review on 2026-05-22 selected Option A (full migration). 4-slot review skipped — scope is small, decision is binary, no reverse-intuitive design choice.
**Triggering signal**: V1.5 Phase 2 sprint 2026-05-22 user feedback "为什么不是 ~/.pyclaw/agents/ 目录?" upon discovering team-shared sub-agent manifests had to live under `~/.openclaw/agents/`.

---

## TL;DR

PyClaw's home-directory naming is now uniform: every default reference to `~/.openclaw/{config,skills,agents}` is migrated to `~/.pyclaw/{config,skills,agents}`. The 6 existing `~/.pyclaw/` references (memory, workspaces, sandbox `allowWrite`) are unchanged; the 3 `~/.openclaw/` defaults flip; documentation follows.

Backward compatibility is 100% preserved for explicit configuration overrides. Users who set `managedSkillsDir` / `managedSubagentsDir` / config search path via `pyclaw.json` or environment variables continue to work without any migration.

A one-shot startup deprecation warning fires for users on defaults whose `~/.openclaw/{skills,agents}/` is populated but `~/.pyclaw/{skills,agents}/` is empty, with a literal `mv` migration command. Idempotent per process (logged exactly once per setting).

---

## Commits (4 atomic, on branch)

| Commit | Description | Test Δ |
|--------|-------------|:------:|
| `a02ff23` | feat(settings): migrate ~/.openclaw/ → ~/.pyclaw/ defaults + deprecation warning | +11 |
| `5911fc8` | chore: example config + registry docstring use ~/.pyclaw/ | 0 |
| `eb5fc9f` | docs(home-dir): migrate user-facing refs in zh+en docs | 0 |
| (this commit) | docs: ship report + README test count | 0 |

---

## Acceptance Criteria Verification

| # | Criterion | Status | Evidence |
|---|-----------|:---:|----------|
| AC1 | 8+ new deprecation tests pass | ✅ 11 new | `tests/unit/infra/test_settings_deprecation.py` (3 default migration + 2 explicit override + 5 conditional warning + 1 idempotent) |
| AC2 | 0 regression vs 2749 baseline | ✅ 2760 (+11) | full suite green |
| AC3 | All `~/.openclaw/` references in src/, tests/, configs/, user docs migrated to `~/.pyclaw/` | ✅ verified by grep | only `openclaw-analysis.md` (upstream description) and `architecture-decisions.md` historical update notes retain the legacy path |
| AC4 | Explicit JSON / env overrides continue to work | ✅ 2 dedicated tests | `test_explicit_override_managed_skills_dir`, `test_explicit_override_managed_subagents_dir` |
| AC5 | Deprecation warning fires conditionally | ✅ 4 conditional tests | populated+empty / fresh / overridden / migrated all covered |
| AC6 | Deprecation warning idempotent | ✅ 1 idempotent test | 3 calls → 1 WARNING |

**All AC verified offline. No real-machine smoke needed — change is filesystem-default + log-line, no UX surface.**

---

## What Changed

### Code (3 settings.py defaults + new helper)

```python
# Before
CONFIG_SEARCH_PATHS = [
    "pyclaw.json",
    "configs/pyclaw.json",
    "~/.openclaw/pyclaw.json",   # ←
]

class SkillSettings(BaseSettings):
    managed_skills_dir: str = "~/.openclaw/skills"   # ←

class SubAgentSettings(BaseSettings):
    managed_subagents_dir: str = Field(
        "~/.openclaw/agents",   # ←
        alias="managedSubagentsDir"
    )

# After
CONFIG_SEARCH_PATHS = [
    "pyclaw.json",
    "configs/pyclaw.json",
    "~/.pyclaw/pyclaw.json",
]

class SkillSettings(BaseSettings):
    managed_skills_dir: str = "~/.pyclaw/skills"
    # + model_post_init triggers _maybe_warn_legacy_home_dir(...)

class SubAgentSettings(BaseSettings):
    managed_subagents_dir: str = Field(
        "~/.pyclaw/agents",
        alias="managedSubagentsDir"
    )
    # + model_post_init triggers _maybe_warn_legacy_home_dir(...)
```

New module-level helper `_maybe_warn_legacy_home_dir()` checks legacy + new dirs, logs WARNING with `mv` hint when conditions match, idempotent via `_DEPRECATION_WARNING_FIRED` dict.

### Tests

- 11 new tests in `tests/unit/infra/test_settings_deprecation.py`
- 2 existing assertions updated (`test_builtin_tool_settings.py:105`, `test_prompt.py:124-126`)
- 6 fixture path updates in `test_registry.py` for semantic alignment with new defaults

### Docs (zh+en mirrored)

- `subagents.md` — 5 refs each
- `skill-hub-compatibility.md` — 4 refs each
- `configuration.md` — 2 refs each
- `architecture-decisions.md` — D6 + D14 retain historical context as 2026-05-22 update note

### Example config

- `configs/pyclaw.example.json:104` — `managedSkillsDir` default

### Module docstring

- `src/pyclaw/core/agent/subagent/registry.py:9` — layer 2 description

---

## What Was NOT Changed

- **`docs/{zh,en}/openclaw-analysis.md`** — describes upstream TypeScript OpenClaw project; `~/.openclaw/openclaw.json` references there are historically accurate and intentional.
- **SKILL.md `metadata.openclaw:` frontmatter** — cross-ecosystem skill metadata convention, separate concern.
- **ClawHub `handle: openclaw` org name** — that's the GitHub organization, unrelated to PyClaw home dir.
- **Redis key prefix override tests using literal `"openclaw:"`** — those test user override capability with a non-default value, not the default itself.
- **JSON config keys `managedSkillsDir` / `managedSubagentsDir`** — public stable API, renaming is V2 scope at best.

---

## Migration Guide for Existing Users

| User population | Action required | Why |
|---|---|---|
| **Fresh install** | None | `~/.pyclaw/` from day 1, no legacy data exists |
| **Explicit config override** (`managedSkillsDir` / `managedSubagentsDir` in `pyclaw.json` or env var) | None | Override always wins over default; deprecation warning suppressed |
| **Default settings + populated `~/.openclaw/`** | Run `mv ~/.openclaw ~/.pyclaw` (or `ln -s`), then restart PyClaw | Startup WARNING flags this; `mv` is the literal migration command |
| **Default settings + empty `~/.openclaw/`** | None | No data to migrate; deprecation warning is silent |
| **Already-migrated users** (both dirs exist) | None | Warning is silent when new dir is populated |

The runner continues to work pre-migration if the warning is ignored; it just stops resolving managed-layer manifests/skills until the user moves the data. Other discovery layers (workspace / project / personal cross-ecosystem) remain functional.

---

## Test Statistics

```
Pre-cleanup baseline (post Phase 2 ship):  2749 passed, 32 skipped
Post-cleanup ship:                          2760 passed, 32 skipped  (+11 / 0 regression)

Breakdown:
  3 default migration assertions   (+3)
  2 explicit override tests        (+2)
  5 conditional warning tests      (+5)
  1 idempotent test                (+1)
                                   ----
                                    +11
```

---

## References

- OpenSpec change: `openspec/changes/cleanup-home-dir-naming/`
- Predecessor (Phase 2): `reports/multi-agent-delegate-v15-phase2-ship-2026-05-22.md`
- Oracle review trail: review session 2026-05-22 selected Option A from {A: full migration, B: keep + document, C: dual-path fallback, D: configurable home-dir setting}; rationale "the ~/.openclaw/ compat rationale is dead weight, every alternative adds code/docs to accommodate a non-existent use case"
- KNOWN-ISSUES L10 → mark resolved post-archive

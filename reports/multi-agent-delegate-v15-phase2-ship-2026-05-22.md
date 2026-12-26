# Multi-Agent Delegate V1.5 Phase 2 — Ship Report

**Date**: 2026-05-22
**Branch**: `feat/multi-agent-delegate-v1.5-phase2`
**Source change**: `openspec/changes/add-multi-agent-delegate-v15-phase2/`
**Source design doc**: `.sisyphus/plans/2026-05-22-multi-agent-delegate-v1.5-phase2.md`
**Predecessor**: Phase 1 archived 2026-05-22 (`add-multi-agent-delegate-v15-phase1`)
**Trigger**: real-machine smoke (Phase 1) — users reported 51-66s of UI silence during fan-out execution
**Pre-impl review**: 4-slot parallel review (Oracle + Ground-truth + Cross-consistency + Adversarial). Findings: 4 🔴 + 9 🟡 + 6 🟢. All P0/P1 resolved + 1 PEF (L8) handled in Commit 1 before Phase 2 work began.

---

## TL;DR

Phase 2 of V1.5 multi-agent delegate ships:

- **Streaming sub-agent progress** at three boundaries per turn (Q1=C): turn-start (`thinking`/`tool_calling`), per-tool-start (`tool_running` + `current_tool`), per-tool-end (`tool_calling` + `current_tool=null`); plus terminal events (`completed`/`failed`/`aborted`) covered by an outer `try/except` that handles arbitrary exceptions and `asyncio.CancelledError`.
- **250ms cross-sibling batching** (Q2=C): `SubagentProgressEmitter` coalesces high-frequency updates into one `SubagentProgressBatch` per window; latest-wins per `sub_session_id`; `_dirty=False` cleared **before** `await sink(batch)` (Adversarial finding C race fix).
- **Schema BBA + aborted** (Q3): no `tokens_so_far` (mid-execution estimate unreliable), no `partial_text` (boundary conflict with V1 byte-identical), 6-state `partial_status` enum (Pydantic Literal).
- **Web SPA UI** (Q4=B): 5-color palette hashed by `subagent_name` (oracle=purple / explore=green / librarian=blue / adversarial=orange / fallback=gray); `SubagentTrace` component with 3px colored left border + status icon + turn counter + current_tool + duration; live updates via Zustand `subagentProgress` map keyed by `sub_session_id`.
- **Feishu CardKit UI** (Q5=C): dedicated `subagents_status` markdown element, replaced (not appended) per batch; emoji-aligned palette (🟣🟢🔵🟠⚪); shared `self._seq` under `asyncio.Lock` (defensive; runtime CardKit per-card vs per-element scope verified at smoke).
- **Sink architecture** (Decision 9): emitter delivery bypasses runner async generator (which is blocked inside `await execute_tool_calls`); channel registers `subagent_progress_sink` callable in `tool_ctx.extras` at runner construction; emitter calls it directly. Mirrors Phase 1 `tool_approval_hook` pattern.
- **omit_streaming_progress manifest toggle** (DI-3): default `False` (Phase 1 manifests upgrade to streaming visibility automatically); token-economy sub-agents (`summarizer`, `reviewer`) opt out by setting `True`.
- **V1 single-spawn byte-identical** (DI-1, AC9): N=1 sub_agent calls **DO** enter `_run_subagent_parallel_bucket` (the classifier routes all sub_agent calls there regardless of N). The byte-identical guarantee is enforced by **two internal guards inside the bucket**: `accepted_n >= 2` gates emitter construction, `if batch_id is not None` gates extras mutation. The spec explicitly documents this as a correction to the brainstorm doc which originally claimed "bucket not entered for N=1".

**Tests**: 55 new (11 dataclass + 2 manifest + 8 emitter + 8 executor emit + 7 bucket integration + 2 runner sink + 9 Feishu + 8 invariants + 3 e2e gated). Total **2749 passed (+55), 32 skipped, 0 regression**. 14 OH-2 byte-stability tests still pass. 17 V1 + Phase 1 invariant tests still pass.

**Bonus**: Pre-existing live bug L8 (Web SPA tool-call args drift, Python sent `arguments`, TS read `args`) found by Ground-Truth slot during 4-slot review; fixed in Commit 1 (`3918735`) by aligning to OpenAI/Anthropic API standard `arguments` field name across both languages.

---

## Commits (10 atomic, all on branch)

| Commit | Section | Description | Test Δ |
|--------|---------|-------------|:------:|
| `3918735` | PEF L8 | fix(web): align Python↔TS tool-call args field name to `arguments` | (cross-lang) |
| `f8c2a85` | Schema | feat(models): add SubagentProgressItem + SubagentProgressBatch dataclasses | +11 |
| `97914b3` | Manifest | feat(subagent): add omit_streaming_progress manifest field | +2 |
| `70e4459` | Emitter | feat(runner): SubagentProgressEmitter with 250ms batching + race fix | +8 |
| `06ea5c0` | Executor | feat(subagent): emit progress at turn/tool boundaries in `_loop` + outer try/except terminal | +8 |
| `bc589b0` | Bucket | feat(runner): inject emitter into fan-out bucket lifecycle | +7 |
| `45e717b` | Web wire | feat(web): forward SubagentProgressBatch via SSE sink callback | +2 |
| `582f8a6` | Web SPA | feat(web): render sub-agent progress with 5-color palette | (frontend) |
| `718e595` | Feishu | feat(feishu): render sub-agent progress in subagents_status card element | +9 |
| `ab44994` | Invariants | test(subagent): V1.5 Phase 2 invariants regression suite | +8 |
| `98c014f` | E2E | test(e2e): real-LLM Phase 2 streaming verification (AC5 + AC9) | (gated) |

---

## Acceptance Criteria Verification

| # | Criterion | Target | Status | Evidence |
|---|-----------|--------|:---:|----------|
| AC1 | New tests pass | ≥22 | ✅ 53 collected | `pytest` of 7 Phase 2 test files |
| AC2 | 8 V1 + 4 Phase 1 invariants | all pass | ✅ 17 tests | `test_multi_agent_v15_phase1_invariants.py` (9) + `test_multi_agent_v15_phase2_invariants.py` (8) |
| AC3 | 0 regression vs 2694 baseline | 2694+ | ✅ 2749 (+55) | `pytest tests/ --ignore=tests/e2e` |
| AC4 | OH-2 14 byte-stability tests | all pass | ✅ 14/14 | `test_frozen_prefix_byte_stability.py` |
| AC5 | Real-LLM ratio < 1.5× | < 1.5× | ⏳ user-run | `test_phase2_no_regression_on_phase1_wall_clock_ratio` (gated, auto-skip without `PYCLAW_LLM_API_KEY`) |
| AC6 | Web smoke ≤1s first card visible at N=3 | manual | ⏳ smoke | See "Manual Smoke Checklist" below |
| AC7 | Feishu 250ms cadence | manual | ⏳ smoke | See "Manual Smoke Checklist" below |
| AC8 | Cross-language protocol mirror | both sides | ✅ verified | Python `SERVER_SUBAGENT_PROGRESS = "subagent_progress"` ↔ TS `WSServerSubagentProgress.type: 'subagent_progress'` |
| AC9 | V1 single-spawn byte-identical | no events | ✅ 3 tests | `test_n1_single_spawn_does_not_construct_emitter_v1_byte_identical`, `test_v1_byte_identical_n1_no_phase2_extras_present`, `test_no_emit_when_emitter_absent_v1_byte_identical` |
| AC10 | Ship report | this doc | ✅ written | this file |

**Offline-verifiable AC: 7/10 ✅. Runtime AC (5/6/7): 3 pending real-machine smoke**.

---

## Invariant Preservation

### 8 V1 architectural invariants

| # | Invariant | Phase 2 Status | Evidence |
|---|-----------|:---:|----------|
| 1 | Tier inheritance is structural | ✅ | Phase 1 invariant test suite passes |
| 2 | Sandbox shared (same SandboxPolicy instance) | ✅ | `test_invariant_2_sandbox_shared_under_phase2_emitter` |
| 3 | Memory tools blocked | ✅ | `_BLOCKED_MEMORY_TOOLS` unchanged |
| 4 | Depth-1 (sub-agents cannot spawn sub-agents) | ✅ | Bucket + executor depth check unchanged |
| 5 | Abort propagation (parent → all children) | ✅ | `test_invariant_5_abort_propagation_under_phase2_emitter` |
| 6 | Workspace shared | ✅ | `test_invariant_6_workspace_shared_under_phase2_emitter` |
| 7 | Audit complete (every spawn → `subagent_invocation`) | ✅ | Phase 1 audit emission unchanged |
| 8 | License-clean (zero bundled personas) | ✅ | No persona changes |

### 4 Phase 1 fan-out invariants

| Invariant | Status | Evidence |
|-----------|:---:|----------|
| `parallel_batch_id` correlation | ✅ | `test_phase1_invariant_parallel_batch_id_under_phase2_emitter` (batch in extras + emitter batch matches) |
| Fail-soft semantics | ✅ | Phase 1 fail-soft tests still pass; emitter does not interfere with `_execute_subagent_with_failsoft` exception wrapping |
| Parent abort propagation | ✅ | `test_invariant_5_abort_propagation_under_phase2_emitter` |
| `max_parallel_per_turn` rate limit | ✅ | `test_phase1_invariant_max_parallel_under_phase2_emitter` (rejected calls don't see emitter) |

### OH-2 frozen prefix byte-stability (14 tests)

✅ All 14 pass under Phase 2. Verified by `pytest tests/integration/core/test_frozen_prefix_byte_stability.py` exit 0. The Phase 2 supervisor advisory (Phase 1) is unchanged; progress emit is dynamic / per-turn / out-of-band, never enters frozen prefix.

### V1 single-spawn (N=1) byte-identical

✅ 3 dedicated tests + 17 invariant tests demonstrate that:

1. The bucket IS entered for N=1 (factual correction to original spec wording)
2. Inside the bucket, `accepted_n >= 2` blocks emitter construction
3. `if batch_id is not None` blocks extras mutation (`per_call_ctx = parent_context` unchanged)
4. Even with sink registered (typical Web/Feishu case), zero `SubagentProgressBatch` events are emitted at N=1

This is the most important Phase 2 backward-compat guarantee. The DI-1 sign-off captured the user's explicit confirmation of the corrected mental model.

---

## Architectural Decisions Audit

10 design decisions documented in `design.md`:

1. **Decision 1**: Emitter ownership in `_run_subagent_parallel_bucket`, not executor — minimum new context machinery, reuses Phase 1's `dataclasses.replace(extras)` pattern.
2. **Decision 2**: Single `asyncio.Task` flush loop with `try/finally` cleanup — `flush_final()` + `cancel()` + `suppress(CancelledError)` order; sink failure during final drain doesn't leak the task.
3. **Decision 3**: Dict-overwrite by `sub_session_id` + race-safe `_dirty` ordering (clear BEFORE await) — Adversarial finding C addressed.
4. **Decision 4**: Schema BBA + aborted (no tokens, no partial_text, 6-state) — including explicit `SubagentProgressBatch` field list (`parallel_batch_id`, `batch_seq`, `items`).
5. **Decision 5**: `omit_streaming_progress` manifest toggle (default false) — OH-3 omit-toggle pattern continuation.
6. **Decision 6**: Web channel pass-through; SPA owns rendering — backend never sends color, frontend hashes name → palette.
7. **Decision 7**: Feishu single dedicated `subagents_status` element — 4 QPS max per card, well under CardKit limit.
8. **Decision 8**: Hardcoded 5-color palette deterministic hash — V2 may expose to settings if enterprise theming requested.
9. **Decision 9 (NEW from review)**: Sink bypasses runner async generator (channel-direct push) — runner is `await`-blocked during fan-out and physically cannot yield new events; sink callable in `extras` is the only viable architecture.

---

## 4-Slot Pre-Implementation Review Outcomes

Review followed `DailyWork/reviews/spec-review-methodology-lessons.md` v3 protocol with 4 parallel agents. All findings triaged before any implementation work began:

| Severity | Count | Disposition |
|----------|:---:|----|
| 🔴 BLOCKING | 4 | All addressed in spec/design revision (R1-R6 in finding-alignment matrix) |
| 🟡 IMPORTANT | 9 | All addressed (R7-R12) |
| 🟢 NICE-TO-HAVE | 6 | Documented for V2 follow-up |
| **PEF** (Pre-Existing) | 1 | L8 cross-language drift fixed in Commit 1 (`3918735`) before Phase 2 work |

Notable finding-alignment data points:

- 4/4 slots independently identified the N=1 routing factual error → DI-1 user sign-off captured
- 1/4 slot (Oracle) identified the sink architectural gap → escalated to Decision 9 with explicit alternatives-considered audit
- 1/4 slot (Adversarial) identified the `_dirty` race → fixed in emitter implementation
- 1/4 slot (Ground-Truth) identified the L8 PEF → fixed before Phase 2 work began

---

## DI-1 ~ DI-6 User Sign-Off Audit

| DI | Reverse-intuitive decision | User confirmed |
|----|----|:---:|
| DI-1 | N=1 enters bucket; byte-identical via internal guards (NOT routing bypass) | ✅ |
| DI-2 | Sink callback bypasses runner generator (Decision 9) | ✅ |
| DI-3 | `omit_streaming_progress` defaults to `False` | ✅ |
| DI-4 | Failed sub-agent terminal event is best-effort (outer try/except, but emitter.update() failure can lose terminal) | ✅ |
| DI-5 | AC criterion changed from "≥3 batches" to "≥1 batch + all 3 terminal" | ✅ |
| DI-6 | PEF L8 fixed in Phase 2 sprint, not separate change | ✅ |

---

## Manual Smoke Checklist (Phase 6 — runtime AC verification)

The following AC must be verified on real running infrastructure. Pytest cannot drive a browser or Feishu group from CI.

### AC5: Real-LLM e2e

```bash
PYCLAW_LLM_API_KEY=<from-config> \
PYCLAW_LLM_API_BASE=http://gateway.example.com/anthropic \
PYCLAW_LLM_MODEL=anthropic/ppio/pa/claude-sonnet-4-6 \
.venv/bin/pytest tests/e2e/test_subagent_v15_phase2_live.py -v --no-header
```

Expected: 3 passed, ratio < 1.5× printed by `test_phase2_no_regression_on_phase1_wall_clock_ratio`.

### AC6: Web smoke

1. Start server: `./scripts/start.sh`
2. Open `http://localhost:8000`, login (default admin / changeme)
3. Send prompt that triggers N=3 fan-out (e.g., "用 oracle / explore / librarian 各做一件事并对比答案")
4. Observe execution trace panel:
   - 3 indented colored card-rows appear in `<SubagentTrace>` within ≤1s of dispatch
   - Each card shows live updates: turn counter, current_tool changes, duration
   - Terminal states show ✓ (completed) / ✕ (failed) / ⏹ (aborted) icons
   - DOM inspector confirms no scroll jank during 250ms-cadence updates

### AC7: Feishu smoke

1. Configure Feishu test bot in `configs/pyclaw.json`
2. Restart server with Feishu channel enabled
3. Send same N=3 fan-out prompt in private chat
4. Observe streaming card:
   - `subagents_status` element shows 3-emoji bullet list (🟣🟢🔵)
   - Element replaces every ~250ms (not every text token)
   - Terminal icons (✅/❌/⏹) appear correctly
   - Server log shows no CardKit `99991663` rate-limit warnings
5. Tail audit log: `tail -f logs/pyclaw.log | grep parallel_batch_id` — same UUID across all 3 sibling `subagent_invocation` events

If any smoke step fails, file a follow-up issue and document in this report's "Known Limitations" section before archiving.

---

## Known Limitations + V2 Follow-ups

- **Failed sub-agent terminal event is best-effort**: if `emitter.update()` itself raises (wrapped in `try/except` per `_loop` invariants), the terminal event may be lost. Audit log still records the failure; UI may briefly show stuck `tool_running`. V2: emitter could synthesize default `failed` terminal at `flush_final()` time for any `sub_session_id` without a terminal status.
- **Custom sub-agent names get gray fallback**: 4 named colors (oracle/explore/librarian/adversarial) + 1 fallback. With 3+ custom-named sub-agents in same fan-out, all gray. V2: hash-based rotation through 5+ distinct colors.
- **Feishu CardKit `sequence` scope unverified**: shared `self._seq` under `asyncio.Lock` is most defensive (works whether per-card or per-element). Smoke step #5 above will determine actual behavior; if per-element, lock can be relaxed in a follow-up.
- **No `tokens_so_far` / `partial_text` fields**: deferred to V2 (token estimate unreliable due to prompt cache; partial_text breaks V1 byte-identical boundary).
- **No nested-tree UI for depth>1**: depth-1 invariant makes flat-with-indent sufficient. V2 will revisit when Phase 3 cross-agent handoff possibly introduces multi-hop chains.
- **No adaptive flush throttle**: 250ms is hardcoded. V2 may add `SubAgentSettings.streaming_flush_interval_ms` if smoke shows the value is wrong.

---

## Test Statistics

```
Pre-Phase-2 baseline (post Phase 1 ship):  2694 passed, 32 skipped
Phase 2 + L8 fix:                          2749 passed, 32 skipped  (+55 / 0 regression)

Breakdown:
  L8 fix (cross-lang):              +0 (no test delta, behavior fix)
  Schema dataclasses:              +11
  Manifest field:                   +2
  Emitter module:                   +8
  Executor emit points:             +8
  Bucket integration:               +7
  Web channel sink wiring:          +2
  Web SPA UI:                       +0 (frontend, tsc -b clean)
  Feishu CardKit:                   +9
  Phase 2 invariants regression:    +8
  E2E (gated):                      +3 (auto-skip without API key)
                                    ----
                                    +55 + 3 e2e = 58 new tests
```

---

## References

- Phase 1 design doc: `.sisyphus/plans/2026-05-21-multi-agent-delegate-v1.5.md`
- Phase 2 design doc: `.sisyphus/plans/2026-05-22-multi-agent-delegate-v1.5-phase2.md`
- Phase 1 ship report: `reports/multi-agent-delegate-v15-phase1-ship-2026-05-22.md`
- Handoff: `DailyWork/handoff/handoff-2026-05-22-phase1-shipped-phase2-start.md`
- Spec methodology v3: `DailyWork/reviews/spec-review-methodology-lessons.md`
- KNOWN-ISSUES (L8 resolved entry): `DailyWork/planning/KNOWN-ISSUES.md`
- ROADMAP entry to be updated post-merge: `DailyWork/planning/ROADMAP.md` § Multi-Agent Delegate

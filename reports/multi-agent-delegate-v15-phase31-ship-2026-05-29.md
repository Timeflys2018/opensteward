# V1.5 Phase 3.1 Ship Report — Cross-Agent Handoff Chain UI Rendering

**Ship date**: 2026-05-29
**Branch**: `feat/multi-agent-delegate-v1.5-phase31-chain-ui` (merged ff to main, deleted)
**Final commit on main**: `e6522b8`
**Predecessor**: Phase 3 (`reports/multi-agent-delegate-v15-phase3-ship-2026-05-29.md`)

---

## TL;DR

Phase 3.1 closes the Phase 3 deferred item: web SPA + Feishu CardKit chain UI rendering for sequential N=1 chain dispatches. Backend `SubagentProgressEmitter` activation gate widened from `accepted_n >= 2` to `accepted_n >= 2 OR has_accepted_chain_dispatch`. Schema field `parallel_batch_id` hard-renamed to `progress_batch_id` across 27 active rename targets (29 total grep hits minus 2 retained ship reports). 7 atomic commits, **2949 unit/integration tests pass (was 2937 baseline, +12)**, 1/1 real-LLM e2e passes (19s, captured chain_id in SSE pipeline), 0 regression. Cap_exceeded synthetic emission unification deferred to Phase 3.2 (architectural temporal-ordering blocker discovered in Round-1 review).

---

## Why this Phase exists

Phase 3 (archived `2026-05-29-add-multi-agent-delegate-v15-phase3`) shipped supervisor-mediated cross-agent handoff: backend chain_id propagation, audit fields, advisory variants, frontend `SubagentTrace.tsx` chain rendering code (top dashed border + `↳ from <X>` label), and feishu `streaming.py` chain prefix. Phase 3 ship report explicitly listed "Web SPA + Feishu CardKit chain UI rendering" as deferred, because `SubagentProgressEmitter` only activated on fan-out `accepted_n >= 2` — Phase 3's canonical sequential N=1 chain pattern (turn N dispatches sub-agent A → A emits `request_handoff` → turn N+1 dispatches sub-agent B for the chain) never triggered the emitter, leaving the SSE pipeline empty for chain dispatches.

Phase 3 user-observable consequence (verified in real-LLM smoke):
- Audit log carries `handoff_chain_id` for chain dispatches ✓
- Web UI trace shows `Trace · 2 tools · ...` (generic tool-call render path)
- Web UI does NOT show dashed top border or `↳ from coder ·` label
- Backend invariants intact, frontend visual signals dead.

Phase 3.1 makes the existing frontend code reachable by activating the emitter for chain N=1 dispatches.

---

## What Changed

### Backend (5 src files modified, 6 considered)

1. **`src/pyclaw/models/agent.py`** — `SubagentProgressBatch.parallel_batch_id` field renamed to `progress_batch_id`.
2. **`src/pyclaw/core/agent/tools/subagent_progress_emitter.py`** — ctor kwarg + internal `_parallel_batch_id` renamed.
3. **`src/pyclaw/core/agent/tools/registry.py`** — three sites renamed (ctor call, per_call_extras key, `_emit_fanout_rate_limited_audit` kwarg + payload key) PLUS activation gate widened from `accepted_n >= 2` to `accepted_n >= 2 OR has_accepted_chain_dispatch` where `has_accepted_chain_dispatch = any(call.get("id") in handoff_extras_by_call_id for _, call in accepted)`. Defensive intersect with the post-rate-limit `accepted` list per Oracle F2 finding.
4. **`src/pyclaw/core/agent/runner.py`** — cap_exceeded synthetic batch ctor kwarg renamed (no logic change; cap_exceeded unification deferred to Phase 3.2).
5. **`src/pyclaw/core/agent/subagent/tool.py`** — `_emit_spawn_audit` reads new extras key + emits new JSON key.
6. **`src/pyclaw/channels/web/chat.py`** — SSE serialization key renamed.

### Frontend (1 src file)

- **`web/src/types.ts`** — `WSServerSubagentProgress.data.parallel_batch_id` → `progress_batch_id`. `SubagentTrace.tsx` and `chat.ts` reducer unchanged (already correctly read per-item `handoff_chain_id` + `from_subagent`).

### Tests

- **11 existing tests renamed** (`parallel_batch_id` → `progress_batch_id`): 6 unit + 4 integration + 1 e2e.
- **+8 new unit tests** for Phase 3.1 invariants:
  - `test_subagent_progress_emitter_chain_activation.py` (5 tests): chain N=1 activation, non-chain N=1 inactivation, defensive non-accepted edge, mixed batch shared emitter, two chains same batch
  - `test_executor_chain_field_threading.py` (3 tests): chain field threading verification
- **+4 new integration tests** in `test_multi_agent_v15_phase31_invariants.py`: V1 byte-identical no-chain-no-emitter, chain N=1 emits with chain fields, progress_batch_id correlates within batch, independent namespaces across invocations.
- **+1 new gated e2e test** `test_subagent_v15_phase31_live.py` — real-LLM chain dispatch produces SubagentProgressBatch with chain_id.

### Documentation

- `docs/en/subagents.md` (5 references), `docs/zh/subagents.md` (5), `README.md` (1), `README_EN.md` (1), `CHANGELOG.md` (1) — all renamed.
- `reports/multi-agent-delegate-v15-phase{1,2}-ship-2026-05-22.md` PRESERVED as historical (old field name retained for accuracy).

### OpenSpec

- 5 capability deltas synced to main specs (`multi-agent-delegate`, `subagent-system`, `web-chat`, `builtin-tools`, `web-frontend`).
- 1 minor wording fix in `multi-agent-delegate/spec.md` (post-sync) to add SHALL keyword to two RENAMED requirement bodies.
- `prompt-budget`: NO change (Phase 3 advisory variants A/B/C/D content correct).

---

## Commits (7 atomic)

```
9c050ce feat(subagent): rename parallel_batch_id -> progress_batch_id (BREAKING)
d092c71 feat(subagent): activate progress emitter for accepted N=1 chain dispatch
1819f05 test(subagent): verify chain context threads into progress items for N=1 chain path
91dcd90 feat(web): rename parallel_batch_id -> progress_batch_id in frontend type
e927172 test: rename parallel_batch_id -> progress_batch_id across test suite
d725baf test: V1.5 Phase 3.1 invariants regression suite + e2e for chain progress
e6522b8 docs: rename parallel_batch_id -> progress_batch_id in user-facing docs
```

---

## Verification

### Test stats

- **Unit + integration**: 2949 passed, 32 skipped, 0 fail (was 2937 + 12 new = 2949)
- **Real-LLM e2e**: 1/1 passed in 19s. Captured 1 SubagentProgressBatch with `handoff_chain_id="12b66ed297fa474daee7e7b02c850806"` reaching the SSE pipeline.
- **Frontend**: `tsc --noEmit` clean
- **LSP diagnostics**: 0 errors in modified src files
- **Cross-language coverage check**: `grep -rn "parallel_batch_id" src/ tests/ web/src/ docs/ README.md README_EN.md CHANGELOG.md` returns ZERO matches. (`openspec/specs/` retains intentional "RENAMED from" / "SHALL NOT contain" annotations.)
- **OpenSpec validation**: 48/49 specs pass strict (1 pre-existing failure in `subagent-system` requirement 10 about `.claude/skills/` discovery — unrelated to Phase 3.1, predates this change. PEF triage: `pre-existing-friction`.)

### Invariants preserved

- 14 OH-2 frozen-prefix byte-stability invariants: ✓ (parallel_batch_id was never in frozen prefix)
- 9 V1.5 Phase 1 (parallel fan-out, fail-soft, batch_id, max_parallel_per_turn): ✓ (modulo schema rename)
- 8 V1.5 Phase 2 (streaming progress emit, 6-state machine, 250ms batching): ✓
- 20 V1.5 Phase 3 (handoff matching, hop cap, advisory variants, audit fields): ✓
- 4 NEW Phase 3.1 invariants (test_multi_agent_v15_phase31_invariants.py): ✓

### V1 byte-identical guarantee

Tightened from "single sub_agent dispatch (N=1) is byte-identical to V1" to "single sub_agent dispatch where `accepted_n == 1` AND `has_accepted_chain_dispatch` is False is byte-identical to V1". Phase 1/2 fan-out behavior unchanged (modulo field rename, which is schema-only). Test `test_v1_n1_no_chain_no_emitter_no_progress_events` validates ZERO SubagentProgressBatch events emitted under non-chain N=1 dispatch.

---

## 4-slot Pre-implementation Review (2 rounds)

**Round 1** (4 parallel reviewers): 5 unique 🔴 (Oracle F1 cap_exceeded temporal + F2 activation predicate, Cross B1 test count mismatch, Adversarial C4/C6 confirmed F1 + C11 docs coverage gap), 5+ 🟡, 3 🟢. Verdict: NEEDS-REVISION.

**Round 2** (4 parallel reviewers re-verifying R1 fixes): Oracle READY, GT READY, Cross 1 🔴 (proposal stale cap_exceeded language) + 3 🟡 (Goals stale, count arithmetic, line 224 spec inconsistency), Adversarial NEEDS-REVISION (1 🔴 detected was actually already-fixed Goal #2; rest minor). Verdict: NEEDS-REVISION-AGAIN.

**Round 2 fixes** applied: proposal lines 11+33 reflect deferral, design Goals item 2 marked DEFERRED, design D4 table count arithmetic (29/132/27 active), spec line 224 aligned with ADDED requirement's refined predicate, `call.id` → `call.get("id")` notation harmonized.

**Phase 6 final integration pass**: 4 coherence checks all passed.

---

## Architectural Decisions

### D1: Activation gate — `has_accepted_chain_dispatch` (defensive intersect form)

The widened predicate explicitly intersects `pending_handoff_dispatch_extras` keys with the post-rate-limit `accepted` list. Under current `runner.py` ordering, cap-exceeded calls are stripped from `response.tool_calls` before `pending_handoff_dispatch_extras` is computed, so a rate-limited chain call cannot end up in the dict — but the spec requires the explicitly-correct predicate to remain robust under future Phase 3.2/4 runner restructuring.

### D2: Phase D — verification-only

Round-1 GT review revealed `executor.py:487-502` already populated chain fields on `SubagentProgressItem`. The threading code was implemented in Phase 3 but unreachable for N=1 chain dispatch because the emitter never activated. Phase 3.1 adds 3 verification tests, no new threading code.

### D3: Cap_exceeded unification — DEFERRED to Phase 3.2

Round-1 review (Oracle F1 + Adversarial C4/C6/C8) discovered `_emit_cap_exceeded_synthetic_progress` at `runner.py:846` fires BEFORE `execute_tool_calls` at `runner.py:863` constructs the emitter. Therefore the originally-proposed unification is architecturally impossible without runner restructuring (move emitter construction earlier OR defer synthetic emission and pass emitter reference back). Out of scope for Phase 3.1's chain-UI rendering goal; Phase 3.2 will address. When chain dispatch + cap_exceeded coexist same turn, frontend gets two `SubagentProgressBatch` events with different `progress_batch_id` (deferred-state behavior). Frontend reducer keys items by `sub_session_id`, so no collision occurs.

### D4: Hard rename `parallel_batch_id` → `progress_batch_id`

Per blind-spot 14 cleanup-change SOP — solo developer, no external SOC consumers, no shim. 27 active rename targets (29 total grep hits minus 2 retained ship reports + Phase 3 archive read-only). Schema semantics expand from "parallel fan-out batch ID" to "a batch of dispatches whose progress is tracked by a single emitter".

### D5: V1 byte-identical invariant tightening

Wording shifts from "N=1" to "N=1 AND `has_accepted_chain_dispatch` is False". Aligns exactly with activation gate predicate. Avoids exception accumulation per blind-spot 12.

### D6: Frontend zero code change

Verified: `SubagentTrace.tsx` reads `item.handoff_chain_id` + `from_subagent` (lines 66-68, 117-118), `chainBorderColor()` already implemented. Phase 3.1 only renames the TS type field. The frontend behavior changes from "never receives chain items" to "receives chain items for N=1 chain dispatch" — but the rendering code is unchanged.

---

## Real-LLM E2E Evidence

```
[Phase 3.1 E2E] captured=1 batches, items=1, chain_items=1,
distinct_chain_ids={'12b66ed297fa474daee7e7b02c850806'}
PASSED in 19.05s
```

The e2e test sends a chain prompt to real LLM (Mify proxy `anthropic/ppio/pa/claude-sonnet-4-6`), the LLM dispatches `coder` (which calls `request_handoff`), then dispatches `reviewer` with verbatim task. The runner activates the emitter for the reviewer dispatch (Phase 3.1 widened gate), the emitter flushes a `SubagentProgressBatch` to the captured sink, and the item's `handoff_chain_id` is populated. End-to-end SSE pipeline verified.

---

## Outstanding Items / Deferred to Phase 3.2

- **Cap_exceeded synthetic unification**: see D3 above. Phase 3.2 will restructure runner to pass emitter reference into bucket OR defer synthetic emission until after `execute_tool_calls` returns.
- **Pre-existing `subagent-system` spec validation failure**: requirement 10 ("Cross-ecosystem skill discovery extended to `.claude/skills/`") lacks SHALL/MUST in first paragraph. Predates Phase 3.1. PEF: `pre-existing-friction`. Recorded for future cleanup.

## Phase 3.2 Scaffold

To be created post-ship: `openspec new change add-multi-agent-delegate-v15-phase32-cap-exceeded-unification`. Scope: restructure runner so `_emit_cap_exceeded_synthetic_progress` enqueues into the emitter's `_states` map at the proper lifecycle position. Reference D3 of Phase 3.1 design for alternatives B and C.

---

## References

- Phase 3.1 archive: `openspec/changes/archive/2026-05-29-add-multi-agent-delegate-v15-phase31-chain-ui/`
- Phase 3 ship report: `reports/multi-agent-delegate-v15-phase3-ship-2026-05-29.md`
- Spec review methodology: `DailyWork/reviews/spec-review-methodology-lessons.md` (blind-spots 11, 13, 14 directly informed this design)
- Phase 3.1 design + 4-slot review trail: archived at `openspec/changes/archive/2026-05-29-add-multi-agent-delegate-v15-phase31-chain-ui/{proposal,design,tasks}.md`

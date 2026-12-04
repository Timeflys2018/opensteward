# Multi-Agent Delegate V1.5 — Design Doc

**Date**: 2026-05-21
**Author**: Sisyphus + 用户 (brainstorm session)
**Status**: ✅ Phase 1 设计批准 (2026-05-21), 待写实施计划
**Source ROADMAP entry**: `DailyWork/planning/ROADMAP.md` § "Multi-Agent Delegate 调研 + 战略决策 (2026-05-21)" line 117
**Predecessor**: Sprint 5 sub-agent V1 (shipped 2026-05-18, archived in `openspec/changes/archive/2026-05-18-add-subagent-system/`)
**Brainstorm transcript**: 2026-05-21 session, 8 个澄清问题, 全部决策已固化到下方第 3 节

---

## 1. Goal

将 PyClaw sub-agent V1 扩展为支持**企业级多代理委派**, 不重建 runtime, 全增量。

V1 audit 暴露 5 项缺口 (ROADMAP § 1):

1. 无并行 fan-out
2. 无 cross-agent handoff
3. 无 streaming
4. 无 result reducer
5. 子代理之间无共享上下文

**Phase 1 解决 #1 fan-out + #4 reducer + 1 项 fan-out 派生需求 (per-task abort 隔离) + 1 项 LLM 引导 (supervisor 提示词)**, 共 4 项 feature:

1. 并行 fan-out (主代理同 turn N 个 sub_agent tool_call)
2. Per-task abort 隔离 (一个失败不沉同批次, fan-out 派生需求)
3. Result reduction (N 条结果统一汇总, 缺口 #4)
4. Supervisor 提示词 (LLM 学会自然 fan out)

**Phase 2** 解决缺口 #3 streaming; **Phase 3** 解决缺口 #2 handoff。**缺口 #5 (子代理共享上下文)** 推到 V2+ — 与"分布式状态"概念冲突, 跟 ROADMAP § 5 V2+ 远期对齐。

**Non-goals** (explicit out of scope, see ROADMAP § 3.1):

- ❌ LangGraph-style DAG runtime
- ❌ Hermes-style RPC mesh
- ❌ Claude Code-style git worktree fork
- ❌ CrewAI-style role-playing personas

**Phase 化**: V1.5 拆为 3 个独立 ship 的 phase, 每个都 backward-compatible:

| Phase | 范围 | 工程量 | 触发条件 |
|---|---|---|---|
| **Phase 1** (本文) | F1 audit + F4 reducer + F5 abort + F7 prompt | 3.5-5 天 | 即刻 |
| **Phase 2** | F2 streaming (Web exec trace + 飞书 CardKit) | 3-5 天 | Phase 1 ship 后 + 用户反馈"看不到子代理进展" |
| **Phase 3** | F3 cross-agent handoff (reserved schema + supervisor 调度) | 5-8 天 | Phase 2 ship 后 + 用户出现 ≥3 次 "做完转 reviewer" 需求 |

---

## 2. V1 Constraints (must preserve, structural not runtime)

承自 Sprint 5。Phase 1 任何代码改动都不能违反:

| # | Invariant | Enforcement |
|---|-----------|-------------|
| 1 | Tier inheritance is structural | `executor.py:405,433-434` parent tier passed to approval_gate; sub-agent cannot escalate |
| 2 | Sandbox shared (same SandboxPolicy instance) | `executor.py:194-205` `_build_sub_context` reuses parent's policy |
| 3 | Memory tools blocked | `executor.py:49-51,351-352,381-388` `_BLOCKED_MEMORY_TOOLS` defense-in-depth |
| 4 | Depth-1 (Phase 1 keeps; V2 may relax) | `tool.py:90-109` + `executor.py:353-354,389-394` |
| 5 | Abort propagation (parent abort → all children) | `executor.py:198` `abort=parent_ctx.abort` |
| 6 | Workspace shared | `executor.py:195-196` `workspace_id`/`workspace_path` reused |
| 7 | Audit complete (every spawn emits `subagent_invocation`) | `tool.py:168-212` |
| 8 | License-clean (zero bundled personas) | Sprint 5 ship report; user-bring-your-own |

---

## 3. Phase 1 设计 — Brainstorm 收敛后的最终决策

### 3.1 Schema 决策 (关键): 方案 B (LLM 多 tool_call)

> **Brainstorm Q2**: schema 怎么扩展? → **方案 B**

**`sub_agent` tool schema 完全不变**:

```json
{"agent_name": str, "task": str, "context_hint": str?}
```

**并行靠 LLM 同 turn 发 N 个 tool_call**, runner `execute_tool_calls` 在 Phase 1 中**新增 sub_agent 并行分桶逻辑** (V1 现状: `SubAgentTool.side_effect=True` 让 sub_agent 落 sequential 桶, N 个调用串行执行 — 见 § 3.2.1 修复)。

**Self-review 修正 (2026-05-21)**: 原 brainstorm 假设 "runner 已支持并行" 是基于 `_dispatch_tool_calls` 表面阅读, 实际 V1 把 `side_effect=True` 的 tool 走 sequential。Phase 1 必须新增专门的 "sub_agent 并行子分桶" 逻辑, F1 工程量从 0.5-1 天上调到 1-1.5 天。

**为什么选 B 不选 A (`tasks: list`)** — 横向调研结果:

| 框架 | 实际方案 |
|---|---|
| Claude Code (`coder/mux`) | LLM 多 tool_call + Promise.all (方案 B 主流) |
| Hermes (Nous Research) | LLM 多 tool_call + ThreadPoolExecutor (方案 B) |
| OpenCode (Go) | LLM 多 tool_call (没有原生并行支持) (方案 B) |
| LangGraph | `Send()` 在 graph 层, 不在 tool 层 (无可比性) |
| CrewAI | `Crew(tasks=[...])` 项目级配置, 不在 tool 调用时 |

**方案 B 优势** (验证驱动):
- ✅ runner 0 改动 (现有 `_dispatch_tool_calls` 已支持并行)
- ✅ tool.py schema 0 改动 (V1 用户升级零成本)
- ✅ 跨 agent 并行天然支持 (`oracle("design")` ‖ `reviewer("review")` ‖ `summarizer("summarize")`)
- ✅ Phase 3 handoff 无冲突 (handoff 也是 tool_call, 统一原语)
- ✅ 行业心智一致 (Claude Code 用户切 PyClaw 零曲线)

### 3.2 Phase 1 内部 4 个 Feature

| F | Feature | 实现 | 工程量 |
|---|---------|------|--------|
| **F1** | sub_agent 并行子分桶 + audit `parallel_batch_id` 字段 | `execute_tool_calls` 现状把 `side_effect=True` 的 sub_agent 全部放 sequential 桶串行跑。Phase 1 新增**第三分桶 `subagent_parallel`**: 把所有 sub_agent tool_call 抽出, 在 sequential 跑完后单独 `asyncio.gather` 并发跑。同 turn 多个 sub_agent 共享 `uuid4().hex` 作为 `parallel_batch_id`, 写入 `subagent_invocation` event。 | 1-1.5 天 |
| **F4** | `reduce_subagent_results` 内置 tool | 新工具 `tool_class="read"` + `side_effect=False` (落 parallel 桶)。LLM 主动决定何时调, 参数 `results: list[str]` (LLM 复制前面 ToolResult.text)。Hook 点低: 不侵入 sub_agent tool / manifest / audit。manifest 不加 reducer 字段 (默认行为 = V1 一致, 不 reduce)。 | 1-1.5 天 |
| **F5** | per-task abort fail-soft | F1 新增的 `subagent_parallel` 桶用 `asyncio.gather(..., return_exceptions=True)`, 失败任务用 `isinstance(result, BaseException)` 检测 (不是 `Exception`,因为 Python 3.12 `CancelledError` 是 `BaseException` 直接子类) 包装为 `is_error=True ToolResult` 返父代理。父 abort 仍传给所有子代理 (invariant 5),abort 失败用专门前缀 `[Sub-agent aborted by parent]` 区分于其他失败。`KeyboardInterrupt`/`SystemExit` 不在 fail-soft 范围 (穿透 gather)。 | 0.5 天 |
| **F7** | supervisor prompt | `system_prompt.py` frozen prefix 当 `len(registry) > 0` 时注入 `<sub_agents_advisory>` 块。frozen → 90% cache hit 摊销 ~7 token/turn。 | 0.5 天 |
| **测试** | 30 unit + 12 integration + 3 真 LLM e2e | 见 § 6 (实际加总 37 个测试, "≥45" 含 V1 invariant 套件复用约 8 个) | 1 天 |

**总工程量**: **4-5 天** (上调自原 3.5-5 天估算; F1 工程量从 0.5-1 上调到 1-1.5 天因为发现要新增并行子分桶逻辑)

### 3.3 F4 reducer 详细设计

> **Brainstorm Q5/Q6/Q7**: reducer 默认 None / 内置 tool 形态 / 4 种 strategy

**Tool signature**:

```python
@dataclass
class ReduceResult:
    text: str  # 合并后文本
    strategy_used: str  # 实际生效的 strategy (failed fallback 时记录)
    n_inputs: int
    fallback_reason: str | None = None
```

**4 种 strategy**:

| strategy | 语义 | 失败 fallback |
|---|---|---|
| `concat` | `\n\n---\n\n` 分隔拼接所有结果 text | (不会失败) |
| `merge_json` | 每条结果 parse JSON → 合并为 `list[dict]` | parse 失败 → 退化 `concat` + `fallback_reason` 记录 |
| `vote` | 按 stripped text 字符串相等 vote, 取 mode (并列取首) | (不会失败) |
| `first_success` | 取首个 `is_error=False` 的结果; 全 error 则聚合 error text | 全 error 时返回聚合错误 text |

**位置**: `src/pyclaw/core/agent/tools/reduce_subagent_results.py`, 自动注册到 ToolRegistry, 主代理可见, 子代理**不可见** (类似 `sub_agent` tool 在子代理被 block)。

**Tool parameters schema**:

```json
{
  "type": "object",
  "properties": {
    "strategy": {"type": "string", "enum": ["concat", "merge_json", "vote", "first_success"]},
    "results": {
      "type": "array",
      "items": {"type": "string"},
      "description": "Plain-text results to reduce. Pass each sub-agent ToolResult's text content as a string."
    }
  },
  "required": ["strategy", "results"]
}
```

**为什么 `results: list[str]` 而不是 `list[ToolResult]`**: LLM 在调用 reducer 时只能从 message history 看到前面 ToolResult 的 text 表示。让 LLM 把 text 复制到 `results` 里, 跟 LLM 调用其他工具的方式一致。reducer 不感知 ToolResult 的 metadata (例如 `is_error` 字段), `first_success` strategy 通过文本前缀 (例如 `[Sub-agent timed out]` 或 `Error:`) 判断错误而非通过 ToolResult flag。

**Audit**: reducer 调用单独 emit `subagent_batch_reduced` event, 字段 `strategy_used`, `n_inputs`, `fallback_reason`。**不带 `parallel_batch_id` 关联**: reducer tool 是无状态的, LLM 调用时不知道 results 来自哪个 fan-out batch (可能跨 batch / 来自不同 turn)。SOC 工具如果想关联, 通过时间戳邻近 + n_inputs 数量推断, 或者 V2 让 reducer signature 加可选 `batch_id` 参数。

### 3.4 F5 fail-soft 详细设计

> **Brainstorm Q4**: fail-soft 还是 fail-fast → **fail-soft**

**当前 V1**: 单 sub_agent tool_call 走 `asyncio.wait_for` 包整个 `_loop`, timeout 自然返 partial result `ToolResult(is_error=False, content=[TextBlock("[Sub-agent timed out at 12s with 3 turns]\n...partial...")])`。

**Phase 1 fan-out 行为**:

**改动位置锁定**: `src/pyclaw/core/agent/tools/registry.py::execute_tool_calls()` (runner 调用此函数批量执行 LLM 同 turn 的 N 个 tool_call)。

V1 现状 (verified by code audit): `execute_tool_calls()` 是已经并行 await N 个 tool 的 `asyncio.gather` (无 `return_exceptions`), 单 sub_agent 失败会直接抛异常给 runner, runner 把异常 turn 整个失败。

**Phase 1 改动**: 仅当 N>1 个 tool_call 中包含 ≥1 个 sub_agent 类型时, 切换到 `return_exceptions=True`, 失败任务包装为 `ToolResult(is_error=True, content=[TextBlock(text=f"[Sub-agent failed: {exc.__class__.__name__}] {exc}")])`。

```python
# 实际改动 (registry.py::execute_tool_calls)
results = await asyncio.gather(
    *[_execute_one(call, ctx) for call in tool_calls],
    return_exceptions=True,  # 关键: 单 sub_agent 异常不中断 sibling
)
for idx, (call, r) in enumerate(zip(tool_calls, results)):
    if isinstance(r, Exception):
        # 包装为 is_error=True ToolResult, 主代理 LLM 看到错误
        results[idx] = ToolResult(
            tool_call_id=call.get("id", ""),
            content=[TextBlock(text=f"[Sub-agent failed: {type(r).__name__}] {r}")],
            is_error=True,
        )
    # else: 正常 ToolResult, 不动
```

**为什么改 registry.execute_tool_calls 而不是 sub_agent.tool.execute**: tool.execute 是 schema 入口 (单调用), 不感知 batch。fan-out 边界在 runner 调度层 (registry)。改 registry 影响所有 tool 类型, 需测试: 非 sub_agent tool 的失败行为不变 (仅 sub_agent fail-soft, 其他 tool 仍 fail-fast)。

**对齐**: LangGraph error_handler / `Promise.allSettled` 语义。**反向**: 不实现 fail-fast, 不引入 `cancel_siblings_on_error` 配置 — V2 真有需求再加。

### 3.5 F7 supervisor 提示词模板

> **Brainstorm Q8**: 位置 → 主代理 frozen prefix + registry 非空时注入

**注入条件**: `system_prompt.py` 在构造 frozen prefix 时检测 `tool_registry` 是否包含 `sub_agent` tool (即 sub-agent registry 非空)。

**模板** (~70 tokens, frozen cache 命中后摊销 ~7 token/turn):

```
<sub_agents_advisory>
You can spawn multiple sub-agents in parallel by emitting multiple
sub_agent tool calls in the same response. Use parallel fan-out when
sub-tasks are independent (e.g., have 3 sub-agents research different
files, evaluate alternatives in parallel). The runtime executes them
concurrently and returns separate results to you. Use sequential
single calls when each task depends on the previous result.

When you have N parallel results that share a structure or theme,
consider calling reduce_subagent_results(strategy=..., results=[...])
to compress them into a single message.
</sub_agents_advisory>
```

**Iteration 计划**: 此模板是 v1。Phase 1 ship 后通过 e2e + 真机 smoke 观察 LLM 是否真的能"看懂并使用"。如果不够, 加入更具体示例; 如果太啰嗦影响 frozen prefix 大小, 缩短到一句话。

---

## 4. 显式 out-of-scope

下面这些是 V1.5 Phase 1 的 NOT goals。明确排除以防 scope creep:

| 显式不做 | 推到何处 | 理由 |
|---|---|---|
| F2 streaming 子代理输出 | Phase 2 | 改动 channel 层 (Feishu CardKit + Web exec trace), 工程量大 + 风险高 |
| F3 cross-agent handoff | Phase 3 | 引入新原语 (reserved schema), V1 single-hop 覆盖 ≥80% 想象场景 |
| F6 LLM client pool | V2 (条件触发) | F1 smoke 显示 wall-clock > 1.5× 单任务时间才需要 |
| sub-agent recursion (depth > 1) | V2 | 增加复杂度但 use case 罕见 |
| dynamic spawn (运行时新建 agent) | V2 | 配合 skill graduation 反向 — 跟 Phase 1 无关 |
| reverse delegate (子代理调主代理工具) | V2 受控放开 | 当前 `sub_agent in _BLOCKED_MEMORY_TOOLS` 拦死 |
| multi-tenant subagent registry | V2 (跟 D26 多租户路线绑) | Phase 1 单租户够用 |
| `tasks: list[str]` schema 字段 | 永不做 | 方案 B 已覆盖, 方案 A 多余 |
| reducer 作为 manifest 字段 | 永不做 | 反语义 (调用方决定 reduce, 非提供方) |
| 自定义 reducer hook | V2 (有人提出) | Phase 1 4 个内置 strategy 够用 |

---

## 5. Backward Compatibility

Phase 1 改动 **100% additive**。V1 用户升级零改动:

| V1 行为 | Phase 1 保留? | 验证 |
|---|---|---|
| `sub_agent({"agent_name": "x", "task": "..."})` 单调用 | ✅ 完全相同 | 测试: `test_v1_single_call_unchanged_behavior` |
| 5 层 discovery + manifest | ✅ 不动 | 测试: 8 invariant 套件全过 |
| audit log 现有字段 | ✅ 全保留 (附加 `parallel_batch_id` 仅在 fan-out 时有) | 测试: `test_audit_v1_fields_preserved` |
| 8 architecture invariants | ✅ 全保留 | 测试: integration suite |
| timeout / max_turns / depth / sandbox / tier / abort / memory block | ✅ 全保留 | 测试: invariants suite |

**Migration**: 0 改动。

---

## 6. Test Plan (37 个新测试 + 复用 8 个 V1 invariants → 总计 ≥45 个测试覆盖)

### 6.1 Unit (~30)

`tests/unit/core/agent/subagent/`:

- **test_audit_batch_id.py** (5)
  - `test_single_tool_call_no_batch_id` — 1 个 sub_agent tool_call 不写 batch_id
  - `test_n_tool_calls_share_batch_id` — 同 turn N 个 sub_agent → 同一个 batch_id
  - `test_batch_id_is_uuid4_hex` — format 校验
  - `test_batch_id_in_each_invocation_event` — 每个 spawn 的 audit event 都有
  - `test_audit_v1_fields_preserved` — V1 字段全部保留

- **test_reducer.py** (16, 每 strategy 4 测试)
  - concat: happy / 0 inputs / 1 input / mixed-length
  - merge_json: happy / parse failure → fallback / mixed (部分 valid 部分 invalid) / nested objects
  - vote: 单一 mode / 平局取首 / 全唯一 → 取首 / 1 input
  - first_success: 全成功 / 全错误 → 聚合 error / 部分错误 / 1 input

- **test_per_task_abort.py** (5)
  - `test_one_task_failure_does_not_cancel_siblings` — fail-soft 核心
  - `test_one_task_timeout_does_not_cancel_siblings` — timeout 也 fail-soft
  - `test_parent_abort_cancels_all_tasks` — invariant 5 保留
  - `test_failed_task_returns_is_error_tool_result` — 包装格式
  - `test_all_failed_returns_n_error_results` — 全失败也按 N 返

- **test_supervisor_prompt.py** (4)
  - `test_advisory_injected_when_registry_nonempty`
  - `test_no_advisory_when_registry_empty`
  - `test_advisory_in_frozen_prefix_not_per_turn` — 缓存性
  - `test_advisory_byte_stable_across_turns` — frozen invariant 保留

### 6.2 Integration (4 个新测试 + 复用 8 个 V1 invariant 测试)

`tests/integration/test_multi_agent_v15_phase1.py` 新增 4 个测试:

- **test_v1_invariants_under_fanout** — 复用 V1 invariant suite, 在 fan-out 场景下验证 8 个 invariant 全过 (sandbox 共享 / tier 继承 / memory 屏蔽 / depth-1 / abort 传播 / workspace 共享 / audit 完整 / license-clean)
- **test_audit_batch_id_correlation** — SOC 用例: 按 batch_id grep 复原同 turn 全部 spawn
- **test_fanout_then_reducer_flow** — mock LLM 发 3 个 sub_agent → 调 reduce_subagent_results(strategy="concat") → 验证合并结果
- **test_failsoft_with_parent_abort** — 1 失败 + 主代理 abort 同时发生 → fail-soft 仍生效, abort 仍传所有 children

复用 V1 invariant suite (Sprint 5 已存在) 共 8 个测试不在 37 个新测试计数中。

### 6.3 Real-LLM E2E (3, gated on `PYCLAW_LLM_API_KEY`)

`tests/e2e/test_subagent_v15_phase1_live.py`:

- `test_llm_naturally_fans_out_with_advisory` — 给 advisory prompt + 3 个独立任务 → LLM 真发 3 个并行 sub_agent tool_call
- `test_llm_uses_reduce_subagent_results` — N 个并行结果后 → LLM 自主调 reducer
- `test_llm_uses_sequential_when_appropriate` — 任务有依赖时 → LLM 不发并行 (advisory 不是强制)

---

## 7. Risks + Mitigations

| Risk | 概率 | 影响 | 缓解 |
|------|-----|-----|-----|
| **单 LLM client 串行化导致并发无收益** | Medium | High | smoke 测 wall-clock at N=3,5; 触发 F6 (V2 LLM pool) |
| **`asyncio.gather` 异常聚合在 F5 fail-soft 边界泄漏** | Low | Medium | unit test `test_failed_task_returns_is_error_tool_result` 覆盖 |
| **Reducer `merge_json` 对 LLM 不可读 JSON 退化** | Low | Low | graceful fallback to `concat` + `fallback_reason` 记录 + audit log warn |
| **Audit log 体积 N×** | Medium | Low | `parallel_batch_id` 关联, 文档建议日志采样 |
| **LLM 不自然 fan out (advisory 失效)** | Medium | Medium | F7 prompt 是 v1, e2e smoke 验证, 不通过迭代 prompt |
| **Phase 1 PR 跟 Sprint 10 别的工作冲突** | Low | Low | 单 feature branch 隔离 |

---

## 8. Implementation Plan

### 8.1 Branch + Commit 节奏

> **Brainstorm Q9**: 1 branch + 4 commits + 一次性 ship

- Branch: `feat/multi-agent-delegate-v1.5-phase1` (off main `c8bea96`)
- 4 个独立 commit + 1 个测试 commit + 1 个 ship report:

| Commit | 范围 | 估时 |
|---|---|---|
| `feat(subagent): add parallel_batch_id to audit log` | F1 | 0.5-1 天 |
| `feat(subagent): add reduce_subagent_results builtin tool` | F4 | 1-1.5 天 |
| `feat(subagent): fail-soft for parallel sub-agent batch` | F5 | 0.5-1 天 |
| `feat(subagent): inject supervisor advisory in frozen prefix` | F7 | 0.5 天 |
| `test(subagent): 45 new tests for V1.5 Phase 1` | 测试 | 1 天 |
| `docs(subagent): ship report + ROADMAP update + ship link` | 文档 | 0.5 天 |

### 8.2 OpenSpec change

`openspec/changes/add-multi-agent-delegate-v15-phase1/`:

- `proposal.md` — Phase 1 范围 + WHY 链接到本 design doc + B1 article + ROADMAP § Multi-Agent
- `design.md` — 引用本 doc, 不重复
- `specs/subagent-system/spec.md` (modified):
  - ADDED: `subagent-system supports parallel fan-out via multiple sub_agent tool calls in same turn`
  - ADDED: `parallel_batch_id correlates audit events for same-turn spawns`
  - MODIFIED: `subagent failure isolation is fail-soft (failed task does not cancel siblings)`
- `specs/builtin-tools/spec.md` (modified):
  - ADDED: `reduce_subagent_results tool with 4 strategies (concat/merge_json/vote/first_success)`
- `tasks.md` — 25-30 个 atomic task, TDD 顺序

### 8.3 Day-by-day 实施序列

| Day | 活动 | Output |
|-----|------|--------|
| 0.5 | Momus 评审本 design doc | Pass/fail + remediations |
| 1 | OpenSpec change 立项 + tasks.md 写好 | proposal/design/spec/tasks 落档 |
| 2-3 | F1 sub_agent 并行子分桶 + audit batch_id (+ 5 unit + 1 integration) | commit 1 |
| 3.5-4.5 | F4 reduce_subagent_results (+ 16 unit + 1 integration) | commit 2 |
| 5 | F5 fail-soft (+ 5 unit + 1 integration) | commit 3 |
| 5.5 | F7 supervisor prompt (+ 4 unit + 1 integration) | commit 4 |
| 6 | V1 invariants 全套套件复用验证 (新 fan-out scenario) | commit 5 (test) |
| 6.5 | 真机 smoke + 3 e2e 真 LLM 测 | smoke report |
| 7 | Ship report + ROADMAP 更新 + WeChat B2 文章草稿 | commit 6 (docs) + push |

**总计 7 天 (含 buffer + Momus + OpenSpec 立项)**。**纯实施 4-5 天** (day 2-5.5)。

> **工程量上调说明**: brainstorm 阶段估 3.5-5 天的前提是 "runner 已支持并行", spec self-review 发现 V1 `side_effect=True` 让 sub_agent 串行, 需新增并行子分桶逻辑, 实施工程量从 3.5 上调到 4-5 天。

---

## 9. Acceptance Criteria

Phase 1 ship 的 hard gate:

1. ✅ 45+ 新测试全过 (unit + integration + 3 真 LLM e2e)
2. ✅ 8 V1 architecture invariants 全过 (复用 Sprint 5 invariant suite)
3. ✅ 0 V1 行为 regression (V1 用户测试用例 byte-identical 行为)
4. ✅ Real-LLM e2e 验证: LLM 真能自然 fan out (无须改 prompt)
5. ✅ Smoke wall-clock: N=3 并行 sub_agent < 1.5× 单任务 wall-clock (否则触发 F6 LLM pool 评估)
6. ✅ Frozen prefix byte-stability invariant suite 仍过 (F7 advisory 不破坏 OH-2 ship 的 14 个测试)
7. ✅ Ship report 包含: 真机数据 + 8 invariants 验证表 + V1 backward-compat 证据

---

## 10. References

- ROADMAP entry: `DailyWork/planning/ROADMAP.md` § "Multi-Agent Delegate 调研 + 战略决策 (2026-05-21)" line 117-264
- WeChat B1 article (2026-05-21): https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484047 — 4 paths comparison, evidence base for "PyClaw 不进 LangGraph DAG / Hermes RPC 赛道"
- WeChat E21 article (2026-05-19): Sub-Agent 8 invariants (must-preserve list)
- V1 ship report: `reports/add-subagent-system-ship-2026-05-18.md`
- Hermes Agent: `https://github.com/NousResearch/hermes-agent` (commit 48be2e0) — `delegate_task` tool + ThreadPoolExecutor 模式参考
- LangGraph supervisor: `https://github.com/langchain-ai/langgraph-supervisor-py` — `Send()` fan-out + `RetryPolicy` 概念参考 (但不抄结构)
- 代码 audit (read 2026-05-21):
  - `src/pyclaw/core/agent/subagent/tool.py` (215 lines)
  - `src/pyclaw/core/agent/subagent/executor.py` (511 lines)
  - `src/pyclaw/core/agent/subagent/manifest.py` (49 lines)
  - `src/pyclaw/core/agent/subagent/registry.py` (191 lines)
  - `src/pyclaw/core/agent/subagent/parser.py` (42 lines)
- 3 librarian background research sessions (2026-05-21):
  - Hermes: `ses_1b51b195bffe8iPGjd1n62WtIc`
  - Claude Code + OpenCode: `ses_1b51ae0d3ffeSrnViHLs9M2WJ7`
  - LangGraph + CrewAI + Swarm + AutoGen: `ses_1b51aedd7ffez125ha4eYhXALU`

---

## Brainstorm 决策 Audit Trail (2026-05-21)

| Q# | 问题 | 答案 | 影响 |
|---|---|---|---|
| 1 | V1.5 范围野心 | Phase 化 (Phase 1 → 2 → 3) | 拆 3 个独立 sprint |
| 2 | sub_agent schema 扩展 | 方案 B (LLM 多 tool_call) | runner 0 改, schema 0 改 |
| 3 | Phase 1 是否接受方案 B | ✅ 接受 + 修订工程量 | 5-7 天 → 3.5-5 天 |
| 4 | F5 fail strategy | fail-soft (return_exceptions=True) | 对齐 LangGraph error_handler |
| 5 | F4 reducer 默认值 | None (V1 行为兼容) | 不破坏 V1 用户 |
| 6 | F4 reducer 实现形态 | 内置 tool (不动 manifest/sub_agent) | Hook 点低 |
| 7 | F4 strategy 集合 | 4 种全装 (concat/merge_json/vote/first_success) | 完整能力 |
| 8 | F7 prompt 位置 | 主代理 frozen prefix + registry 非空 | frozen cache 摊销成本 |
| 9 | Phase 1 commit 节奏 | 1 branch + 4 feature commit + 1 测试 commit + 1 docs commit | 一次性 ship |

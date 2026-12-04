# Multi-Agent Delegate V1.5 Phase 2 — Streaming Sub-Agent Output

**Date**: 2026-05-22
**Author**: Sisyphus + 用户 (brainstorm session, Q1-Q5 收敛)
**Status**: ✅ Phase 2 设计已批准 (2026-05-22), 待 4-slot review + OpenSpec 立项
**Predecessor**: Phase 1 ship 2026-05-22 (`reports/multi-agent-delegate-v15-phase1-ship-2026-05-22.md`)
**Phase 1 design doc**: `.sisyphus/plans/2026-05-21-multi-agent-delegate-v1.5.md`
**Triggering signal**: 真机 Web/飞书 multi-channel smoke 期间 UI 51-66s 看不到 sub-agent 进展, 用户体感"卡住"
**Brainstorm transcript**: 2026-05-22 session, 5 个澄清问题 (Q1-Q5), 全部决策已固化到下方第 3 节

---

## 1. Goal

将 V1.5 Phase 1 的并行 fan-out 沟通能力扩展为**可见**的 sub-agent 进度流, 让父 channel 用户能看到子代理在每个 turn 的内部 tool_call (grep/read/bash...) 状态, 不再 51-66s 静默等待。

V1.5 design doc § 1 列出 5 项 V1 缺口, Phase 2 解决 **#3 streaming**:

> 缺口 #3: 子代理内部 turn 进度对父 channel 不可见, fan-out 时用户无法判断 N 个子代理在做什么

**Phase 2 内部 5 项决策** (Q1-Q5 brainstorm 收敛, 见 § 3):

1. **Q1 粒度**: 每 tool_call 边界 emit (turn 开始 + 每 tool 开始/结束)
2. **Q2 throttle**: 服务端跨子代理 batching, 250ms flush
3. **Q3 schema**: `SubagentProgress` event, 不含 tokens / partial_text, 6 态 status (含 aborted)
4. **Q4 Web UI**: 平铺加缩进 + 5 色调色板 + 子代理 header 组件
5. **Q5 飞书 UI**: 单独 element 整体替换 + emoji+颜色 markdown 模板

**Non-goals** (推到 Phase 3 / V2+, 见 § 4):

- ❌ Token-by-token streaming 子代理 LLM 输出 (推 V2)
- ❌ Partial text echo (中间 assistant_text 回显, 推 V2)
- ❌ Cross-agent handoff (推 Phase 3)
- ❌ Sub-agent recursion depth > 1 (推 V2)
- ❌ "关键 tool" 长耗时标签机制 (推 V2)

---

## 2. V1 + V1.5 Phase 1 Constraints (Phase 2 不能违反)

承自 Sprint 5 (V1) + Phase 1 (V1.5)。Phase 2 任何代码改动都不能违反:

| # | Invariant | Phase 2 状态 |
|---|-----------|--------------|
| **8 V1 invariants** (tier / sandbox / memory / depth-1 / abort / workspace / audit / license) | ✅ Phase 2 全不动 |
| **4 fan-out invariants** (parallel_batch_id / fail-soft / parent abort / max_parallel) | ✅ 复用 Phase 1 路径 |
| **OH-2 frozen prefix byte-stability** (14 测试) | ✅ progress emit 是 dynamic / per-turn / out-of-band, **不进 frozen prefix**, supervisor advisory 不动 |
| **Race fix lock semantics** (per-resource asyncio.Lock + double-check) | ✅ Phase 2 不共享 SQLite, emitter dict 是 per-batch 隔离 |
| **V1 single-spawn byte-identical** | ✅ N=1 时 `_run_subagent_parallel_bucket` 不进, 不创建 emitter, 不发任何 progress event |

---

## 3. Phase 2 设计 — Brainstorm 收敛后的最终决策 (Q1-Q5)

### 3.1 Q1 粒度: 每 tool_call 边界 (方案 C)

> **Brainstorm Q1**: emit 时机 → **方案 C** (turn 开始 + 每 tool 开始/结束)

#### 3.1.1 选项对比

| 选项 | emit 时机 | UX | 实施 | channel 负担 | 频率 |
|---|---|:---:|:---:|:---:|:---:|
| A 仅 turn 边界 | LLM 完成后 | 中 (3-30s/次) | 极低 | 极低 | 1/(5-15s) |
| B 每 LLM token | 子代理 LLM stream 转发 | 最流畅 | 高 | 高 (飞书撑不住) | ~10/s |
| **C 每 tool_call 边界** | turn 开始 + 每 tool 开始/结束 | 中等偏好 | 中 | 中 | 3-5/turn |
| D 混合 | turn + 关键 tool 标签 | 最好 | 高 | 中 | 2-4/turn |

#### 3.1.2 方案 C 决策理由

1. **跟 sub-agent 自身 LLM API rhythm 对齐** — 不引入额外 token-level streaming 负担
2. **B 不在 5-7 天 sprint 范围** — 子代理 LLM 客户端目前用 non-streaming `await self._llm.complete(...)`, 切 streaming 要改 LLM 客户端协议 + frozen prefix cache 失效风险高
3. **A 太粗** — 一个 5s 的 grep 等待时用户仍看不到事
4. **D scope creep** — "关键 tool" 标签是新设计空间, 推 V2

#### 3.1.3 emit point 锁定

[executor._loop](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/core/agent/subagent/executor.py#L275-L344) 加 3 个 emit:

| Emit point | 行号 | 触发条件 | 字段 |
|---|---|---|---|
| **EP1** turn 开始 | line 306 (`turns += 1` 之后, 在分析 tool_calls 之前) | 每个 turn 必发 | `partial_status="thinking"` 切到 `tool_calling` (如果 tool_calls 非空) 或 `completed` (如果空) |
| **EP2** tool 即将执行 | `_dispatch_tool_calls` 内部, 单 tool 即将派发前 | 每个 tool 必发 | `partial_status="tool_running"`, `current_tool=<canonical_name>` |
| **EP3** tool 执行完毕 | `_dispatch_tool_calls` 内部, 单 tool 结果已写 | 每个 tool 必发 | `partial_status="tool_running"`, `current_tool=null` (准备进下一 tool 或下一 turn) |

子代理 max_turns 上限和外层 timeout 抵达时, 还需 emit 终态:
- 正常 completion → `partial_status="completed"`
- max_turns / timeout → `partial_status="failed"`
- parent abort 触发 → `partial_status="aborted"`

### 3.2 Q2 throttle: 服务端跨子代理 batching, 250ms flush (方案 C)

> **Brainstorm Q2**: 去抖策略 → **方案 C** (250ms 跨子代理 batch)

#### 3.2.1 选项对比

| 选项 | 服务端 | 客户端 | 飞书风险 | 复杂度 |
|---|---|---|:---:|:---:|
| A 透传 | 不去抖 | 不 batch | 高 (5+ QPS 触限) | 极低 |
| B 单子代理去抖 | 200ms 合并 | 不 batch | 中 | 低 |
| **C 跨子代理 batch** | 250ms flush 全部 | 1 batch → 1 update | 低 | 中 |
| D 自适应背压 | 动态 throttle | 反向施压 | 极低 | 高 |

#### 3.2.2 方案 C 决策理由

1. **N=5 fan-out 时, 子代理各自跑 → 250ms flush 一次 batch → 每秒最多 4 次 channel 更新** (远低于飞书 CardKit 5 QPS/card 极限)
2. **Web SSE 1 条 batch event = 1 次 React `setState` 触发 1 次 re-render**, 比 A 的 N×多次 friendly
3. **复用现有 [飞书 streaming throttle_ms=100](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/channels/feishu/streaming.py#L97) 模式**, 概念一致
4. **D 是问题不存在时的解药** — 当前没数据证明 250ms 不够用, 推 V2

#### 3.2.3 实施位置

[registry._run_subagent_parallel_bucket](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/core/agent/tools/registry.py#L290) 在 `dataclass replace` 注入 `parallel_batch_id` 的同时, **在同一路径再注入 `subagent_progress_emitter`**:

```python
# 伪代码 (准实施细节)
if accepted_n >= 1:
    emitter = SubagentProgressEmitter(
        parallel_batch_id=batch_id,            # None 当 N=1
        flush_interval_s=0.25,
        sink=parent_context.extras.get("subagent_progress_sink"),  # channel 注入
    )
    flush_task = asyncio.create_task(emitter.run_flush_loop())

    per_call_extras = {
        **parent_context.extras,
        "parallel_batch_id": batch_id,           # Phase 1 已有
        "subagent_progress_emitter": emitter,    # Phase 2 新增
    }
    per_call_ctx = _replace(parent_context, extras=per_call_extras)
    try:
        gathered = await asyncio.gather(*coros)
    finally:
        await emitter.flush_final()
        flush_task.cancel()
```

`SubagentProgressEmitter` 内部数据结构:

```python
class SubagentProgressEmitter:
    parallel_batch_id: str | None
    flush_interval_s: float
    sink: Callable[[SubagentProgressBatch], Awaitable[None]] | None
    _states: dict[str, SubagentProgressItem]    # sub_session_id → latest state
    _dirty: bool                                  # 自上次 flush 后是否有更新
    _seq: int                                     # batch_seq 单调递增

    def update(self, item: SubagentProgressItem) -> None:
        self._states[item.sub_session_id] = item
        self._dirty = True

    async def run_flush_loop(self) -> None:
        while True:
            await asyncio.sleep(self.flush_interval_s)
            await self._maybe_flush()

    async def flush_final(self) -> None:
        await self._maybe_flush(force=True)

    async def _maybe_flush(self, *, force: bool = False) -> None:
        if not self._dirty and not force:
            return
        if self.sink is None:
            return
        self._seq += 1
        await self.sink(SubagentProgressBatch(
            parallel_batch_id=self.parallel_batch_id,
            batch_seq=self._seq,
            items=list(self._states.values()),
        ))
        self._dirty = False
```

**子代理只调 `emitter.update(item)` 并在 emit point 立即 return, 不阻塞**。flush loop 跟 sub-agent 协程并行跑, 250ms 节奏推 batch。

### 3.3 Q3 schema: `SubagentProgress` event, BBA + aborted

> **Brainstorm Q3**: 字段集合 → **B (不含 tokens) + B (不含 partial_text) + A (status 含 aborted)**

#### 3.3.1 Schema 定稿

```python
# 进 src/pyclaw/models.py 或新建 src/pyclaw/models/agent_events.py
@dataclass(frozen=True)
class SubagentProgressItem:
    sub_session_id: str            # "<parent>#sub:<uuid12>"
    subagent_name: str             # "oracle" / "explore" / ...
    turn: int                      # 1-indexed
    max_turns: int                 # manifest.max_turns or default
    partial_status: str            # 见 § 3.3.2 状态机
    current_tool: str | None       # canonical name, 仅 tool_running 时非 null
    duration_so_far: float         # monotonic 秒, since sub-agent start

@dataclass(frozen=True)
class SubagentProgressBatch:
    parallel_batch_id: str | None  # N=1 时为 None
    batch_seq: int                 # 单调递增, 客户端去重/排序用
    items: list[SubagentProgressItem]
```

`SubagentProgressBatch` 是父 runner 收到的 event, 跟 `TextChunk / ToolCallStart / ToolCallEnd / Done / ErrorEvent` 并列。

#### 3.3.2 status 状态机

```
进入                  状态                     退出
───── thinking ────→ tool_calling ────→ tool_running ───→
   (LLM in flight)   (LLM 已返, 待派发)   (current_tool=X)  ↓ 下一 tool
                                                          │
                                                          ↓ 下一 turn 回 thinking
                                                          │
                                                          ↓ 终态
                                              ┌── completed (无 tool_call, 收尾)
                                              ├── failed (max_turns / timeout / 内部异常)
                                              └── aborted (parent abort 触发)
```

#### 3.3.3 不含 `tokens_so_far` (Q3.1 选 B) — 决策理由

- **token 数子代理 LLM 完成才知道** — 中途估算不准 (frozen prefix cache 命中影响巨大)
- **UI 渲个错的进度条比不渲坏** — 错 progress bar 会让用户做错预期
- **token 治理走 audit log 已够用** — 子代理结束时 `subagent_invocation` event 带准确 input/output token

#### 3.3.4 不含 `partial_text` (Q3.2 选 B) — 决策理由

- **跟 V1 single-spawn byte-identical 边界冲突** — 单 sub_agent 不发任何流, 多 sub_agent 也只发结构化进度
- **partial_text 会变成"半个 ToolResult"** — 父 LLM message history 边界混乱, 还可能跟最终 ToolResult 重复
- **要先解决"中间文本是否计入 frozen prefix"语义问题** — 推 V2

### 3.4 Q4 Web UI: 平铺加缩进 + 5 色调色板 (方案 B)

> **Brainstorm Q4**: Web SPA 渲染 → **方案 B** (平铺+缩进, 不嵌套树)

#### 3.4.1 选项对比

| 选项 | 视觉 | 实施 | 认知负担 |
|---|---|:---:|:---:|
| A 嵌套树折叠 | 父 card → N 子 sub-card → 内部 tool_call list | 高 | 中 (3 层深) |
| **B 平铺+缩进+颜色** | 子代理 tool_call 加 24px 缩进 + 4px 彩色左 border | 低 | 低 |
| C Timeline 双栏 | 左父 + 右 N 子并列 timeline | 极高 | 高 (跟现有 Linear/Cursor 风视觉割裂) |

#### 3.4.2 方案 B 决策理由

1. **跟项目现有 Linear/Cursor 风视觉一致** — 平铺 list 是现有心智模型, B 是这个模型的最小自然扩展
2. **Phase 2 是 streaming 增量, 不是 UI 大改版** — A/C 是新视觉范式, scope creep
3. **N≤5 子代理同时跑** — 5 种区分色 + 子代理名字标签足以区分, 不需要嵌套树
4. **A 推 V2** — Phase 3 cross-agent handoff 后 depth 可能 > 1, 真嵌套树才有意义

#### 3.4.3 实施细节

**ToolCall card 组件加 prop**:

```tsx
interface ToolCallCardProps {
  toolCallId: string
  name: string
  arguments: Record<string, unknown>
  result?: string
  // Phase 2 新增
  subagent_origin?: {
    sub_session_id: string
    subagent_name: string
  } | null
}
```

非 null 时:
- 左缩进 24px
- 4px 彩色左 border
- 颜色按 `subagent_name` 哈希到 5 色调色板:
  - `oracle` → 紫 `#8b5cf6` (purple-500)
  - `explore` → 绿 `#10b981` (emerald-500)
  - `librarian` → 蓝 `#3b82f6` (blue-500)
  - `adversarial` → 橙 `#f59e0b` (amber-500)
  - 其他 → 灰 `#6b7280` (gray-500, fallback)

**子代理 header 组件** (新):

```tsx
<SubagentHeader
  sub_session_id="ses_xxx#sub:abc123"
  subagent_name="oracle"
  turn={2}
  max_turns={4}
  partial_status="tool_running"
  current_tool="grep"
  color="#8b5cf6"
/>
// 渲染: 🟣 oracle  · turn 2/4 · grep src/auth.ts
```

子代理首次出现 progress 时插入 header, 后续 progress event 更新 header 右半 (turn 号 + current_tool), 不重新渲染整列。

#### 3.4.4 SSE event type 新增

`SERVER_SUBAGENT_PROGRESS` event, payload = `SubagentProgressBatch` 序列化。

[Web channel chat.py:520-593](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/channels/web/chat.py#L520-L593) 在 `isinstance(event, ...)` 链里新增分支:

```python
elif isinstance(event, SubagentProgressBatch):
    await send_event(
        state,
        SERVER_SUBAGENT_PROGRESS,
        msg.conversation_id,
        {
            "parallel_batch_id": event.parallel_batch_id,
            "batch_seq": event.batch_seq,
            "items": [asdict(it) for it in event.items],
        },
    )
```

[`web/protocol.ts`](file:///Users/timeriver/CascadeProjects/Project/pyclaw/web/src/protocol.ts) 加镜像常量:
```ts
export const SERVER_SUBAGENT_PROGRESS = "subagent_progress"
```

⚠️ **盲点 11 (跨语言 protocol drift) 防御**: post-impl review 必须 grep `web/src/` 确认前端镜像同步。

### 3.5 Q5 飞书 UI: 单独 element 整体替换 (方案 C) + 模板

> **Brainstorm Q5**: 飞书 CardKit 渲染 → **方案 C** (单独 element + emoji+颜色 markdown 模板)

#### 3.5.1 选项对比

| 选项 | card 结构 | rate limit | 实施 |
|---|---|:---:|:---:|
| A 单 element 拼接 | 跟父流式文字混排到 `STREAMING_ELEMENT_ID` 末尾 | 低 (跟父共享) | 极低 |
| B 多 element 每子代理一 | N 个独立 element_id | **高** (N=5 时 20 QPS) | 中 |
| **C 单独 element 整体替换** | card 加 1 个 `subagents_status` element, batch 整体替换 | 低 (1 element × 4 QPS) | 中 |

#### 3.5.2 方案 C 决策理由

1. **跟 Q2 batch 设计同构** — 服务端已 250ms flush dict, batch 直接渲成 markdown 推到独立 element
2. **跟父代理流式文字解耦** — A 共享 sequence 会乱; C 各走各的 element 互不干扰
3. **rate limit 安全** — 1 element × 4 QPS 远低于飞书 CardKit 限
4. **完成后可保留** — 子代理全 completed 时, `subagents_status` element 留作"执行轨迹概览"
5. **B N=5 时 20 QPS 必触限速**, 而且 element 数量动态膨胀, card 渲染慢

#### 3.5.3 markdown 模板

```markdown
**🤖 Sub-agents (3)**
- 🟣 oracle · turn 2/4 · grep src/auth.ts (5.6s)
- 🟢 explore · turn 1/3 · thinking (2.1s)
- 🔵 librarian · ✅ completed (8.2s)
```

emoji 颜色对齐 Web 5 色调色板:
- 🟣 oracle (purple)
- 🟢 explore (emerald)
- 🔵 librarian (blue)
- 🟠 adversarial (amber)
- ⚪ fallback (gray)

状态后缀:
- `· thinking` (LLM in flight)
- `· tool_calling` (LLM 已返, 即将派发)
- `· <tool_name> <args_summary>` (tool_running, args 截到 40 字)
- `· ✅ completed`
- `· ❌ failed: <reason_short>`
- `· ⏹ aborted`

#### 3.5.4 飞书 streaming.py 改动

[FeishuStreamingCard](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/channels/feishu/streaming.py#L47) 加方法:

```python
async def update_subagents(self, batch: SubagentProgressBatch) -> None:
    """Phase 2: render subagent progress to dedicated 'subagents_status' element."""
    if not self._card_id:
        return
    if not batch.items:
        return
    markdown = _render_subagents_markdown(batch)  # 见 § 3.5.3
    body = (
        ContentCardElementRequestBody.builder()
        .content(markdown)
        .sequence(self._seq)
        .build()
    )
    self._seq += 1
    req = (
        ContentCardElementRequest.builder()
        .card_id(self._card_id)
        .element_id("subagents_status")     # 新独立 element
        .request_body(body)
        .build()
    )
    resp = await self._client.cardkit.v1.card_element.acontent(req)
    if not resp.success():
        logger.warning("subagent progress update failed: %s %s", resp.code, resp.msg)
```

初始 card body 加 `subagents_status` element (默认空 markdown):

```python
def _build_initial_card(self) -> dict:
    cfg = self._config
    return {
        "schema": "2.0",
        "config": {...},
        "body": {
            "elements": [
                {
                    "tag": "markdown",
                    "element_id": STREAMING_ELEMENT_ID,
                    "content": "...",
                },
                # Phase 2 新增
                {
                    "tag": "markdown",
                    "element_id": "subagents_status",
                    "content": "",     # 子代理出现时才填
                },
            ]
        },
    }
```

[飞书 dispatch.py 父 runner 事件循环](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/channels/feishu/dispatch.py) 收到 `SubagentProgressBatch` 时调 `streaming_card.update_subagents(batch)`。

---

## 4. 显式 out-of-scope (推到 Phase 3 / V2+)

| 显式不做 | 推到何处 | 理由 |
|---|---|---|
| Token-by-token streaming (Q1 选项 B) | V2 | 子代理 LLM 客户端切 streaming 协议 + frozen prefix cache 失效, 5-7 天 sprint 不够 |
| `tokens_so_far` 字段 (Q3.1 选 A) | V2 | 中途估算不准, 错 progress bar 害大于利 |
| `partial_text` 字段 (Q3.2 选 A) | V2 | 跟 V1 byte-identical invariant 边界冲突 |
| 嵌套树 UI (Q4 选 A) | V2/Phase 3 | depth-1 时缩进足够; depth>1 才有树价值 |
| Timeline 双栏 (Q4 选 C) | 永不做 | 单独产品方向, 不在 Phase 2 范围 |
| 多 element / 子代理 (Q5 选 B) | 永不做 | rate limit 必触, 而且 element 动态膨胀 |
| "关键 tool" 长耗时标签 (Q1 选项 D) | V2 | 新设计空间, scope creep |
| Cross-agent handoff | Phase 3 | V1.5 design doc 已规划 |
| Sub-agent recursion depth > 1 | V2 | 跟 Phase 1 invariant 4 (depth-1) 冲突 |
| 自适应背压 (Q2 选项 D) | V2 | 当前没数据证明 250ms 不够用 |
| sub-agent 进度持久化到 audit log | V2 | progress event 是 dynamic / out-of-band, audit log 只记 invocation |

---

## 5. Backward Compatibility

Phase 2 改动 **100% additive**。Phase 1 用户升级零改动:

| Phase 1 行为 | Phase 2 保留? | 验证 |
|---|---|---|
| 单 sub_agent tool_call 行为 | ✅ N=1 时 emitter 不创建, 不发 progress event, byte-identical | 测试: `test_v1_5_phase1_single_call_no_progress_emit` |
| Fan-out audit log (parallel_batch_id) | ✅ 不动 | 测试: 复用 Phase 1 audit suite |
| Reducer (4 strategy) | ✅ 不动 | 测试: 复用 Phase 1 reducer suite |
| Fail-soft semantics | ✅ 不动; aborted 状态额外补 | 测试: 复用 + 补 aborted scenario |
| Supervisor advisory (frozen prefix) | ✅ 不动 | 测试: 复用 OH-2 14 个 byte-stability |
| Max_parallel_per_turn rate limit | ✅ 不动 | 测试: 复用 |

**Migration**: 0 改动。N=1 时 Phase 2 跟 Phase 1 完全等价。

---

## 6. Test Plan (~22 个新测试 + 复用 Phase 1 invariant suite)

### 6.1 Unit (~14)

`tests/unit/core/agent/subagent/`:

- **test_progress_emitter.py** (8)
  - `test_emitter_throttle_250ms` — 100 个 update 在 100ms 内只 flush 一次
  - `test_emitter_dirty_flag` — 无 update 时 flush loop 不调 sink
  - `test_emitter_overwrite_same_subagent` — 同 sub_session_id update 取最新
  - `test_emitter_batch_seq_monotonic` — batch_seq 单调递增
  - `test_emitter_n_eq_1_no_emit` — N=1 时不创建 emitter
  - `test_emitter_final_flush` — `flush_final` 强制推最后一帧
  - `test_emitter_concurrent_updates` — 多协程并发 update 无 race
  - `test_emitter_sink_none_no_op` — sink=None 时 update 不抛

- **test_executor_emit_points.py** (6)
  - `test_emit_thinking_at_turn_start` — EP1 在 LLM completion 后立即 emit
  - `test_emit_tool_running_per_call` — EP2/EP3 每个 tool 调用前后 emit
  - `test_emit_completed_on_success` — 子代理无 tool_call 退出时 emit completed
  - `test_emit_failed_on_max_turns` — max_turns 触底时 emit failed
  - `test_emit_aborted_on_parent_abort` — parent abort_event.set() 时 emit aborted
  - `test_emit_no_op_when_emitter_absent` — extras 无 emitter 时 emit 静默 (V1 single-spawn 路径)

### 6.2 Integration (~5)

`tests/integration/test_multi_agent_v15_phase2.py`:

- `test_fanout_emit_sequence` — N=3 sub-agent fan-out, 收集所有 progress event, 验证 thinking → tool_running → completed 序列, 跨子代理交错正确
- `test_progress_batched_at_250ms` — 高频 update 下 batch flush 数 ≈ duration_s × 4
- `test_progress_with_failsoft` — 1 个子代理 fail + 2 个 success 时, fail 子代理 emit `failed`, sibling 仍 emit `completed`
- `test_progress_with_parent_abort` — parent abort 时所有 still-running 子代理 emit `aborted`, 不污染 V1 single-spawn 行为
- `test_v1_phase1_invariants_preserved_under_phase2` — Phase 1 8+4 invariants 在 Phase 2 progress emit 下全过

### 6.3 Real-LLM E2E (~3, gated `PYCLAW_LLM_API_KEY`)

`tests/e2e/test_subagent_v15_phase2_live.py`:

- `test_real_llm_progress_emit_visible_to_parent` — 真 LLM 跑 N=3 fan-out, 父 runner 收到 ≥ 3 batch event
- `test_real_llm_progress_status_complete_on_success` — 子代理正常结束时, 最后一 batch 含该子代理 `completed` 状态
- `test_real_llm_phase2_no_regression_on_phase1_e2e` — Phase 1 e2e 全过 (ratio < 1.5×, fan-out + reducer flow 不变)

### 6.4 Multi-channel smoke (manual)

- Web 真机: `./scripts/start.sh` → 浏览器登录 → 触发 N=3 fan-out → 看到子代理 ToolCall card 平铺缩进 + 5 色 + header 实时更新 turn 号
- 飞书真机: 群聊 @ bot → 触发 N=3 fan-out → 看到 card 出现 `subagents_status` element 实时刷新, 250ms 节奏可观察

---

## 7. Risks + Mitigations

| Risk | 概率 | 影响 | 缓解 |
|---|:---:|:---:|---|
| **emitter flush_task 泄漏 (子代理跑完没 cancel)** | Low | Med | `try / finally` 必调 `flush_task.cancel()` + `flush_final()`, 单元测试 `test_emitter_final_flush` 覆盖 |
| **batch_seq 在快速 fan-out 下回卷** | Low | Low | int 不会回卷, 但客户端用 batch_seq 排序时若收到旧帧可丢弃; protocol 标注 batch_seq 单调递增 |
| **Web SSE 事件顺序 vs CardKit sequence 顺序** | Low | Low | 各 channel 自己保证 in-channel 顺序; 跨 channel 一致性不在 Phase 2 范围 |
| **飞书 `subagents_status` element 在 N=1 时空 element 留下** | Low | Low | N=1 时不进 fan-out 桶, 不调 `update_subagents`, element 保持空 markdown 不渲染 |
| **协议 drift (Web TS 镜像漏)** | Med | High | 盲点 11 防御: post-impl review 必须 grep `web/src/` 找镜像; 加 cross-language consistency check |
| **OH-2 frozen prefix 被意外修改** | Low | High | progress 是 dynamic event, **绝不**进 system prompt; 复用 14 个 byte-stability 测试 |
| **N=1 path 引入新代码导致 V1 byte-identical 破坏** | Med | High | `test_v1_5_phase1_single_call_no_progress_emit` 严格断言 emitter 不创建, audit log byte-identical |
| **emit point 加在 _dispatch_tool_calls 内导致 inner-tool 失败行为变** | Med | Med | emit 用 try/except 兜底, 任何 emit 失败仅 log 不传播; 单元测试 `test_emit_no_op_when_emitter_absent` |

---

## 8. Implementation Plan

### 8.1 Branch + Commit 节奏

- Branch: `feat/multi-agent-delegate-v1.5-phase2` (off main `f0e5703`)
- 4 个独立 feature commit + 1 测试 commit + 1 docs commit:

| Commit | 范围 | 估时 |
|---|---|---|
| `feat(models): add SubagentProgressItem + SubagentProgressBatch dataclasses` | Q3 schema | 0.25 天 |
| `feat(subagent): emit progress at turn/tool boundaries in executor._loop` | Q1 emit points | 0.5 天 |
| `feat(runner): inject SubagentProgressEmitter with 250ms batched flush` | Q2 emitter + flush loop | 1 天 |
| `feat(channels): render subagent progress in Web SSE + Feishu CardKit` | Q4 + Q5 channel render | 2.5 天 (Web 1.5 + 飞书 1) |
| `test(subagent): 22 new tests for V1.5 Phase 2 streaming` | 测试 | 1 天 |
| `docs(subagent): ship report + ROADMAP/README update + B3 article draft` | 文档 | 1 天 |

### 8.2 OpenSpec change

`openspec/changes/add-multi-agent-delegate-v15-phase2/`:

- `proposal.md` — Phase 2 范围 + WHY 链接到本 design doc + Phase 1 ship report + ROADMAP
- `design.md` — 引用本 doc, 不重复
- `specs/subagent-system/spec.md` (modified):
  - ADDED: `subagent-system emits structured progress events at turn/tool boundaries during parallel fan-out`
  - ADDED: `SubagentProgressBatch is throttled at 250ms with per-batch dedup of latest state per sub_session_id`
  - ADDED: `progress event status state machine: thinking → tool_calling → tool_running → {completed/failed/aborted}`
  - MODIFIED: `single-spawn (N=1) path bypasses progress emission entirely (V1 byte-identical preserved)`
- `specs/web-channel/spec.md` (modified):
  - ADDED: `subagent_progress SSE event with batch_seq + items[] schema`
  - ADDED: `web SPA renders sub-agent tool_calls with 24px indent + 5-color palette`
- `specs/feishu-channel/spec.md` (modified):
  - ADDED: `subagents_status CardKit element renders per-batch markdown summary`
- `tasks.md` — 22-25 atomic task, TDD 顺序

### 8.3 Day-by-day 序列

| Day | 活动 | Output |
|-----|------|--------|
| 0.5 | 4-slot review on this design doc | Pass/fail + remediations |
| 1 | OpenSpec change 立项 + tasks.md | proposal/design/spec/tasks 落档 |
| 1.5 | Q3 schema commit | commit 1 |
| 2 | Q1 emit points commit (+ 6 unit) | commit 2 |
| 3 | Q2 emitter commit (+ 8 unit) | commit 3 |
| 4-5 | Q4 + Q5 channel render commit (Web SPA + 飞书 markdown) | commit 4 |
| 5.5 | 5 integration + 3 e2e | commit 5 (test) |
| 6 | 真机 multi-channel smoke (Web + 飞书) | smoke report |
| 6.5-7 | Ship report + ROADMAP + B3 article draft | commit 6 (docs) + push |

**总计 7-7.5 天 (含 buffer + review + OpenSpec 立项)**。**纯实施 5.25 天** (day 1.5-5)。

---

## 9. Acceptance Criteria

Phase 2 ship 的 hard gate:

1. ✅ 22+ 新测试全过 (unit + integration + e2e)
2. ✅ Phase 1 8+4 invariants 全过 (复用 invariant suite)
3. ✅ 0 V1 + Phase 1 行为 regression (byte-identical: N=1 path, audit log, frozen prefix)
4. ✅ OH-2 frozen prefix byte-stability 14 测试仍过
5. ✅ 真机 Web smoke: 用户在 N=3 fan-out 时 ≤ 1s 看到第一条子代理进度
6. ✅ 真机飞书 smoke: 同上, CardKit `subagents_status` element 250ms 节奏更新
7. ✅ Phase 1 e2e 真 LLM 测试 ratio 仍 < 1.5× (Phase 2 不引入显著开销)
8. ✅ Cross-language consistency check: `web/src/protocol.ts` `SERVER_SUBAGENT_PROGRESS` 镜像同步
9. ✅ Ship report 包含: 真机数据 + invariant 验证表 + Phase 1 backward-compat 证据 + B3 article 链接

---

## 10. References

- Phase 1 design doc: `.sisyphus/plans/2026-05-21-multi-agent-delegate-v1.5.md`
- Phase 1 ship report: `reports/multi-agent-delegate-v15-phase1-ship-2026-05-22.md`
- ROADMAP: `DailyWork/planning/ROADMAP.md` § Multi-Agent Delegate (line 117-309)
- Handoff: `DailyWork/handoff/handoff-2026-05-22-phase1-shipped-phase2-start.md`
- Review methodology: `DailyWork/reviews/spec-review-methodology-lessons.md` (14 盲点, 4-slot SOP, 盲点 11 跨语言 protocol drift)
- 代码 audit (read 2026-05-22):
  - [`src/pyclaw/core/agent/subagent/executor.py`](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/core/agent/subagent/executor.py) (525 行, _loop 在 line 275-344)
  - [`src/pyclaw/core/agent/tools/registry.py`](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/core/agent/tools/registry.py) (518 行, _run_subagent_parallel_bucket 在 line 238-305)
  - [`src/pyclaw/channels/web/chat.py`](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/channels/web/chat.py) (line 520-593 是事件 dispatch chain)
  - [`src/pyclaw/channels/feishu/streaming.py`](file:///Users/timeriver/CascadeProjects/Project/pyclaw/src/pyclaw/channels/feishu/streaming.py) (164 行, throttle_ms=100, STREAMING_ELEMENT_ID 模式)

---

## 11. Brainstorm 决策 Audit Trail (2026-05-22)

| Q# | 问题 | 答案 | 影响 |
|---|---|---|---|
| Q1 | progress event emit 粒度 | C — 每 tool_call 边界 | executor._loop 加 3 个 emit point |
| Q2 | throttle 策略 | C — 服务端 250ms 跨子代理 batching | registry 注入 SubagentProgressEmitter, 跟 parallel_batch_id 同路径 |
| Q3.1 | 含 tokens_so_far? | B — 不含 | UI 不渲 token 进度条 (中途估算不准) |
| Q3.2 | 含 partial_text? | B — 不含 | 维持 V1 byte-identical 边界 |
| Q3.3 | status 状态机 | A — 6 态含 aborted | thinking/tool_calling/tool_running/completed/failed/aborted |
| Q4 | Web UI 视觉 | B — 平铺加缩进 + 5 色调色板 | ToolCall card 加 subagent_origin prop + SubagentHeader 组件 |
| Q5 | 飞书 UI | C — 单独 element 整体替换 + emoji+颜色模板 | streaming.py 加 update_subagents 方法 + subagents_status element |

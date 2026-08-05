# Changelog

All notable changes to PyClaw are documented here. The format follows [Keep a
Changelog](https://keepachangelog.com/en/1.1.0/) and the project does not yet
publish numbered versions; entries are dated and grouped by OpenSpec change.

## [Unreleased]

## [0.2.3] — 2026-08-05

### Fixed

- **`/status` 命令展示** — 从纯文本空格对齐改为 markdown 表格，Web 端渲染为结构化 HTML table。
- **Web UI 品牌名残留** — 6 处 "PyClaw" 残留（左上角标题、登录页、消息气泡、空状态建议、localStorage key）全部改为 "Zeyi"。

## [0.2.2] — 2026-08-05

### Fixed

- **redis 延迟导入** — 5 个文件（`infra/redis.py`、`storage/lock/redis.py`、`storage/lock/mutex.py`、`storage/workspace/redis.py`、`storage/session/redis.py`）顶层 `import redis.asyncio` 导致 `pip install zeyi`（无 extras）import 失败。改为 TYPE_CHECKING + 函数内延迟导入，`pip install zeyi` 现在无需 `redis` 包即可 import，InMemory fallback 照常工作。
- **`/help` 命令展示** — 从纯文本空格 `ljust` 对齐改为 markdown 表格，Web 端 MarkdownRenderer 渲染为带边框/padding 的 HTML table，不再因空格压缩而错位。

## [0.2.1] — 2026-08-05

### `add-pip-installable-webui` — pip 安装即可用 Web UI

`pip install zeyi` 现在自带 React SPA 前端，不再需要 git clone + npm build。

#### Added

- **wheel 打包 `web/dist/`** — `pyproject.toml` force-include 前端构建产物，`pip install zeyi` 后 `zeyi` 命令直接启动完整 Web UI（不再是 404）。
- **`zeyi webui` CLI 子命令** — 显式别名，向后兼容 `zeyi`（无参 = 起 server + UI）。argparse subparser 可扩展未来子命令。
- **`--port` / `--host` CLI flags** — 端口优先级链：CLI > `PORT` env > `zeyi.json server.port` > 默认 8000。`--port 0` 支持随机端口（`is not None` 检查，非 `or`）。
- **`scripts/build.sh`** — 发布构建脚本，强制 `npm run build` → `python -m build` 顺序，并验证 wheel 含 `index.html`。
- **`scripts/install.sh`** — `curl | bash` 一键安装：检测 Python 3.12+ → 建 `~/.zeyi/venv` → pip install → `~/.local/bin/zeyi` wrapper。
- **`src/zeyi/cli_args.py`** — CLI 解析独立模块，不拉 FastAPI/uvicorn 依赖链，可单独测试。
- **11 个 TDD 测试** — 端口优先级、host、webui 子命令、`--port 0` 边界、短 flag `-p`。

#### Fixed

- **`app.py` SPA 路径解析** — 从硬编码源码树路径改为包内优先（`zeyi/web/dist`）+ dev fallback（`../../web/dist`），pip 安装和 dev 模式都正确解析。

### `add-multi-agent-delegate-v15-phase3` — V1.5 Phase 3 (cross-agent handoff)

Phase 3 of V1.5 multi-agent delegate: supervisor-mediated structured
handoff between sub-agents. Sub-agent A may declare "transfer to
reviewer" via `request_handoff` tool; main agent observes
`handoff_request` metadata in next turn and decides whether to dispatch.
All 8 V1 + 9 Phase 1 + 8 Phase 2 + 20 Phase 3 = 51 invariants pass.

#### Added

- **`request_handoff` builtin tool** (sub-agent-only) — sub-agents declare
  structured handoff intent; format validation (8-codepoint floor + 4-distinct
  entropy floor + 8KB cap on task; 16KB on context_hint), registry existence
  check, manifest whitelist check, "first attempt wins" dedup. Parent agent
  invocation auto-blocked at dispatch.
- **`AgentManifest.can_handoff_to: list[str] | None = None`** — two-state
  hybrid whitelist (None=open, list=whitelist; empty list rejected at parse
  time). Cross-field check: when set, `allowed_tools` must include
  `request_handoff` if `allowed_tools` is also set.
- **`HandoffSupervisor` + `PendingHandoffStore`** — session-keyed
  `pending_handoffs[session_id]` with sha256-hashed Redis key (prevents
  key-pattern injection); composite key
  `source_sub_session_id|target|task_hash` (prevents fan-out collision);
  worker-failover hydrate from Redis.
- **Deterministic LCS matching** — NFC-normalized longest common
  SUBSTRING + 4-decimal rounding + integer-multiplied threshold comparison
  (eliminates `difflib.SequenceMatcher` cross-Python-version flakiness).
  Single-match threshold 50%; merge-detection 30%.
- **Multi-match resolution** — merge-detection FIRST when ≥2 entries pass
  ≥30%; otherwise highest-LCS single-match with FIFO insertion_seq tie-break.
- **`effective_hop_index` tracking** — closes reducer-merge cap bypass
  (merged dispatches inherit `max(source) + 1`, so 4-chain merge cannot
  reset hop counting to 0).
- **`SubAgentSettings.max_handoff_chain_length: int = 5`** (range 1-20) —
  cap enforcement at supervisor dispatch using `effective_hop_index`. cap=1
  triggers Variant D advisory with NEGATIVE imperative.
- **`SubAgentSettings.handoff_enabled` / `pending_handoff_ttl_turns` /
  `handoff_reverse_lookup_enabled` / `handoff_phase3_deploy_grace_window_s`**
  — additional Phase 3 controls.
- **6 new audit event types**: `handoff_chain_started`,
  `subagent_handoff_chain_terminated`, `handoff_request_expired`,
  `handoff_request_lost`, `handoff_chain_blocked_at_origin`,
  `handoff_chain_recovered_from_legacy_extras`.
- **`subagent_invocation` audit fields** (conditional): `handoff_chain_id`,
  `handoff_hop_index`, `effective_hop_index`, `merged_from_chains`
  (deterministic ordering: `(effective_hop_index DESC, subagent_name ASC,
  chain_id ASC)`).
- **Frozen-prefix advisory variants A/B/C/D** — based on registry state +
  handoff_enabled + cap value. Variant B byte-identical to Phase 2 (no
  Phase 3 paragraph). Variant D (cap=1) emits NEGATIVE imperative.
- **`$synthetic:` namespace for SubagentProgressItem** — synthetic
  `$synthetic:chain_cap_exceeded:<target>` items emitted on cap-rejected
  dispatch; namespace prefix `$` forbidden in real agent names
  (manifest regex enforces); forward-compat for Phase 4+ synthetic events.
- **`SubagentProgressItem.handoff_chain_id` + `from_subagent`** —
  optional fields for chain context UI rendering.
- **`ToolResult.metadata: dict[str, Any] | None = None`** — new optional
  field carrying handoff_request intent. All audit/SSE serialization uses
  `model_dump(exclude_none=True)` so Phase 1/2 byte-compat preserved when
  metadata is None.

#### Changed

- `_run_subagent_parallel_bucket` builds per-call `ToolContext` with chain
  extras layered on top of Phase 1's `progress_batch_id` and Phase 2's
  `subagent_progress_emitter`. The handoff_extras lookup keyed by call_id
  is read from `parent_context.extras["pending_handoff_dispatch_extras"]`
  populated by the runner before `execute_tool_calls`.
- `subagent_advisory_section()` (real function name; not
  `frozen_prefix_advisory`) gains conditional Phase 3 sub-section. Format
  is markdown (`## Cross-Agent Handoff` heading), NOT XML wrapper as
  earlier draft claimed.

#### Test stats

- 163 new tests + 3 e2e (gated)
- Full suite: 2923 passed (+163 from 2760 baseline), 0 regression
- 51/51 invariants pass (14 OH-2 + 9 Phase 1 + 8 Phase 2 + 20 Phase 3)

See [reports/multi-agent-delegate-v15-phase3-ship-2026-05-29.md](./reports/multi-agent-delegate-v15-phase3-ship-2026-05-29.md)
for full details.

### `fix-tool-approval-and-permission-tiers` — Sprint 1

> **⚠️ Behaviour change — required reading for operators upgrading from
> earlier builds.** Until this change, `ToolApprovalHook` was declared but
> **never injected** in the runtime. Web users implicitly ran in YOLO mode —
> any `bash` / `write` / `edit` tool call executed without prompting,
> regardless of `toolsRequiringApproval` config (which was dead code).
>
> After this change, the hook is wired end-to-end. Web users will see a tool
> approval modal for tools listed in `toolsRequiringApproval` (default
> `["bash", "write", "edit"]`) when in `approval` tier (also the new
> default). Operators who want to preserve the old auto-execute behaviour
> have two options:
>
> 1. Set `channels.web.defaultPermissionTier: "yolo"` in `pyclaw.json`
>    (not recommended for production; documents the previous reality)
> 2. Set `channels.web.toolsRequiringApproval: []` (empty list — also
>    skips the approval flow under `approval` tier)
>
> See [docs/en/permissions.md](./docs/en/permissions.md) for the full
> three-tier model.

#### Added

- **Three permission tiers** — `read-only` / `approval` / `yolo`. User picks
  per turn via `chat.send.tier`; the frontend persists the choice in
  `localStorage`.
- **`tool_class` discriminator** on every built-in tool (`read` /
  `memory-write-safe` / `write`). The runner uses it to auto-deny
  write-class tools under `read-only` tier without invoking the hook.
- **`WebToolApprovalHook`** — concrete `ToolApprovalHook` for the Web
  channel using `asyncio.Event` (not polling) per design D6. Posts
  `tool.approve_request` events, awaits the user's response with a
  configurable timeout, and resolves to `approve` / `deny`.
- **`FeishuToolApprovalHook` + CardKit interactive card** — schema 2.0
  card with Approve / Deny buttons, 60-second countdown patched every
  5 s, terminal-state replacement on decision/timeout. Originator-only
  authorization: only the user who triggered the agent can resolve the
  decision; other group members see a toast and the card stays unchanged.
- **`AuditLogger`** — every decision (auto or user-driven) emits one
  INFO-level JSON line on `pyclaw.audit.tool_approval` logger with
  `decided_by` ∈ `auto:not-gated` / `auto:read-only` / `auto:timeout` /
  `auto:post-failed` / `<user-id>`.
- **Web frontend** — three tier pills in the input footer, `⌘K` palette
  actions (`Switch to Read-Only / Approval / YOLO mode`), tier badge in
  the existing tool approval modal.
- **Bilingual docs** — `docs/{en,zh}/permissions.md` covering the model,
  configuration, audit log, recovery, and follow-ups.

#### Changed

- `WebSettings` / `FeishuSettings` gain `defaultPermissionTier`,
  `toolApprovalTimeoutSeconds`, and (Feishu) `toolsRequiringApproval`.
  Existing configs without these fields use safe defaults
  (`approval`, `60`, `["bash", "write", "edit"]`).
- `WebSettings.toolsRequiringApproval` default changed from
  `["bash", "write"]` to `["bash", "write", "edit"]` to match the spec.
- `ChatSendMessage` accepts an optional `tier` field; invalid values are
  rejected at parse time.
- `RunRequest` accepts an optional `permission_tier_override`.
- `ToolApprovalHook.before_tool_execution` signature now accepts `tier`
  as a third positional argument. **Backward-compatible at runtime**
  (Protocol is `@runtime_checkable` and only checks method names) but
  existing custom hook implementations should add the parameter.
- `SessionQueue.set_approval_decision` now signals a per-decision
  `asyncio.Event` (via new `create_pending` API). Old polling readers
  still work; the new event-driven path also fixes K15.1 (orphan dict
  growth on session reset).

#### Fixed

- **K15** — `ToolApprovalHook` is now actually injected in the runtime
  (Web + Feishu channels). The protocol is no longer dormant.
- **K15.1** — `SessionQueue._approval_decisions` lifecycle: `reset()`
  now signals all outstanding pending entries with `approved=False`
  before clearing storage, preventing orphan awaiters across resets.

#### Documentation

- `README.md` / `README_CN.md`: replaced the previous ✅ "tool approval"
  status overclaim with an accurate description; added a dedicated
  `Tool Approval` row in the status table.
- `docs/{en,zh}/configuration.md`: documented the three new config fields
  with defaults.
- New `docs/{en,zh}/permissions.md`.

#### Tests

- 76 new tests across unit and integration:
  - `test_tool_class_registration.py` (9)
  - `test_audit_logger.py` (11)
  - `test_tool_approval_hook.py` (Web, 10)
  - `test_protocol_tier_field.py` (8)
  - `test_approval_registry.py` (Feishu, 7)
  - `test_approval_card.py` (8)
  - `test_card_callback.py` (5)
  - `test_tool_approval_hook.py` (Feishu, 9)
  - `test_tool_approval_e2e.py` (5)
  - Existing `test_tool_approval.py` updated with 4 new tier tests
- All tests run under `pytest tests/ --ignore=tests/e2e`. Final count:
  **2015 passed, 30 skipped** (vs 1939 baseline → +76 net).

#### Sprint 1 follow-ups deliberately deferred

| ID | Item | Rationale |
|----|------|-----------|
| TA1 | Per-tool glob (`bash:rm -rf *: deny`) | Sprint 1.1 — simple list ships first, glob layered on top once stable |
| TA2 | Audit log persistence (Redis / SQLite) | Sprint 1.1 if needed — structured logger covers ops grep today |
| TA3 | Per-user permission profile | Pairs with multi-tenancy; do together |
| TA4 | Approval rule engine / policy DSL | Premature for current scale |
| TA5 | Approval analytics dashboard | Requires TA2 first |

See [`DailyWork/planning/KNOWN-ISSUES.md`](./DailyWork/planning/KNOWN-ISSUES.md)
for the full follow-up tracker.

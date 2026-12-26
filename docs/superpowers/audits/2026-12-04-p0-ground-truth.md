# P0 Ground-Truth-First Audit

日期：2026-12-04
口径：P0（合并 zeyi + 骨架）将引用的每一个代码事实。按 `review-methodology.md` Phase 0 执行。
**锚点基准**：所有 `file:line` 以合并源 `upstream/main = dfa88fc` 为准，不以本地 zeyi 工作副本为准（见 A0）。

---

## A0. 合并源

| 事实 | 证据 |
|---|---|
| GitHub `Timeflys2018/zeyi` main = `dfa88fc` | `git ls-remote --heads origin main` |
| 本地 zeyi 工作副本 HEAD = `340109a`，比 GitHub **多 1 个未推送提交**，GitHub 无本地没有的提交 | `git rev-list --count HEAD..origin/main` = 0；`origin/main..HEAD` = `340109a` |
| `340109a` 只改 `src/zeyi/channels/web/routes.py`（+20 行，纯新增 `/api/mcp`） | `git show --stat 340109a` |
| 决定：合并 `upstream/main`（`dfa88fc`）。`340109a` 是 owner 在另一仓库的未推送工作，不代推；owner 推送后经 `git merge upstream/main` 自然带入 | — |
| 下文其余锚点在 `dfa88fc` 与 `340109a` 中行号一致（逐条 `git show dfa88fc:<file> \| grep -n` 核过）；`routes.py` 以 `dfa88fc` 行号为准 | — |

## A1. 环境

| 项 | 值 |
|---|---|
| OS | macOS（Darwin 25.3.0，arm64） |
| Python | 3.12.9（zeyi `.venv`） |
| bun | 1.3.10 |
| openspec CLI | 2.1.1 |
| Chrome / Playwright Chromium | 已装（`chromium-1255`） |
| Redis | 未装 → 必须走 zeyi 的无 Redis 模式 |
| 端口 8000 / 5173 / 9222 | 空闲 |
| Mify 网关 `gateway.example.com` | 可达（无 key 返回 401） |
| DeepSeek 官方 `api.deepseek.com` | 可达（无 key 返回 401）；本机未设 `DEEPSEEK_API_KEY` |

**真实依赖冒烟（已跑）**：经 zeyi 自己的 `LLMClient`，`ProviderSettings(litellmProvider="openai", baseURL=<Mify>)` + 模型 `deepseek/deepseek-v4-pro`，流式返回 `tool_call_deltas`，模型以中文参数调用 `memory_search`。证明：带斜杠的网关模型名经 `custom_llm_provider="openai"` 原样到达网关，不会被 LiteLLM 当成内置 `deepseek` 供应商（`core/agent/llm.py:249-250`）。证据层：真实依赖。

## A2. zeyi 测试基线（`dfa88fc` 等价代码，`-m "not e2e"`，无 `-x`）

`10 failed, 3117 passed, 32 skipped`。**10 个失败全部是环境问题，非代码缺陷**：

| 失败 | 根因 | PEF |
|---|---|---|
| `tests/unit/core/agent/tools/test_office_read.py` × 6 | 测试辅助函数 `import docx`（`:43`），而 `python-docx` 不在任何依赖组；`markitdown[docx]` 用的是 `mammoth` | `pre-existing-friction`：dev 依赖缺 `python-docx` |
| `tests/unit/skills/test_integration.py::TestEndToEndPipeline` × 4 | 测试不封闭：`discover_skills(tmp_path)` 同时扫默认 `~/.agents/skills`（`infra/settings.py:388`），本机该目录有 2 个真实技能 | `pre-existing-friction`：技能测试读宿主 home |

合并后的回归基线即此 10 项；E 系列改动不得新增失败。

## A3. 扩展注入（E1 / E2）

| 事实 | 锚点 |
|---|---|
| `create_app()` 无参数 | `app.py:535` |
| `load_settings()` 在 `_lifespan` 内**再次**调用，不读 `create_app` 的结果 | `app.py:37`、`app.py:537`、`app.py:656` |
| 运行时只有 `app.py` 三处、CLI（`cli/skills.py:164/195/272`）、SDK（`_client.py:57`）调用 `load_settings` | 全量 grep |
| `load_settings()` 搜索路径含**当前目录**的 `zeyi.json`、`configs/zeyi.json` | `infra/settings.py:24-29` |
| `app.state.settings` 在 lifespan 赋值，请求时由 `chat.py:391` 读取 | `app.py:289`、`channels/web/chat.py:391` |
| `main()` 以字符串工厂 `"zeyi.app:create_app"` + `reload=True` 启动 uvicorn | `app.py:652-662` |
| 工厂已有 `external_tool_registrar` 参数，MCP 已在用 | `core/agent/factory.py:34`、`:154-155`；`app.py:139-160` |
| 技能提供者在工厂内写死 | `core/agent/factory.py:99-101` |
| `SkillViewTool` 绑定该写死的提供者 | `core/agent/factory.py:103-106` |
| `create_agent_runner_deps` 生产调用方：`app.py:151`、`_client.py:167`（SDK） | 全量 grep |
| 有测试读 `app.py` **源码文本**，要求第一处 `create_agent_runner_deps(` 调用的参数里含 `lock_manager=lock_manager` | `tests/integration/test_app_curator_wiring.py:31-40` |

**推论**：只给 `create_app` 加参数而不改 `_lifespan` 读配置的方式，OpenSteward 的配置会被 lifespan 静默丢弃（盲点 10：单测绿、真服务跑错配置）。

## A4. 技能协议（E3）

| 事实 | 锚点 |
|---|---|
| `SkillProvider` 协议只有 `resolve_skills_prompt` | `core/hooks.py:69-70` |
| `SkillViewTool` 以 `Any` 接收提供者并调用 `get_skill_detail` → 协议之外的鸭子类型 | `core/agent/tools/skill_view.py:25`、`:31` |
| 默认实现两个方法都有 | `skills/provider.py:20`、`:33` |
| `skills_section` 已输出 `<location>`；但 runner 优先使用提供者返回的 `skills_prompt` 字符串 | `core/agent/system_prompt.py:91`、`:264` |
| 技能默认目录：`~/.zeyi/skills`、`~/.agents/skills`、`~/.claude/skills` | `infra/settings.py:387-389` |

## A5. 人格与预算（E4）

| 事实 | 锚点 |
|---|---|
| `PromptInputs.identity` 默认英文 "You are Zeyi…"，runner 构造 `PromptInputs` 时**不传** identity | `system_prompt.py:32`；`runner.py:337-349` |
| identity 段 `truncatable=False`；tools 段 `truncatable=False` | `system_prompt.py:258`、`:262` |
| 裁剪优先级不含 identity | `system_prompt.py:189-195` |
| token 估算 `len(text) // 4` 的独立副本 | `system_prompt.py:47`、`:229`；`runner.py:559`、`:1274`；`compaction/planning.py:37` |
| 裁剪时按 `overflow * 4` 字符反推 → 估算改了而这里不改，中文会被多裁约 4 倍 | `system_prompt.py:223` |
| 另一套估算 | `compaction/hardening.py:95` |

## A6. 记忆（P0 验收"新会话仍能召回"）

| 事实 | 锚点 |
|---|---|
| 记忆键 = 会话 id 中 `:s:` 之前的部分；无 `:s:` 则整段 | `core/agent/tools/memorize.py:108-110` |
| 该函数有 4 份逐字相同的副本 + 1 份变体 | `memorize.py:108`、`forget.py:123`、`core/memory_archive.py:17`、`core/context_engine.py:103`；变体 `context_engine.py:28-31` |
| 会话 id 生成为 `{session_key}:s:{hex}` | `storage/session/base.py:32-34` |
| Web 新建会话 session_key = `web:{user_id}` | `channels/web/routes.py:185-191` |
| 前端先 POST `/api/sessions` 拿 id | `web/src/pages/Chat.tsx:90`、`:162` |
| **POST 失败时前端回退为 `conv_${Date.now()}`**，服务端拼成 `web:{uid}:conv_…`（无 `:s:`）→ 该会话的记忆键独立，静默与其他会话隔离 | `web/src/pages/Chat.tsx:99`；`channels/web/chat.py:434` |
| 飞书会话键 `feishu:{app_id}:{open_id}`（私聊）/ `feishu:{app_id}:{chat_id}`（群） | `channels/feishu/handler.py:92`、`:198-203` |
| **同一个人在 Web 与飞书私聊的记忆键不同** → 单用户产品里同一个人有两份记忆 | 上两行合看 |
| `MemoryStore` 有 `search` / `index_get` / `search_archives`；`MemoryEntry` 有 `source_session_id`、`created_at`、`updated_at`、`status`、`use_count`，**无"替代了谁"的链** | `storage/memory/base.py:10-60` |
| 记忆检索用 jieba 分词的 FTS5 | `storage/memory/sqlite.py:13-15`、`:39` |
| 已有记忆工具：`memorize`、`forget`、`update_working_memory`；无 search/get/explain 工具 | `core/agent/tools/` 目录 |

## A7. 数据目录

| 事实 | 锚点 |
|---|---|
| Settings 字段默认 `~/.zeyi/*` | `infra/settings.py:115`、`:374`、`:387`、`:546` |
| **不经 Settings 的硬编码 `~/.zeyi`** | `storage/workspace/file.py:7`、`storage/session/factory.py:28`、`channels/feishu/handler.py:138`、`channels/feishu/webhook.py:65`；`factory.py:59`（`~/zeyi-workspace`） |
| 本机已有 `~/.zeyi`（`memory/`、`workspaces/`），是 owner 的真实 zeyi 数据 | `ls ~/.zeyi` |
| 本地 zeyi 有 gitignored 的 `configs/zeyi.json`（含密钥），不随历史合并进来 | `git ls-files configs/` 只有 example 与 md |

**推论**：OpenSteward 若沿用默认值，会读写 owner 的 zeyi 记忆与会话；若只改 Settings 字段，硬编码处仍会落到 `~/.zeyi`。

## A8. opensteward 仓库现状

| 事实 | 证据 |
|---|---|
| 1 个提交 `7d61c9a`；`docs/`、`.omo/` 未跟踪 | `git log`、`git status` |
| `core.hooksPath=.githooks`；pre-push 范围 `--not --remotes=origin` | `.githooks/pre-push` |
| `.gitignore` 不含 `zeyi.json` / `opensteward.json` | `.gitignore` |

<div align="center">

> **Superseded.** This is the pre-rename English README (`PyClaw`, an earlier name of the
> engine now published as `zeyi`). The product README is [README.md](./README.md); the repo
> name, clone URL, import paths and config filenames quoted below are **out of date** and kept
> only as a historical record. Do not follow the install instructions below.

# 🐍 PyClaw

**A production-grade Python AI Agent framework with persistent memory, hooks-driven architecture, and compute-storage separation.**

**English (current)** · [中文](./README.md) · [📚 WeChat Article Collection (Time留痕) →](https://mp.weixin.qq.com/mp/appmsgalbum?__biz=MzY5ODI5NzUwNA==&action=getalbum&album_id=4503553062812516353)

[![License](https://img.shields.io/badge/license-MIT-green.svg?style=flat-square)](./LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-2643%20passed-brightgreen.svg?style=flat-square)]()
[![Memory](https://img.shields.io/badge/memory-4--layer%20%E2%9C%93-blueviolet.svg?style=flat-square)]()
[![FTS5](https://img.shields.io/badge/FTS5-jieba%20tokenizer-orange.svg?style=flat-square)]()
[![Channels](https://img.shields.io/badge/channels-Feishu%20%2B%20Web-blue.svg?style=flat-square)]()
[![OpenAI Compat](https://img.shields.io/badge/API-OpenAI%20compatible-412991.svg?style=flat-square&logo=openai&logoColor=white)]()

</div>

<br clear="all"/>

![PyClaw Web Channel](./docs/assets/web-channel-chat.png?v=2)

---

## 🎯 Positioning

> **The team's own AI agent — where your team already talks, with memory that compounds, learning that's measurable, and isolation strong enough for enterprise.**

Most AI agents start every session from a blank slate: the user repeats context, repeats conventions, repeats their toolchain. **PyClaw is built on the opposite bet: an agent embedded in the team's own communication platform, that remembers across weeks, learns the team's recurring playbooks on its own, and is governed by the team's approval flow.**

### Four design commitments

- **🧠 Memory is a tier-zero feature, not a plugin.** Sessions, facts, procedures, vector archives — four layers (L1-L4) in the agent loop, queried every turn. Native Chinese FTS5 + jieba tokenizer; 30-day stale / 90-day archive lifecycle managed by an async Curator with distributed-safe Redis SETNX locking. Without this, the rest is a wrapper.
- **📈 The agent gets measurably better, not just chattier.** Successful sessions auto-extract SOPs; high-frequency SOPs auto-graduate into reusable SKILL.md (v2 supports version evolution; old versions backed up to `skill_history/`); outdated ones are forgotten by the agent itself via `forget`. No fine-tuning, no vendor lock. **14 byte-stability tests** prove the "90%+ prompt cache hit" claim — not marketing, an invariant.
- **💬 Group-native, not IDE-native.** Feishu CardKit + Web React SPA share the same agent core; **Session Affinity Gateway scales horizontally to active-active multi-worker** (Redis affinity registry + PubSub cross-worker forwarding, 3-worker production smoke verified). Designers, PMs, ops talk to the same agent as engineers — no surface switching.
- **🛡 Enterprise governance is the floor, not an enterprise add-on.** Three permission tiers (read-only / approval / yolo) + per-user profile + Anthropic **srt real OS sandbox** (macOS Seatbelt / Linux bubblewrap+seccomp, **8 architectural invariants** + fail-closed) + structured JSON audit log + Feishu originator-only CardKit. Off-the-shelf, day one.

### Where PyClaw fits — and where it doesn't

The 2026 agent landscape has settled into four paths, each optimizing a different quadrant:

| Path | Representatives | Optimizes for | Fatal weakness |
|------|-----------------|---------------|----------------|
| **IDE coding agent** | Claude Code · Cursor · OpenCode · Aider | One developer + one editor + deep code understanding | No team memory, no approval flow |
| **OAuth personal assistant** | OpenHuman (21k★, 3 months) | 100+ pre-fetched OAuth services compress cold-start to minutes | Desktop-only, no server form factor; enterprise IT won't approve 118 third-party OAuth grants |
| **Self-improving learning agent** | Hermes (Nous Research, 160k★) | Agent continuously rewriting its own skill library (deepest self-evolution) | Single-gateway assumption, no server-side multi-worker horizontal scaling |
| **Team-aware enterprise agent** | **PyClaw** | The team accumulating institutional memory, with sandbox + audit + multi-channel built-in | Cold-start through conversation accumulation (no OAuth); self-evolution depth lags Hermes |

**PyClaw is path #4.** We don't compete with Claude Code on editor polish, OpenHuman on OAuth breadth, or LangGraph on graph-state runtime. We compete on a single sentence: **the team has its own institutional memory, and the agent is part of that team.**

### Reverse calibration — six dimensions where PyClaw already leads

Honest comparison after researching OpenClaw / Hermes / OpenHuman (full table in the B1 WeChat article):

| Dimension | OpenClaw | Hermes | OpenHuman | **PyClaw** |
|-----------|----------|--------|-----------|------------|
| **Multi-worker horizontal scaling** | ✅ multi-instance | ❌ single gateway | ❌ desktop-only | ✅ Session Affinity Gateway + PubSub forwarding |
| **Enterprise OS sandbox** | ❌ none built-in | ⚠️ container | ⚠️ Landlock + bwrap | ✅ Anthropic srt + 8 invariants + fail-closed |
| **Chinese FTS** | ❌ | ❌ | ❌ | ✅ FTS5 + jieba + stop words + trigram→jieba auto-migration |
| **Enterprise tool approval** | ✅ CardKit | ⚠️ command list | ❌ desktop popup only | ✅ Web modal + Feishu CardKit + originator-only + three tiers |
| **Cross-ecosystem skill discovery** | ⚠️ proprietary | ✅ agentskills.io | ⚠️ proprietary + QuickJS | ✅ 7-layer discovery (reads Claude Code / OpenCode / Crush / Cursor) |
| **Test scale** | N/A | ⚠️ partial e2e | ⚠️ partial e2e | ✅ **2643** unit/integration + 10 real-LLM E2E |

### Good fit / wrong tool

- ✅ **Good fit**: an engineering / ops / product team that lives in Feishu or a web console, repeats certain workflows weekly, and needs an agent that **gets smarter the longer you use it, doesn't leak secrets across tenants, and produces an audit trail**.
- ❌ **Wrong tool**: a single solo developer who wants the deepest possible IDE integration (use Claude Code / Cursor); a personal assistant that magically knows your inbox / calendar on day one (use OpenHuman); a graph-orchestration framework for arbitrary multi-agent DAGs (use LangGraph).

For a 6,000-word deep dive comparing all four paths with source-code-level evidence, the five borrowed techniques, and the reverse calibration, see the WeChat article: [OpenClaw / Hermes / OpenHuman / PyClaw 四种 Agent 架构路径](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484047&idx=1&sn=8b15ad35cd6d7465550d165901e084f1&scene=21#wechat_redirect).

---

## ✨ Why PyClaw?

OpenClaw is a powerful multi-channel AI assistant — but its TypeScript monolith (17,000+ files) tightly couples compute and storage, and lacks production-grade memory. PyClaw rebuilds it from scratch in Python with a **memory-first, hooks-driven, horizontally scalable** architecture:

- 🧠 **4-Layer Memory System** — L1 Redis hot index → L2 facts → L3 procedures → L4 vector archives. Production-ready, fully integrated into the agent loop.
- 🔄 **Self-Evolution** — Auto-extracts SOPs from sessions, curates lifecycle (30d stale / 90d archive), agent can actively forget outdated procedures. **Skill graduation v2** allows improved SOPs to atomically replace old auto-generated SKILL.md files (history backed up to `skill_history/`). No fine-tuning needed.
- 🪝 **Hooks-Driven Architecture** — Memory injection, working memory, nudges, tool approval, output compression — all built as pluggable hooks. Add your own without touching core.
- ☁️ **Compute-Storage Separation** — Stateless workers behind any load balancer. Sessions in Redis, memory in SQLite/Redis, embeddings via litellm.
- 🌐 **Multi-Channel** — Feishu (Lark) WebSocket cluster + Web channel with React SPA + OpenAI-compatible `/v1/chat/completions` SSE.
- 🚦 **Session Affinity Gateway** — Active-active multi-worker scaling via Redis-backed affinity routing + PubSub forwarding. Same session always handled by the same worker, regardless of how Feishu/LB dispatches messages. Failover via TTL + PUBLISH-subscriber-count detection.
- 🇨🇳 **Built for Chinese** — FTS5 + jieba tokenizer for Chinese full-text memory search. Stop words. Auto-migration from trigram.
- 🎯 **Prompt Budget Engineering** — Frozen prefix (cacheable) + per-turn suffix (dynamic). Priority-based truncation. **90%+ prompt cache hit rate verified by 14-test byte-stability invariant suite** (clean-room reimplementation of OpenHuman's KV-cache invariant).
- 🗜 **Tool Output Compressor** — rule-based ANSI strip + collapse-whitespace + head/tail + regex_replace pipeline applied before tool results enter LLM history. Built-in rules for `git diff/log/status` / `pytest` / `npm/pip install` / `docker` / `web_fetch`. ~30-50% input token savings on bash-heavy sessions. Inspired by OpenHuman TokenJuice (clean-room implementation; OpenHuman is GPL-3.0).
- 🛡 **Smart Approval (no fatigue)** — `bash_approval_mode: "smart"` auto-approves read commands (`cat`/`ls`/`git status`/`python -c` and ~50 more) while still gating writes. Eliminates the "user gives up and switches to yolo" failure mode that plagues simple approval lists. **Approval is a UX layer, not a security layer; security is bound by srt sandbox.**
- 🤖 **Sub-Agent System** — Markdown manifest + isolated executor + 8 architecture invariants (sandbox/tier/abort/workspace/memory inheritance is **structural, not runtime check**). 5-layer discovery (`<workspace>/agents/` / `~/.openclaw/agents/` / `.claude/agents/` / etc.). License-clean: zero bundled personas, users bring their own. **`omit_memory_context` / `omit_skills_catalog` / `omit_working_memory` toggles** for token-economy specialized agents (e.g., `summarizer`, `reviewer`).

---

## 🚀 Quick Start

> **Going beyond 2-minute setup?** Jump to [§ Configuration & Deployment](#️-configuration--deployment) for full guides on local dev, single-instance Docker, 3-worker active-active, multi-user isolation, sandboxing, MCP servers, and tool approval.

### As a Feishu (Lark) Bot — 2 minutes

```bash
git clone https://github.com/Timeflys2018/pyclaw.git && cd pyclaw
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"

# Configure Feishu app credentials in configs/pyclaw.json
.venv/bin/python -c "import json,pathlib; pathlib.Path('configs/pyclaw.json').write_text(json.dumps({
  'channels': {'feishu': {'enabled': True, 'appId': 'cli_...', 'appSecret': '...'}}
}, indent=2))"

./scripts/start.sh
```

> 📖 **More**: full `pyclaw.json` schema in the [configuration reference](./docs/en/configuration.md), or copy [`configs/pyclaw.example.json`](./configs/pyclaw.example.json). Production single-instance deploy: see [deployment guide § Single Docker](./docs/en/deployment.md).

### As a Web Agent — 2 minutes

```bash
./scripts/start.sh                # Starts backend + auto-builds React SPA
open http://localhost:8000        # Login (default: admin / changeme)
```

Web channel ships with: streaming chat with inline execution trace (tool calls + memory hits + token usage), multimodal input (paste / drop / attach images), `⌘K` command palette, keyboard shortcuts, session rename + delete, dual-theme (light/dark), tool approval modal, OpenAI-compatible API for third-party clients.

> 📖 **More**: tune the 3-tier permission model (`read-only` / `approval` / `yolo`) in the [permissions guide](./docs/en/permissions.md). Add MCP servers (GitHub, filesystem, etc.) via the [MCP guide](./docs/en/mcp.md). Multi-user team deploy with per-user tier isolation: see [multi-user deployment](./docs/en/multi-user-deployment.md).

### As a Library

```python
from pyclaw.core.agent.factory import build_agent_runner
from pyclaw.infra.settings import load_settings

settings = load_settings("configs/pyclaw.json")
runner = build_agent_runner(settings)

async for event in runner.run("Help me debug this Python error..."):
    print(event)
```

> 📖 **More**: settings types, hooks, and the agent loop API live in [architecture decisions](./docs/en/architecture-decisions.md) (D1–D26) and [context engine](./docs/en/context-engine.md).

---

## 🧠 Memory System (Headline Feature)

The memory system is a **4-layer pipeline** integrated into every prompt:

```mermaid
flowchart LR
    User["User Prompt"] --> L1["L1: Redis<br/>Working Memory<br/>(per session)"]
    User --> L2["L2: SQLite + FTS5<br/>Facts<br/>(jieba tokenizer)"]
    User --> L3["L3: SQLite + FTS5<br/>Procedures/SOPs"]
    User --> L4["L4: SQLite + sqlite-vec<br/>Session Archives"]

    L1 -.snapshot.-> Prompt["Frozen Prefix"]
    L2 -.facts ≤3.-> Dynamic["Dynamic Zone"]
    L3 -.procedures ≤2.-> Dynamic
    L4 -.semantic search.-> Dynamic

    Prompt --> Agent[Agent Loop]
    Dynamic --> Agent

    style L1 fill:#fff3e0,stroke:#e65100
    style L2 fill:#e8f5e9,stroke:#2e7d32
    style L3 fill:#e8f5e9,stroke:#2e7d32
    style L4 fill:#e3f2fd,stroke:#1565c0
```

**Hooks that drive it** (no LLM-side changes needed):

| Hook | What it does |
|------|--------------|
| `WorkingMemoryHook` | Injects `<working_memory>` XML into every turn (per-session Redis KV) |
| `MemoryNudgeHook` | Every 10 turns, nudges agent: "Consider using `memorize`." Counter resets on use |
| `archive_session_background` | On `/new`, archives old session → L4 with vector embedding (non-blocking) |
| `ContextEngine.assemble` | Searches L2/L3 by user prompt, injects top-K facts + procedures |

**Tools the agent calls itself**:

- `memorize` — Persist to L2 (facts) or L3 (procedures). "No execution, no memory" guard.
- `forget` — Archive outdated/failed SOPs. Agent-initiated lifecycle management.
- `update_working_memory` — Per-session scratchpad (1024 char cap, 7-day TTL, FIFO eviction).
- `skill_view` — Progressive disclosure: load full SKILL.md content on demand.

---

## 🔄 Self-Evolution (New!)

PyClaw's agent **improves itself** over time — no fine-tuning, no retraining:

```mermaid
flowchart LR
    subgraph Extract["1. Extract"]
        A[Task] --> B[Tracker Hook]
        B --> C{Session end?}
        C -->|threshold met| D[LLM extract]
        D --> E[Dedup + Write L3]
    end

    subgraph Curate["2. Curate"]
        E --> F[Search hit<br/>bump count]
        F --> G{90d unused?}
        G -->|yes| H[archived]
        I[forget tool] --> H
    end

    subgraph Graduate["3. Graduate"]
        F --> J{count ≥ 5<br/>age ≥ 7d?}
        J -->|yes| K[SKILL.md]
        K --> L[skill_view]
    end

    style Extract fill:#e8f5e9,stroke:#2e7d32
    style Curate fill:#fff3e0,stroke:#e65100
    style Graduate fill:#e3f2fd,stroke:#1565c0
```

**The timeline:**

| Day | What happens |
|-----|-------------|
| Day 1 | Agent follows instructions normally |
| Day 7 | Extracts reusable SOPs from successful sessions |
| Day 30 | Unused SOPs flagged as stale (still active, CLI visible) |
| Day 60 | Agent actively forgets outdated SOPs via `forget` tool |
| Day 90 | Curator auto-archives remaining unused SOPs |
| Day 90+ | High-frequency SOPs (use_count ≥ N + age ≥ M days) auto-graduate to SKILL.md via Curator (template or LLM-enrich mode) |

**Key design decisions:**
- **Strict rejection bias** — better to miss a valid SOP than learn a bad one
- **Stale is computed, not stored** — active SOPs remain searchable; "stale" is a CLI view, not a DB state
- **Deterministic + Agent-driven** — Curator handles time decay; `forget` tool handles quality judgment
- **Distributed-safe** — Redis SETNX lock ensures only one Curator instance runs across workers

---

## 🏛 Architecture

```mermaid
graph TB
    subgraph Channels["🌐 Channels"]
        CH[Feishu WebSocket · Web WS · OpenAI SSE]
    end

    subgraph Compute["☁️ Compute Layer — Stateless Workers"]
        direction TB
        Runner["Agent Runner · ~1100-line loop<br/>Frozen Prefix · Per-Turn Suffix · Prompt Budget"]
        Tools["Tools: bash · read · write · edit · grep · glob · web_fetch<br/>memorize · forget · update_working_memory · skill_view"]
        Hooks["Hooks: WorkingMemory · MemoryNudge · ToolApproval · SopTracker"]
        CE["Context Engine: assemble + memory search + compact"]
        Infra["Infra: TaskManager · Curator · Skill Graduation · Settings"]
    end

    subgraph Storage["💾 Storage Layer"]
        direction TB
        Redis[("Redis<br/>Sessions · Locks · L1 Index · Working Memory")]
        Memory[("SQLite + FTS5 + jieba<br/>L2 Facts · L3 Procedures")]
        Vec[("sqlite-vec<br/>L4 Session Archives")]
        Embed["Embedding API · litellm"]
    end

    CH --> Runner
    Runner --> Tools
    Runner --> Hooks
    Runner --> CE
    Hooks --> Redis
    CE --> Memory
    CE --> Vec
    CE --> Embed
    Infra --> Redis

    style Channels fill:#e3f2fd,stroke:#1565c0
    style Compute fill:#f3e5f5,stroke:#6a1b9a
    style Storage fill:#e8f5e9,stroke:#2e7d32
```

---

## 📊 Current Status

| Layer | Status | Highlights |
|-------|--------|-----------|
| **Agent Core** | ✅ | ~1100-line single loop, 11 builtin tools (Tier 2: `web_fetch` / `grep` / `glob`), hook system, 5-file compaction subsystem, frozen-prefix byte-stability invariant |
| **Memory System** | ✅ | 4-layer (L1/L2/L3/L4), FTS5 + jieba, sqlite-vec, auto-migration from trigram |
| **Context Engine** | ✅ | Frozen/per-turn split, memory search, L1 snapshot, prompt budget |
| **Session Store** | ✅ | Redis (production) + InMemory (dev), SessionKey/SessionId rotation, DAG tree |
| **Feishu Channel** | ✅ | WebSocket cluster (50 workers), CardKit streaming, slash commands |
| **Web Channel** | ✅ | React 19 SPA · Linear/Cursor visual · execution trace · multimodal · ⌘K palette · keyboard shortcuts · session CRUD · OpenAI-compat SSE · JWT auth · **tool approval modal + 3-tier permissions (read-only / approval / yolo)** |
| **Tool Approval** | ✅ | End-to-end: WebToolApprovalHook + Feishu CardKit interactive card (originator-only authorization) · per-turn tier override · structured JSON audit log. See [permissions guide](./docs/en/permissions.md) |
| **MCP Client** | ✅ | stdio servers · `{server}:{tool}` namespace · trust-tier mapping with operator overrides (de-escalation only) · `/mcp list / restart / logs` · non-blocking startup with `/health` advisory · `{env:VAR}` secret placeholders. See [MCP guide](./docs/en/mcp.md) |
| **Skill Hub** | ✅ | ClawHub-compatible, progressive disclosure, **7-layer discovery (incl. `.claude/skills/` cross-ecosystem read)**, `pyclaw-skill` CLI. See [skill-hub-compatibility.md](./docs/en/skill-hub-compatibility.md#discovery-order-high--low-priority) |
| **Builtin Tier 2 tools** | ✅ | In-process `web_fetch` (httpx + markdownify), `grep` (Python `re`, sandbox-friendly), `glob` (mtime-sorted), optional `fetch_mcp_resource`. All `tool_class="read"` so they work under `tier=read-only` where `bash` is denied. See [builtin-tools.md](./docs/en/builtin-tools.md) |
| **Prompt Engineering** | ✅ | `PromptBudgetConfig`, frozen prefix caching, priority truncation |
| **TaskManager** | ✅ | Centralized async lifecycle, K8s-grade graceful shutdown |
| **Self-Evolution** | ✅ | SOP extraction + Curator lifecycle (30d/90d) + ForgetTool + Skill Graduation (high-frequency SOPs → SKILL.md) + CLI audit |
| **Session Affinity Gateway** | ✅ | Active-active multi-worker scaling, Redis affinity + PubSub forwarding, failover via PUBLISH-0 fallback |
| **Sub-Agent System** | ✅ | 5-layer discovery, `.md + frontmatter` manifest, isolated context window, tier/sandbox/memory inheritance, depth-1 limit, `/agents` slash command. License-clean (zero bundled personas). `omit_memory_context` / `omit_skills_catalog` / `omit_working_memory` toggles for token-economy specialization. See [subagents guide](./docs/en/subagents.md). |
| **Tool Output Compressor** | ✅ | Rule-based 4-strategy pipeline (strip_ansi / regex_replace / collapse_whitespace / head_tail). 8 builtin rules for git/pytest/npm/pip/docker/web_fetch. `enable_output_compression: true` default. ~30-50% input-token savings on bash-heavy sessions. Inspired by OpenHuman TokenJuice (clean-room). |
| **Smart Approval (UX layer)** | ✅ | `bash_approval_mode: "smart"` auto-approves ~50 read commands (`cat`/`ls`/`git status`/`python -c`/...); writes still gate via approval modal/CardKit. Audit log tracks `decided_by="auto:bash-smart-read"`. Eliminates approval fatigue without weakening sandbox security. |
| **Frozen Prefix Stability** | ✅ | 14-test byte-stability invariant suite proves the "90%+ prompt cache hit" claim. Clean-room reimplementation of OpenHuman's KV-cache architectural invariant. |
| **Multi-Agent Delegate (V1.5 Phase 1)** | ✅ | **Parallel fan-out** (parent emits N sub_agent tool calls in same turn → concurrent via `asyncio.gather`) + `progress_batch_id` audit correlation + **fail-soft** (failed task does not cancel siblings) + distinct `[Sub-agent failed:` / `[Sub-agent aborted by parent]` prefixes + `max_parallel_per_turn` rate limit (default 5) + `reduce_subagent_results` builtin tool (4 strategies: concat/merge_json/vote/first_success) + supervisor advisory in frozen prefix. All 8 V1 invariants preserved under fan-out. **Phase 2/3** (streaming + cross-agent handoff) await triggers. **Explicit non-goals**: LangGraph DAG runtime, Hermes RPC mesh. |
| **Dreaming Engine** | 🔲 | Planned: Light/Deep/REM memory consolidation |

**Test stats:** 2643 unit/integration tests + 10 real-LLM E2E tests · ~14K lines Python · ~115 source files (as of 2026-05-21)

---

## 🎬 Feature Highlights

### 4-Layer Memory + Chinese FTS5

```python
# L2/L3 search hits → injected as <facts> / <procedures> XML in dynamic zone
# All four layers are searched per turn, results blended by priority

# Example: Chinese query just works
agent.run("帮我看一下飞书 streaming 模块的 token 限流策略")
# → FTS5 matches "飞书"+"streaming"+"token"+"限流" via jieba.cut_for_search
# → Top procedures injected into prompt
```

### Hooks-Driven Memory Pipeline

```python
class MyCustomHook(AgentHook):
    async def before_prompt_build(self, ctx):
        ctx.append_dynamic("<custom>...injected...</custom>")
    async def after_response(self, ctx, response):
        # Auto-extract facts after every agent reply
        ...

agent.hooks.register(MyCustomHook())
```

### Frozen / Per-Turn Prompt Architecture

```mermaid
graph LR
    subgraph Frozen["❄️ Frozen Prefix (cached, 90%+ hit)"]
        F[identity · tools · skills · L1 snapshot]
    end
    subgraph Suffix["🔄 Per-Turn Suffix"]
        S[runtime · working_memory · nudge]
    end
    subgraph Dynamic["🔍 Dynamic Zone"]
        D[facts · procedures with entry_id]
    end

    Frozen ~~~ Suffix ~~~ Dynamic

    style Frozen fill:#e3f2fd,stroke:#1565c0
    style Suffix fill:#fff3e0,stroke:#e65100
    style Dynamic fill:#e8f5e9,stroke:#2e7d32
```

### OpenAI-Compatible API

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"model":"pyclaw","messages":[{"role":"user","content":"hi"}],"stream":true}'
```

### Multi-Instance Production Deploy

```yaml
# docker-compose.yml
services:
  pyclaw:
    deploy: { replicas: 3 }       # 3 active-active workers
    environment:
      PYCLAW_AFFINITY_ENABLED: "true"
  redis:
    image: redis:7-alpine         # Shared state + affinity registry
  nginx:
    image: nginx:alpine           # ip_hash + reverse proxy
    volumes: [./deploy/nginx.conf:/etc/nginx/conf.d/default.conf]
    ports: ["80:80"]
```

**Two-layer stickiness for resilience**:
- **Layer 1 — Nginx `ip_hash`**: Routes same client IP to same worker (reduces forwarding overhead)
- **Layer 2 — Session Affinity Gateway**: Redis-backed `session_key → worker_id` mapping ensures the same session is always handled by the same worker, regardless of how Nginx (or Feishu cluster mode) dispatches messages. Cross-worker forwarding via Redis PubSub when needed; failover via TTL expiry + `force_claim` on PUBLISH-0.

**Local dev with reverse proxy** (single entry point at `localhost:9000` → 3 workers on `8000/8001/8002`):

```bash
make worker1     # terminal 1: PORT=8000
make worker2     # terminal 2: PORT=8001
make worker3     # terminal 3: PORT=8002
make nginx-start # reverse proxy on :9000
make affinity-status   # snapshot Redis state (anytime)
```

See [`make help`](./Makefile) for all dev shortcuts and [`reports/affinity-gateway-smoke-2026-05-15.md`](./reports/affinity-gateway-smoke-2026-05-15.md) for the full smoke test report.

---

## 📚 Deep Dives (WeChat Articles)

> 📖 **[完整文章合集 (Full WeChat Article Collection) →](https://mp.weixin.qq.com/mp/appmsgalbum?__biz=MzY5ODI5NzUwNA==&action=getalbum&album_id=4503553062812516353)**

| # | Title | Topic |
|---|-------|-------|
| A1 | [从 TypeScript 单体到存算分离](https://mp.weixin.qq.com/s/p4AlkEqj1hBN1MdVOjz9BQ) | Why rewrite OpenClaw — three principles |
| A2 | [从 6000 行包装到 645 行单循环](https://mp.weixin.qq.com/s/sGLHdPsMD1vj8CfUTd6PdQ) | Six-framework Agent Core comparison (Claude Code / OpenClaw / OpenCode / DeerFlow / GenericAgent / Hermes) |
| D0 | [AI Agent 记忆系统的四种流派](https://mp.weixin.qq.com/s/1ldmhldoAhq25w-Ov0WhgQ) | Memory schools: Karpathy / 火山 / Shopify / YC |
| D1 | [你的 AI Agent 为什么总是"失忆"？](https://mp.weixin.qq.com/s/f_hUmwMpTFEPqstC7fBOww) | The 4-layer memory architecture design |
| D2 | [给 AI Agent 的记忆系统通上电](https://mp.weixin.qq.com/s/T15stlOpvfF1Jd5sQJ4B_g) | Memory system end-to-end: tool design + hooks + APSW/jieba FTS5 fix |
| E1 | [给 Agent 加一个"心脏起搏器"：TaskManager 设计](https://mp.weixin.qq.com/s/1q67jEmQzvFJ8Dd6Tq_Ujg) | Async task lifecycle for agents |
| E11 | [Slash 命令系统：4 层分工驯服 21 个命令](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247483884&idx=1&sn=98ef67ae00eb9c9fedcf78b727e5ad2c&scene=21#wechat_redirect) | CommandRegistry + ProtocolOp + Hook 多层分工 |
| E12 | [Session Affinity Gateway: N worker 水平扩展](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247483904&idx=1&sn=e0ab6d023825f5ea48510bbda74e4ddc&scene=21#wechat_redirect) | Affinity 双层 stickiness + (N-1)/N forward |
| E17 | [权限系统：4 层 tier × per-user × per-MCP-server](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484004&idx=1&sn=afa215cd98ebaf7e5c94a34fa4e0b8d8&scene=21#wechat_redirect) | Tool approval system 四阶段演化 |
| E18 | [运行时沙箱：基于 Anthropic srt 的系统实现](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484020&idx=1&sn=65972af44e09dcd6b16577f0c08d111e&scene=21#wechat_redirect) | 8 条架构不变量 + SandboxPolicy Protocol 三件套 |
| E21 | [Sub-Agent 系统的 8 条架构不变量](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484029&idx=1&sn=40a0b8cadc3ae3c02be44a6a4b0575af&scene=21#wechat_redirect) | Markdown manifest → isolated executor 全景 |
| F13 | [stub-and-revert 测试方法论](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484041&idx=1&sn=4b5d9b8d0af38197bacd434f143d9743&scene=21#wechat_redirect) | unit + e2e 全绿不代表无错 |
| B1 | [四种 Agent 架构路径：OpenClaw / Hermes / OpenHuman / PyClaw](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484047&idx=1&sn=8b15ad35cd6d7465550d165901e084f1&scene=21#wechat_redirect) | 4-way 对比 + 5 个借鉴招式 + 反向校准 |

Series codes: **A** (project) · **B** (competitive) · **C** (context) · **D** (memory + evolution) · **E** (architecture + safety) · **F** (methodology)

---

## ⚙️ Configuration & Deployment

PyClaw is configured via a single `pyclaw.json` discovered in `./pyclaw.json`, `configs/pyclaw.json`, or `~/.openclaw/pyclaw.json`. Five common scenarios are documented in the configuration reference: local dev, single-instance production, multi-instance active-active, Feishu bot, memory + self-evolution.

**Setup & operations:**

- **[Configuration reference (EN)](./docs/en/configuration.md)** · **[配置参考 (中文)](./docs/zh/configuration.md)** — every Settings field, env-var override map, scenario-driven examples (5 scenarios)
- **[Deployment guide (EN)](./docs/en/deployment.md)** · **[部署指南 (中文)](./docs/zh/deployment.md)** — local dev, single Docker, 3-worker active-active with [`deploy/docker-compose.multi.yml`](./deploy/docker-compose.multi.yml), no-Docker `make worker[1-3]`
- **[Multi-user deployment (EN)](./docs/en/multi-user-deployment.md)** · **[多用户部署 (中文)](./docs/zh/multi-user-deployment.md)** — `UserProfile` schema, per-user default tier, role-based permissions (admin / member), `/admin user` slash commands
- **[`configs/pyclaw.example.json`](./configs/pyclaw.example.json)** — complete runnable template

**Security & integrations:**

- **[Permissions & tool approval (EN)](./docs/en/permissions.md)** · **[权限与工具审批 (中文)](./docs/zh/permissions.md)** — three permission tiers (`read-only` / `approval` / `yolo`), per-channel UX (Web modal vs Feishu CardKit), audit log schema
- **[Sandbox (EN)](./docs/en/sandbox.md)** · **[沙箱 (中文)](./docs/zh/sandbox.md)** — `@anthropic-ai/sandbox-runtime` (srt) integration: macOS Seatbelt / Linux bubblewrap+seccomp, `BashTool` and MCP subprocess isolation, 8-invariant manifest, `production_require_sandbox` flag
- **[MCP servers (EN)](./docs/en/mcp.md)** · **[MCP 服务器 (中文)](./docs/zh/mcp.md)** — Anthropic Model Context Protocol integration: stdio server config, `{env:VAR}` secrets, per-server `forced_tier` (de-escalation only), `/mcp list/restart/logs`, non-blocking startup, security warnings

---

## 🛠 CLI Tools

```bash
# Skill management
pyclaw-skill list                    # Discovered skills
pyclaw-skill search github           # Search ClawHub marketplace
pyclaw-skill install github          # Install from ClawHub
pyclaw-skill check                   # Eligibility check (bins/env/OS)

# SOP lifecycle (Curator)
pyclaw-skill curator list --auto     # Active auto-extracted SOPs
pyclaw-skill curator list --stale    # SOPs unused for 30+ days
pyclaw-skill curator list --archived # Archived SOPs (with reason)
pyclaw-skill curator restore <id>    # Restore an archived SOP
pyclaw-skill curator graduate --preview  # Preview graduation candidates
pyclaw-skill curator graduate            # Execute graduation
pyclaw-skill curator graduate --id <id>  # Force-graduate specific SOP

# Live memory inspection
.venv/bin/python scripts/verify_memory_live.py   # Real-time L1/L2/L3/L4 watcher
```

---

## 🧪 Testing

```bash
# Unit + integration (no external deps)
.venv/bin/pytest tests/ --ignore=tests/e2e

# With real Redis
PYCLAW_TEST_REDIS_HOST=localhost .venv/bin/pytest tests/integration/

# Real-LLM E2E
PYCLAW_LLM_API_KEY=sk-... .venv/bin/pytest tests/e2e/
```

**2643 unit/integration tests** · 10 real-LLM E2E tests · ~14K LOC across ~115 source files (as of 2026-05-21).

---

## 📁 Project Structure

```
src/pyclaw/
├── core/                     # Compute layer (stateless)
│   ├── agent/
│   │   ├── runner.py         # Single ~1100-line agent loop
│   │   ├── system_prompt.py  # Frozen + per-turn builders
│   │   ├── tools/            # bash, read, write, edit, grep, glob, web_fetch, memorize, forget, update_working_memory, skill_view (+ fetch_mcp_resource opt-in)
│   │   ├── hooks/            # WorkingMemoryHook, MemoryNudgeHook, SopTrackerHook
│   │   ├── compaction/       # 5-file subsystem (planning, dedup, hardening, checkpoint, reasons)
│   │   └── factory.py        # Auto-wires memory tools + hooks
│   ├── context_engine.py     # Bootstrap + memory search + assemble
│   ├── curator.py            # Background SOP lifecycle (scan → stale → archive)
│   ├── sop_extraction.py     # LLM-based SOP extraction from sessions
│   ├── memory_archive.py     # Background L4 archival on /new
│   └── hooks.py              # AgentHook / ToolApprovalHook / SkillProvider Protocols
├── storage/
│   ├── memory/               # 4-Layer memory (composite, sqlite, redis_index, jieba_tokenizer, embedding)
│   ├── session/              # Redis + InMemory session stores
│   ├── workspace/            # File + Redis workspace stores
│   └── lock/                 # Redis distributed lock (SET NX PX + Lua CAS)
├── channels/
│   ├── feishu/               # WS receiver, CardKit streaming, slash commands
│   ├── web/                  # WebSocket + REST + OpenAI SSE + React SPA + admin
│   └── session_router.py     # SessionKey → SessionId routing
├── skills/                   # Skill Hub (parser, discovery, eligibility, prompt, clawhub_client, installer)
├── infra/
│   ├── task_manager.py       # Centralized async lifecycle (spawn/cancel/drain)
│   ├── settings.py           # MemorySettings, EmbeddingSettings, PromptBudgetConfig
│   └── redis_client.py
├── cli/skills.py             # pyclaw-skill CLI
└── app.py                    # FastAPI entry + lifespan
```

---

## 🛡 Security & Isolation

PyClaw's current isolation model is **single-tenant or trusted-team** — session data, Redis keys, Feishu workspaces, and memory stores are isolated per user, but there is no tenancy boundary between teams sharing one deployment. Suitable for: a team running its own instance, or trusted internal users on a shared instance. Web channel is for trusted users (Tool Approval Hook gates dangerous operations). Multi-tenant SaaS deployment requires the upgrade path documented below.

See [D26: User Isolation Model](./docs/en/architecture-decisions.md#d26-user-isolation-model--personal-assistant-not-multi-tenant-saas) for full isolation boundaries and multi-tenant upgrade path.

---

## 📖 Documentation

**Getting started & operations**

- [Configuration reference](./docs/en/configuration.md) — every Settings field, scenario-driven
- [Deployment guide](./docs/en/deployment.md) — local dev / single Docker / multi-instance active-active

**Architecture & design**

- [Architecture Decisions (D1–D26)](./docs/en/architecture-decisions.md) — all design choices and rationale
- [Session System Design](./docs/en/session-design.md) — SessionKey/SessionId, commands, idle reset
- [Context Engine](./docs/en/context-engine.md) — assemble/ingest/compact Protocol
- [Compaction Guide](./docs/en/compaction-guide.md) — multi-stage context summarization
- [Timeouts & Abort](./docs/en/timeouts-and-abort.md) — run/idle/tool timeout design
- [Builtin Tools](./docs/en/builtin-tools.md) — 11 builtin tools, Tier 2 web_fetch / grep / glob, sandbox-bypass contract
- [Skill Hub Compatibility](./docs/en/skill-hub-compatibility.md) — ClawHub integration + 7-layer cross-ecosystem discovery

Chinese docs: [docs/zh/](./docs/zh/)

---

## 🗺 Roadmap

### Recently shipped (Sprint 6 / 7 / 8)

- ✅ **Tool Output Compressor (OH-1)** — 4-strategy rule pipeline before LLM history; ~30-50% input-token savings on bash-heavy sessions (Sprint 6, shipped 2026-05-20)
- ✅ **Frozen Prefix Byte-Stability Invariant (OH-2)** — 14 tests prove the "90%+ prompt cache hit" claim is preserved across turns / sections / dict ordering / budget truncation (Sprint 6, shipped 2026-05-20)
- ✅ **Sub-Agent omit toggles (OH-3)** — `omit_memory_context` / `omit_skills_catalog` / `omit_working_memory` for token-economy specialization (Sprint 6, shipped 2026-05-20)
- ✅ **Skill Graduation v2 (Follow-up B)** — auto_generated SKILL.md atomically replaceable when SOP improves; old version backed up to `skill_history/<timestamp>` (Sprint 7, shipped 2026-05-20)
- ✅ **S3 Security Triplet** — env deny-floor expanded (`DATABASE_URL`/`REDIS_URL`/`DOCKER_HOST`/`VAULT_TOKEN`/`VAULT_ADDR`) + srt version check (`< 1.0.0` warns; `production_require_sandbox=true` fail-closed) + Settings `_comment_*` field strip (Sprint 7, shipped 2026-05-20)
- ✅ **WebSocket Auth-Failure Loop Fix** — close codes 4001/4002/4003 trigger `logout()` + redirect-to-login instead of infinite reconnect storm (Sprint 6.1, shipped 2026-05-20)
- ✅ **Smart Approval (TA1, `bash_approval_mode`)** — read-command whitelist auto-approves common safe commands; eliminates approval fatigue without weakening sandbox (Sprint 8, shipped 2026-05-20)
- ✅ **S3-* Deferred Cleanup (8 fixes + advisory + 3 closed-non-issues)** — A13 srt runtime fallback / A7 zero-admin / F8 forward-compat / F4 source-grep→behavioral / F2 Windows path / F5 inspect.signature / F7 fixture / B1B2 / E4 / F3+A14 advisory; A8/A11/A12 verified non-issues (Sprint 9, shipped 2026-05-21)

### Earlier (Sprint 1–5)

- ✅ Memory Store — 4-layer SQLite-vec + FTS5 + jieba
- ✅ Web Channel — multiplexed WebSocket, OpenAI-compat SSE, React SPA
- ✅ Skill Hub — ClawHub SKILL.md parsing, progressive disclosure
- ✅ TaskManager — centralized async task lifecycle
- ✅ Self-Evolution — SOP extraction + Curator lifecycle + ForgetTool
- ✅ **Session Affinity Gateway** — Active-active multi-worker via Redis affinity + PubSub forwarding (smoke-verified 2026-05-14)
- ✅ **Web UI MVP** — Linear/Cursor visual refactor: Zustand state + virtualized message list + inline execution trace + Shiki code highlighting + multimodal (image paste/drop) + ⌘K command palette + global shortcuts + session CRUD (shipped 2026-05-15)
- ✅ **MCP Client** — Anthropic Model Context Protocol integration: stdio servers, dual-name adapter pattern, per-server `forced_tier` (de-escalation only), `/mcp list/restart/logs`, non-blocking startup, `/health` advisory `mcp` field, secret redaction in logs (Sprint 2)
- ✅ **User Isolation + srt Sandbox** — Per-user tier profile + role-based permissions + `@anthropic-ai/sandbox-runtime` (macOS Seatbelt / Linux bubblewrap+seccomp), 11 architecture invariants (Sprint 3, shipped 2026-05-16)
- ✅ **Builtin Tier 2 Tools** — In-process `web_fetch` / `grep` / `glob` (sandbox-friendly, work under `tier=read-only`), optional `fetch_mcp_resource` (default-off), plus `.claude/skills/` cross-ecosystem 7-source discovery (Sprint 4', shipped 2026-05-18)
- ✅ **Skill Graduation** — High-frequency SOPs auto-graduate to SKILL.md (Sprint 4c, shipped 2026-05-07; v2 with version evolution shipped 2026-05-20)
- ✅ **Sub-Agent System (A')** — Specialized agent personas (Markdown + YAML frontmatter), 5-layer discovery, depth-1 enforcement, parent-tier inheritance, `/agents` slash command, license-clean MIT distribution (Sprint 5, shipped 2026-05-18)

### In research (active)

- ✅ **Multi-Agent Delegate V1.5 Phase 1** shipped 2026-05-22 — parallel fan-out + audit batch_id + fail-soft + reducer (4 strategies) + supervisor advisory + max_parallel rate limit. 8 V1 invariants preserved under fan-out. Ship report: `reports/multi-agent-delegate-v15-phase1-ship-2026-05-22.md`.
- 🔬 **Multi-Agent Delegate V1.5 Phase 2/3** — awaiting triggers: Phase 2 (streaming sub-agent output) trigger = user feedback "can't see sub-agent progress"; Phase 3 (cross-agent handoff) trigger = ≥3 user requests for "do work then hand off to reviewer" pattern. **Explicitly NOT** building LangGraph-style DAG runtime or Hermes-style RPC mesh. Detailed framework comparison (Hermes / LangGraph / CrewAI / AutoGen / Swarm) in [WeChat article on four Agent paths](https://mp.weixin.qq.com/s?__biz=MzY5ODI5NzUwNA==&mid=2247484047&idx=1&sn=8b15ad35cd6d7465550d165901e084f1&scene=21#wechat_redirect).

### Planned / future

- 🔲 **Dreaming Engine** — Light/Deep/REM memory consolidation (extract → cluster → graph)
- 🔲 **PostgreSQL + pgvector** — production-grade memory backend (multi-pod K8s deployment)
- 🔲 **`pyclaw migrate-from-openclaw`** — direct migration tool for OpenClaw users (parallel to Hermes's `hermes claw migrate`); restores OpenClaw → PyClaw upgrade path
- 🔲 **Plugin Platform (B)** — Unified extension protocol across 5 registries; **V2+ backlog**, triggered by ≥3 third-party plugin requests OR PyClaw user count ≥ 10k (per strategic roadmap: "marketplace infrastructure < 10k users is premature")

> The list above is a high-level mirror. Detailed sprint status, dependency graphs, ship reports, and active proposals are tracked privately by the maintainers — externally visible architectural changes are documented in pull requests and WeChat articles ([WeChat collection](https://mp.weixin.qq.com/mp/appmsgalbum?__biz=MzY5ODI5NzUwNA==&action=getalbum&album_id=4503553062812516353)).

---

## 🤝 Relationship to OpenClaw

PyClaw is inspired by [OpenClaw](https://github.com/openclaw/openclaw) and designed to be compatible with its skill ecosystem. PyClaw is an **independent Python reimplementation**, not a fork. It inherits the domain model (sessions, channels, skills) but redesigns the architecture with **memory as a first-class citizen**.

---

## 🧩 Pairs With: KnowMe (sibling project, pre-release)

PyClaw and **KnowMe / 知我** are sibling projects by the same author. Both follow the "pinyin + technical word" naming pattern. They solve **complementary halves of the agent-memory story**:

- **PyClaw** — the **agent runtime** (this repo): multi-channel (Feishu / Web), 4-layer L1-L4 memory, sub-agent system, sandbox, MCP client.
- **KnowMe** — the **MCP-native local-first knowledge vault**: SQLite + jieba FTS5, Markdown, Obsidian-compatible, exposes 5 read-only MCP tools.

> **Note**: KnowMe is currently a **private repository** (pre-release). Public launch is planned around v1 ship (~2026-07). When public, this section will link to the repo. Until then, treat KnowMe as architectural context for PyClaw's MCP-extension design.

**How they will compose** (once KnowMe is public + linked into PyClaw's `pyclaw.json`):

```
PyClaw agent  ──MCP query──▶  KnowMe vault          (today, read-only,
                                                     internal smoke verified)
            ◀──MCP write──   KnowMe                  (planned, KnowMe v1.5+)
            ─memorize─▶ PyClaw L4 in KnowMe vault    (planned)
```

PyClaw already supports KnowMe as an MCP server today — the wiring lives in `configs/pyclaw.json` under `mcp.servers.knowme` (see [`configs/pyclaw.example.json`](./configs/pyclaw.example.json) for the schema), but is **commented out / disabled by default** until KnowMe goes public. Internal smoke (2026-05-18): `list_pages` returns indexed wiki pages, `search "pyclaw"` returns jieba-tokenized full-text hits.

**Boundary contract** (because both projects ship independently):

- PyClaw's MCP client treats KnowMe as a **versioned external dependency** — any breaking change in KnowMe's tool schema must be announced before the breaking commit, with a documented changelog in the KnowMe repo (visible once KnowMe goes public).
- The reverse direction (PyClaw exposing itself **as** an MCP server, so KnowMe's future agent panel can call PyClaw) is a planned PyClaw OpenSpec change — tracked internally as `pyclaw-mcp-server-package`, not yet started.

**Why this exists at all**: the KB capability was originally Sprint 4 in PyClaw's roadmap; on 2026-05-18 it was reassigned to KnowMe so that PyClaw stays focused on the agent loop while KnowMe owns the vault. MCP is the protocol between them.

---

## 📡 Follow Us

**WeChat Official Account: Time留痕** — Deep dives on PyClaw development, AI Agent architecture, memory systems, and context engineering.

<div align="center">

<img src="./docs/assets/Time留痕.jpg" width="180" alt="WeChat: Time留痕" />

📚 **[完整文章合集 →](https://mp.weixin.qq.com/mp/appmsgalbum?__biz=MzY5ODI5NzUwNA==&action=getalbum&album_id=4503553062812516353)**

</div>

---

## 🤝 Contributing

PRs welcome. The `openspec/` directory tracks all architectural changes — read the active proposals before opening big PRs. Small PRs (typo fixes, bug fixes) are always appreciated.

---

## 📜 License

[MIT License](./LICENSE) — free to use, modify, and distribute, including commercial use.

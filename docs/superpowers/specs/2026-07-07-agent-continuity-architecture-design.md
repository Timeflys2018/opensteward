# 长时智能体状态与连续性平台架构方案报告

> **长时智能体状态与连续性平台 / Long-Running Agent State & Continuity Platform**。命名取自业界术语 `long-running agents`（Anthropic，强调跨会话长期运行）与 `state & continuity`（强调状态与连续性）。它面向 OpenCode、Hermes、PyClaw 与未来自研 harness，提供 session、记忆、知识、skills 一体化架构蓝图。

## 1. 执行摘要

本方案建议建设一个跨 harness 的 **长时智能体状态与连续性平台**：把原本散落在 OpenCode、Hermes、PyClaw、未来自研 harness 内部的 session、memory、knowledge、skills 抽象为统一控制面，并由治理面统一兜底安全（Session / Memory / Knowledge / Skill / Governance 五个控制面，详见第 4 节）。

命名说明：业界暂无统一术语，本文取 **长时智能体状态与连续性平台 / Long-Running Agent State & Continuity Platform**。理由：

- **long-running**：对应 Anthropic 的 `long-running agents`，强调跨会话、跨天/周的长期运行（有出处，非直译）。
- **state & continuity**：对应社区常用的 `state & continuity`，强调状态资产与跨入口连续性。
- 组合后既覆盖时间维度（长时运行），又覆盖能力维度（状态 + 连续性），比泛化的 “平台” 更精确。

下文出现 “本平台 / 平台” 均指该平台。

推荐路线是 **中心化平台为目标架构，PyClaw 为 reference harness kernel**：

- 中心化平台提供跨 harness 的连续性能力：会话身份、执行轨迹、长期记忆、知识检索、技能发现与技能演进。
- 各 harness 只保留本地交互、模型调用、工具执行、权限弹窗、上下文装配 adapter。
- PyClaw 作为第一版参考实现，复用现有 `SessionKey/SessionId` 分离、Redis session routing、L1-L4 记忆、ContextEngine、Skill Hub、Sub-Agent、Session Affinity Gateway、自我进化与 Skill Graduation 能力。
- 长期目标不是再做一个单点 agent，而是建设一套 **跨入口、跨工作流、跨时间尺度的长时智能体状态与连续性基础设施**。

## 2. 背景与设计目标

现有 harness 普遍把 session、memory、knowledge、skill 做在自身进程或本地目录里。这对单个工具足够，但当用户同时使用 OpenCode、Hermes、PyClaw、飞书机器人、Web console、未来自研 harness 时，会出现四类断裂：

1. **Session 断裂**：不同 harness 不知道同一个任务链、同一个 workspace、同一个用户意图。
2. **记忆断裂**：事实、偏好、项目约定、历史决策无法跨入口复用。
3. **知识断裂**：文档、git 仓库、wiki、RAG、LLM Wiki、graph、MCP provider 各自为政。
4. **Skill 断裂**：同一类工作流在不同 harness 中重复学习、重复写 prompt、重复出错。

本方案的目标：

- 为多 harness 提供统一 session identity、lineage、history、permission snapshot 与 replay/export 能力。
- 把短期 working memory、长期 declarative memory、procedural skill、external knowledge 分开建模。
- 让知识 provider 通过协议接入，而不是把 RAG 逻辑写死在 harness 内。
- 让 skill 可以被创建、发现、路由、评测、版本化、归档，并能在不同 harness 中复用。
- 以 PyClaw 现有架构为自研 harness 蓝图，逐步沉淀为可独立演进的 harness kernel。

## 3. 推荐路线

### 3.1 备选路线

| 路线 | 做法 | 优点 | 风险 |
|---|---|---|---|
| Harness 内嵌增强 | 分别给 OpenCode、Hermes、PyClaw 加 adapter 与本地存储 | 启动快、侵入小 | 长期重复建设，数据模型碎片化 |
| 中心化长时状态与连续性平台 | 建云端 session/memory/knowledge/skill 中台，各 harness 接轻量 adapter | 跨入口一致，长期复利最大 | 初期协议和治理设计要求高 |
| PyClaw-first Harness Kernel | 以 PyClaw 为自研 harness 内核，先完成本项目闭环，再向外接入 | 工程可控，已有代码基础 | 生态兼容慢，容易变成 PyClaw-only |

### 3.2 推荐路线

采用 **中心化平台为目标架构，PyClaw-first 为落地路径**。

原因：

- 用户草图已经明确区分 harness 框架层与中心化云端存储层。
- PyClaw 已具备 session、memory、skill、gateway、subagent、MCP 的工程原型，适合作为 reference implementation。
- OpenCode/Hermes 等外部 harness 不应被重写，而应通过 adapter 接入统一协议。
- 中心化平台可以把未来自研 harness 的能力沉淀为公共基础设施，而不是一个孤立产品。

## 4. 总体架构

```mermaid
flowchart LR
    subgraph Surface["入口层 Surfaces"]
        direction TB
        OC["OpenCode CLI"]
        HM["Hermes"]
        PC["PyClaw\nWeb / Feishu"]
        SH["自研 Harness"]
    end

    subgraph Adapter["适配层 Harness Adapters"]
        direction TB
        OA["OpenCode Adapter"]
        HA["Hermes Adapter"]
        PA["PyClaw Adapter"]
        SA["Self Harness Adapter"]
    end

    subgraph Control["长时状态与连续性平台 Control Planes"]
        direction TB
        SP["Session Plane\n身份 / lineage / event"]
        MP["Memory Plane\n事实 / 流程 / 经历"]
        KP["Knowledge Plane\n文档 / 代码 / provider"]
        SKP["Skill Plane\n发现 / 路由 / 演进"]
        GP["Governance Plane\n权限 / 审批 / 审计"]
    end

    subgraph Data["数据层 Storage & Index"]
        direction TB
        EventLog[("Event Log")]
        SessionDB[("Session Graph")]
        MemoryDB[("Memory Store")]
        KnowledgeIndex[("Knowledge Index")]
        SkillRegistry[("Skill Registry")]
        ObjectStore[("Artifacts")]
    end

    OC --> OA
    HM --> HA
    PC --> PA
    SH --> SA

    OA --> SP
    HA --> SP
    PA --> SP
    SA --> SP

    SP --> EventLog
    SP --> SessionDB
    MP --> MemoryDB
    KP --> KnowledgeIndex
    KP --> ObjectStore
    SKP --> SkillRegistry
    GP --> EventLog

    MP -.检索上下文.-> KP
    KP -.沉淀事实.-> MP
    MP -.高频流程.-> SKP
    SKP -.执行反馈.-> MP
```

核心原则：

- **Harness 负责交互与执行，平台负责连续性与治理。**
- **Session 是 durable execution unit，不只是聊天历史。**
- **Memory、Knowledge、Skill 分层，禁止互相污染。**
- **Provider 通过协议接入，平台不绑定单一知识库或向量库。**
- **所有重要状态都可审计、可导出、可回滚。**

## 5. Session Plane

### 5.1 双层 session 模型

Session 分为两层：

- **Harness Local Session**：各 harness 自己的本地运行上下文，例如 OpenCode session、Hermes local session、PyClaw `sessionId`。
- **Cloud Canonical Session**：平台统一的 canonical session，用于跨 harness lineage、审计、检索、恢复、handoff。

```mermaid
flowchart TB
    subgraph Harness["Harness Layer · 本地"]
        direction LR
        HK["harness_session_key\n稳定路由地址"] ~~~ HI["harness_session_id\n本地存储容器"] ~~~ HE["local events\nuser / assistant / tool"]
    end

    subgraph Cloud["Cloud Canonical Session · 平台"]
        direction TB

        subgraph Identity["① 身份与谱系"]
            direction LR
            CK["canonical_session_key\ntenant / workspace / actor / surface"] ~~~ CI["canonical_session_id\n跨 harness 执行单元"] ~~~ LG["lineage graph\nparent / child / branch"]
        end

        subgraph Store["② 持久化底座"]
            direction LR
            EL["append-only\nevent log"] ~~~ SN["snapshot / summary\n可检索摘要"] ~~~ PS["permission / model\nsnapshot"]
        end

        subgraph Svc["③ 连续性能力服务"]
            direction LR
            Audit["审计\n谁在何时做了什么"] ~~~ Search["检索\n跨 session 全文 / 语义"] ~~~ Resume["恢复\nresume / fork / replay"] ~~~ Handoff["交接\ncross-harness handoff"]
        end

        Identity ==> Store ==> Svc
    end

    Harness ==>|"路由/容器映射 · 事件上报"| Identity

    classDef h fill:#1c2233,stroke:#818cf8,color:#e0e7ff,stroke-width:1px;
    classDef id fill:#0f2233,stroke:#38bdf8,color:#dbeafe,stroke-width:1px;
    classDef st fill:#12332a,stroke:#22c55e,color:#d7f5e6,stroke-width:1px;
    classDef sv fill:#2a1533,stroke:#a855f7,color:#f0d9ff,stroke-width:1px;
    class HK,HI,HE h;
    class CK,CI,LG id;
    class EL,SN,PS st;
    class Audit,Search,Resume,Handoff sv;
```

映射关系：harness 本地的 `session_key`→`canonical_session_key`（路由映射）、`session_id`→`canonical_session_id`（容器映射）、`local events`→`event log`（事件上报）。云端 Cloud Canonical Session 三组自上而下递进：**① 身份与谱系**（canonical key/id + lineage graph）→ **② 持久化底座**（append-only event log + 可检索摘要 + 权限/模型 snapshot）→ **③ 连续性能力服务**（审计、跨 session 检索、恢复/replay、跨 harness 交接）。

PyClaw 当前 `SessionKey/SessionId` 分离可以直接成为 reference：

- `SessionKey` 代表稳定路由地址。
- `SessionId` 代表可轮换的存储容器。
- `/new` 只轮换 `SessionId`，不破坏 `SessionKey`。
- cloud 层在此基础上增加 tenant、workspace、harness、surface、permission snapshot、lineage graph。

### 5.2 Canonical Session Schema

三类 ID 的关系如下：

- `canonical_session_key` 是云端稳定路由键，回答“这个用户/团队/项目/入口的连续工作流应该归到哪条主线”。它类似 PyClaw 的 `SessionKey`，通常不随 `/new`、compact、handoff 改变。
- `canonical_session_id` 是云端一次具体执行单元，回答“当前这段可审计、可恢复、可归档的执行历史是哪一个节点”。它类似 PyClaw 的 `SessionId`，可以在 `/new`、fork、handoff、resume 时生成新节点，并通过 `parent_session_id` 连接成 lineage graph。
- `harness_session_id` 是某个 harness 本地自己的 session id，回答“OpenCode/Hermes/PyClaw 在本地把这段对话叫做什么”。它不要求全局唯一，只通过 `(harness, harness_session_id)` 映射到某个 `canonical_session_id`。

关系可以理解为：

```text
canonical_session_key  1 ── N  canonical_session_id  1 ── N  harness_session_id
稳定主线                    具体执行节点                    本地镜像/入口别名
```

示例：同一个项目的“发布故障排查”是一个 `canonical_session_key`；用户在 PyClaw 飞书里开了一轮排查、随后在 OpenCode 里继续修代码、再让 Hermes 生成 skill，可以形成三个 `canonical_session_id` 节点，分别挂接各自的 `harness_session_id`，但 lineage 上仍属于同一条任务主线。

建议核心字段：

| 字段 | 说明 |
|---|---|
| `canonical_session_id` | 全局唯一执行单元 ID |
| `canonical_session_key` | 稳定路由键，绑定 tenant/workspace/actor/surface |
| `harness` | `opencode` / `hermes` / `pyclaw` / `self_harness` |
| `harness_session_id` | harness 本地 session id |
| `workspace_id` | 项目或团队空间 |
| `actor_id` | 用户、agent、subagent 或 automation |
| `parent_session_id` | lineage 父节点 |
| `branch_reason` | `/new`、handoff、compact、resume、fork 等 |
| `permission_snapshot` | 当前权限、审批模式、sandbox、tool tier |
| `model_snapshot` | provider、model、token、cost 信息 |
| `summary` | 可检索摘要 |
| `status` | active、archived、compacted、deleted、failed |

### 5.3 Event Log

所有 harness 都写入 append-only event log：

- `user_message`
- `assistant_message`
- `tool_call_start`
- `tool_call_result`
- `tool_approval_requested`
- `tool_approval_decided`
- `memory_write`
- `knowledge_retrieval`
- `skill_selected`
- `skill_created`
- `handoff_requested`
- `session_rotated`
- `compaction_created`

事件日志承担四个用途：恢复、审计、训练数据治理、跨 harness replay。

## 6. Memory Plane

### 6.1 记忆分层（含知识 / skill 的上下关系）

下图把记忆放在中间，明确它与上层知识、下层 skill 的关系。记忆本身分级为 L0-L4（其中 L1-L4 可映射 PyClaw 现有实现），高频稳定的 L3 流程最终毕业到 skill 层：

```mermaid
flowchart LR
    subgraph Stack["上中下三层"]
        direction TB

        K["① 知识层 · 外部可引用\n文档 / 代码 / Wiki / Graph / MCP"]

        subgraph MLayer["② 记忆层 · 分级（L0-L4）"]
            direction LR
            L0["L0 Turn Context\n当前消息 / 工具结果"] ~~~ L1["L1 Working Memory\n任务状态 / scratchpad"] ~~~ L2["L2 Declarative\n事实 / 偏好 / 约定"] ~~~ L3["L3 Procedural\nSOP / workflow 候选"] ~~~ L4["L4 Episodic\n会话经历 / 语义检索"]
        end

        S["③ Skill 层 · 能力沉淀\nL5 Skill Registry：评测 / 版本 / 复用"]

        K <==>|"↓ 检索提炼　↑ 生成知识缺口"| MLayer
        MLayer <==>|"↓ 高频毕业　↑ 执行反馈回写"| S
        K -."资料直引 (RAG / 引用)".-> S
    end

    classDef kn fill:#2a1533,stroke:#a855f7,color:#f0d9ff,stroke-width:1px;
    classDef vol fill:#3a2412,stroke:#f59e0b,color:#fbe7c6,stroke-width:1px;
    classDef dur fill:#12332a,stroke:#22c55e,color:#d7f5e6,stroke-width:1px;
    classDef cap fill:#152a3f,stroke:#3b82f6,color:#dbeafe,stroke-width:1px;
    classDef band fill:none,stroke:#94a3b8,stroke-width:2px,stroke-dasharray:6 4,color:#e5e7eb;
    class K kn;
    class L0,L1 vol;
    class L2,L3,L4 dur;
    class S cap;
    class MLayer band;
```

图例：上层知识层、中层记忆分级（L0-L4）、下层 skill 层。连线是**双向流动**：
- 知识 ⇅ 记忆：向下是检索提炼（知识喂给记忆），向上是复盘生成知识缺口 / 触发索引重建。
- 记忆 ⇅ skill：向下是高频毕业（记忆沉淀为技能），向上是技能执行反馈 / 命中回写记忆。
- 知识 ⇢ skill（虚线）：技能执行时可直接引用资料（RAG / 引用），不经过长期记忆。

橙色为 session 内易失记忆，绿色为跨 session 持久记忆。

关键边界：

- **Working Memory** 只记录当前任务状态，不进入长期知识。
- **Declarative Memory** 只记录小而稳定的事实，不存大段文档和流程。
- **Procedural Memory** 存可复用流程，但未必已达到 skill 质量。
- **Skill Registry** 存经过质量门禁的可执行方法论。
- **Knowledge Plane** 存外部文档、代码、wiki、graph，不直接塞进 memory。

记忆与知识不是上下级关系，而是 **双向桥接关系**：

- 查询时，Knowledge Provider 给当前 turn 提供可引用片段，Memory 给当前 turn 提供已内化的事实、偏好、流程。
- 沉淀时，知识片段经过执行验证后可以提炼为 L2 事实或 L3 流程候选，但原始文档仍留在 Knowledge Plane。
- 复盘时，L4 会话经历可以反向生成知识缺口：缺少哪份 runbook、哪个 API 文档过期、哪个 provider 应该重新索引。
- 毕业时，L3 流程如果稳定高频，应进入 Skill Plane；如果只是资料引用，应保留在 Knowledge Plane。

### 6.2 写入原则

| 场景 | 写入目标 | 门禁 |
|---|---|---|
| 当前任务状态 | L1 | session scoped，TTL，用户可覆盖 |
| 用户偏好、项目事实 | L2 | 明确表达或多次验证 |
| 成功工作流 | L3 | 有执行证据，有适用条件 |
| 完整历史会话 | L4 | session 结束或 `/new` 后归档 |
| 高频稳定流程 | Skill Registry | 评测、review、版本化、rollback |

### 6.3 读取原则

Context assembly 应明确分层，而不是把所有东西拼成一段 prompt：

```mermaid
flowchart LR
    Query["user query"] --> Retrieve["retrieval planner"]
    Retrieve --> WM["working memory snapshot"]
    Retrieve --> Facts["top facts (L2)"]
    Retrieve --> Procedures["top procedures (L3)"]
    Retrieve --> Episodes["episode snippets (L4)"]
    Retrieve --> Knowledge["knowledge snippets\n(provider 检索)"]
    Retrieve --> Skills["skill summaries"]
    WM --> Prompt["Context Assembly Contract"]
    Facts --> Prompt
    Procedures --> Prompt
    Episodes --> Prompt
    Knowledge --> Prompt
    Skills --> Prompt
```

建议定义统一 `Context Assembly Contract`：

1. stable identity / harness rules
2. permission and sandbox snapshot
3. project/workspace context
4. working memory
5. retrieved declarative memory
6. retrieved procedural memory
7. retrieved knowledge snippets
8. available skill summaries
9. volatile per-turn overlays

这与 PyClaw 的 Frozen Prefix、Per-Turn Suffix、Dynamic Zone 思路一致，也适合 prompt cache。

## 7. Knowledge Plane

### 7.1 三层架构

用户草图中的知识三层可以规范为：上层是知识管理中心，中层是统一知识接口协议，下层是面向不同知识形态和技术路线的 Provider 能力适配器。

```mermaid
flowchart TB
    subgraph Center["① Knowledge Management Center · 知识管理中枢"]
        direction LR
        Catalog["Catalog\n知识源目录"] ~~~ Scope["ACL\n租户 / 项目 / 用户"] ~~~ Policy["Index Policy\n索引 / 刷新"] ~~~ Quality["Quality\n评测 / 置信度"] ~~~ Life["Lifecycle\n去重 / 合并 / 归档"]
    end

    subgraph Protocol["② Protocol 层 · 统一知识接口"]
        direction LR
        Search["search\n统一检索"] ~~~ Fetch["fetch\n资源读取"] ~~~ Cite["cite\n引用溯源"] ~~~ Watch["watch\n变更监听"] ~~~ Ingest["ingest\n接入索引"]
    end

    subgraph Providers["③ Provider 层 · 知识能力适配器"]
        direction LR
        WikiProvider["WikiProvider\n文档 / Obsidian"] ~~~ GitProvider["GitProvider\n代码 / diff"] ~~~ RAGProvider["RAGProvider\n向量 / hybrid"] ~~~ LLMWikiProvider["LLMWikiProvider\n模型生成页"] ~~~ GraphProvider["GraphProvider\n实体 / 关系"] ~~~ MCPProvider["MCPProvider\nKnowMe / 外部工具"]
    end

    Center ==>|下发策略 / 权限过滤 ⇅ 统计 / 质量信号| Protocol
    Protocol ==>|调用适配器 / 索引 ⇅ 结果 / citation / health| Providers

    classDef proto fill:#17202a,stroke:#3b82f6,color:#e5edf7,stroke-width:1px;
    classDef prov fill:#152736,stroke:#38bdf8,color:#e5edf7,stroke-width:1px;
    classDef mgmt fill:#1f2937,stroke:#22c55e,color:#f3f4f6,stroke-width:1px;
    class Search,Fetch,Cite,Watch,Ingest proto;
    class WikiProvider,GitProvider,RAGProvider,LLMWikiProvider,GraphProvider,MCPProvider prov;
    class Catalog,Scope,Policy,Quality,Life mgmt;
```

这里的 Provider 不是简单“数据来源”，而是 **知识能力适配器**：它把某类知识形态或技术实现包装成统一协议。例如 WikiProvider 管文档/wiki，GitProvider 管代码仓库和 diff，RAGProvider 管向量检索与混合检索，LLMWikiProvider 管由模型生成和维护的知识页，MCPProvider 管 KnowMe 等外部工具型知识服务。

### 7.2 Knowledge 与 Memory 的边界

| 类型 | 放在哪里 | 原因 |
|---|---|---|
| 项目 README、设计文档、API 文档 | Knowledge | 大体量、需要引用、会更新 |
| 用户偏好、项目事实 | Memory L2 | 小体量、常用、无需引用原文 |
| 一次 debugging 的完整 transcript | Memory L4 / Session Archive | 属于经历，可摘要检索 |
| 如何执行 release 的步骤 | Memory L3 -> Skill | 是程序性经验 |
| 第三方库当前 API | Knowledge Provider | 应可刷新、可溯源 |

### 7.3 Provider Protocol

建议最小协议：

```text
Provider.register(source_config) -> provider_id
Provider.search(query, scope, filters, limit) -> SearchResult[]
Provider.fetch(resource_id, version?) -> Resource
Provider.ingest(source_id, mode) -> IngestJob
Provider.watch(source_id) -> ChangeEvent[]
Provider.health() -> HealthStatus
```

搜索结果必须包含：

- `resource_id`
- `snippet_id`
- `source_type`
- `title`
- `uri`
- `version` 或 commit hash
- `score`
- `permission_scope`
- `citation_payload`

## 8. Skill Plane

### 8.1 Skill 三层

```mermaid
flowchart TB
    Creator["Skill Creator\n从成功会话、SOP、文档生成"]
    Finder["Skill Finder\n发现、索引、资格检查、渐进披露"]
    Router["Skill Router\n按任务意图、权限、环境路由"]

    Registry[("Skill Registry\nversion / provenance / usage")]
    Eval["Skill Evaluator\n安全、质量、回归、适用范围"]
    Runtime["Harness Runtime\nOpenCode / Hermes / PyClaw"]

    Creator --> Eval --> Registry
    Registry --> Finder --> Router --> Runtime
    Runtime --> Creator
```

### 8.2 Skill 生命周期

```mermaid
stateDiagram-v2
    [*] --> Candidate
    Candidate --> Draft: extracted from session/SOP/doc
    Draft --> Review: passes static checks
    Review --> Published: approved or auto-policy passed
    Published --> Routed: selected by harness
    Routed --> Measured: usage telemetry
    Measured --> Updated: improved version
    Measured --> Deprecated: stale or unsafe
    Deprecated --> Archived
    Updated --> Review
    Archived --> [*]
```

### 8.3 Skill Schema

建议兼容 `SKILL.md`，但在平台侧增加元数据：

| 字段 | 说明 |
|---|---|
| `skill_id` | 全局 ID |
| `name` | 人类可读名称 |
| `description` | 用于路由的触发描述 |
| `version` | semver 或 timestamp version |
| `family` | prompt skill、tool skill、workflow skill、harness adapter |
| `source` | human、agent_generated、imported、bundled |
| `provenance` | 来源 session、知识文档、作者、commit |
| `requirements` | bins、env、MCP、OS、权限 tier |
| `permission_policy` | 可读、可执行、需审批、禁止环境 |
| `evaluation` | 测试结果、review 状态、安全扫描 |
| `usage_stats` | 命中率、成功率、回滚次数 |
| `status` | draft、published、deprecated、archived |

### 8.4 Skill Router

Skill Router 的输入：

- 当前 user query
- canonical session metadata
- workspace/project context
- available tools and MCP servers
- user permission tier
- harness capabilities
- skill eligibility results

输出：

- `selected_skill_summaries`
- `required_skill_full_loads`
- `blocked_skills_with_reasons`
- `routing_confidence`
- `audit_event`

核心策略：

- 先注入 skill summary，按需 `skill_view` 加载全文。
- 不满足权限或环境要求的 skill 不能进入候选。
- agent-generated skill 默认需要 review 或灰度。
- skill 选择必须可审计，避免隐式 prompt 污染。

## 9. Governance Plane

平台必须把安全、隐私、权限、合规当作地板能力。

### 9.1 身份与边界

建议边界层级：

```text
tenant -> workspace -> project -> actor -> session -> event
```

其中：

- tenant 决定数据加密和保留策略。
- workspace 决定知识源、MCP、skill registry 范围。
- project 决定代码仓库和 context scope。
- actor 可以是 human、agent、subagent、automation。
- session 是 durable execution unit。
- event 是审计最小粒度。

### 9.2 权限模型

建议沿用 PyClaw 已验证的三档思路并云端化：

| Tier | 能力 | 场景 |
|---|---|---|
| read-only | 只读工具、知识检索、session 浏览 | 默认安全模式 |
| approval | 写操作需审批 | 团队常规模式 |
| yolo | 高信任自动执行 | 个人或受控环境 |

权限不只控制工具，也控制：

- 哪些 memory 可读写。
- 哪些 knowledge provider 可查。
- 哪些 skill 可加载。
- 哪些 session 可恢复或导出。
- agent-generated skill 是否可发布。

### 9.3 数据保护

必须支持：

- tenant 级 KMS 加密。
- event log append-only + redaction overlay。
- session export/delete API。
- memory forget/archive API。
- skill rollback/archive。
- provider credential 不进入 prompt。
- citation payload 与权限绑定，防止跨 tenant 泄漏。

## 10. Harness Adapter 设计

### 10.1 Adapter 职责

每个 harness adapter 负责把本地事件转换为平台协议：

```mermaid
sequenceDiagram
    participant H as Harness
    participant A as Adapter
    participant S as Session Plane
    participant C as Context Assembly
    participant M as Memory/Knowledge/Skill

    H->>A: local turn start
    A->>S: resolve canonical session
    A->>M: retrieve memory / knowledge / skills
    M-->>A: context layers
    A->>C: assemble harness-specific prompt
    C-->>H: prompt overlays
    H->>A: tool / message events
    A->>S: append events
    A->>M: write memories / usage telemetry
```

Adapter 不应该做：

- 不拥有长期记忆策略。
- 不直接决定 skill 生命周期。
- 不绕过平台权限。
- 不把 provider credential 注入模型上下文。

### 10.2 OpenCode Adapter

定位：个人 coding harness adapter。

重点能力：

- 同步 OpenCode session metadata 到 canonical session。
- 把 project directory、agent、model、permission、tokens/cost 映射到 session graph。
- 注入平台提供的 memory/knowledge/skill overlays。
- 把 tool calls、diff、test、git 操作写入 event log。

### 10.3 Hermes Adapter

定位：self-evolving skill adapter。

重点能力：

- 对接 Hermes memory 与 skill 机制，但平台作为更高层 lifecycle registry。
- 保留 Hermes 本地学习能力，同时把 agent-created skill 写入平台 review queue。
- 把 `MEMORY.md` / `USER.md` 类 declarative memory 与 procedural skill 严格分开。

### 10.4 PyClaw Adapter

定位：reference harness kernel adapter。

重点能力：

- 复用 PyClaw channel、agent runner、ContextEngine、memory tools、Skill Hub。
- 将 PyClaw `SessionRouter` 映射到 cloud canonical session。
- 将 PyClaw L1-L4 memory 逐步替换或同步到平台 memory plane。
- 将 Skill Graduation v2 接入平台 Skill Registry。
- 将 Session Affinity Gateway 作为多 worker runtime 模板。

## 11. PyClaw 作为自研 Harness 蓝图

PyClaw 不只是一个接入方，而是未来自研 harness 的蓝图。

```mermaid
flowchart TB
    subgraph Surface["① Surface Layer · 用户入口"]
        direction LR
        Web["Web Console"] ~~~ Feishu["Feishu Bot"] ~~~ OpenAI["OpenAI 兼容 API"] ~~~ CLI["Future CLI / Desktop"]
    end

    subgraph Kernel["② PyClaw Harness Kernel · 运行时内核"]
        direction LR
        Runner["Agent Runner\n单循环 / streaming"] ~~~ Context["ContextEngine\nassemble / compact"] ~~~ Hooks["Hook System\nmemory / approval / nudge"] ~~~ Tools["Tool Registry\nbuiltin / MCP / memory"] ~~~ Subagents["Sub-Agent Runtime\nfan-out / handoff"] ~~~ Sandbox["Approval + Sandbox\ntier / audit"]
    end

    subgraph Adapter["③ Continuity Adapter · 平台协议客户端"]
        direction LR
        SessionMap["Session Mapping\nkey/id ↔ canonical"] ~~~ ContextBridge["Context Bridge\nassemble 协议"] ~~~ SkillBridge["Skill Bridge\nregistry / router"] ~~~ EventSync["Event Sync\nappend-only log"]
    end

    subgraph Cache["④ Local Runtime Cache · 离线兜底"]
        direction LR
        Redis["Redis\nsession / L1"] ~~~ SQLite["SQLite\nL2-L4 / FTS5"] ~~~ WS["Workspace File\nskills / agents"] ~~~ Offline["Offline Fallback\neventual sync"]
    end

    subgraph Platform["⑤ 长时状态与连续性平台"]
        direction LR
        Session["Session Plane"] ~~~ Memory["Memory Plane"] ~~~ Knowledge["Knowledge Plane"] ~~~ Skills["Skill Plane"] ~~~ Governance["Governance Plane"]
    end

    Surface ==>|"请求 / 命令 / 流式回复"| Kernel
    Kernel ==>|"上下文装配 / 事件上报"| Adapter
    Adapter <==>|"本地读写 ⇅ 命中缓存"| Cache
    Adapter <==>|"同步上行 ⇅ overlays 下行"| Platform

    classDef surface fill:#0f2233,stroke:#38bdf8,color:#dbeafe,stroke-width:1px;
    classDef kernel fill:#1c2233,stroke:#818cf8,color:#e0e7ff,stroke-width:1px;
    classDef adapter fill:#12332a,stroke:#22c55e,color:#d7f5e6,stroke-width:1px;
    classDef cache fill:#3a2412,stroke:#f59e0b,color:#fbe7c6,stroke-width:1px;
    classDef plat fill:#2a1533,stroke:#a855f7,color:#f0d9ff,stroke-width:1px;
    class Web,Feishu,OpenAI,CLI surface;
    class Runner,Context,Hooks,Tools,Subagents,Sandbox kernel;
    class SessionMap,ContextBridge,SkillBridge,EventSync adapter;
    class Redis,SQLite,WS,Offline cache;
    class Session,Memory,Knowledge,Skills,Governance plat;
```

图例：五个横向带自上而下——入口层、内核层、适配层、本地缓存层、平台层。适配层同时与本地缓存和云端平台**双向流动**（本地读写命中缓存、云端同步上行 + overlays 下行），因此断网时可靠本地缓存运行、恢复后最终一致同步。

建议将 PyClaw 演进为下面的分层（对应图中五带，其中前三层是 harness 本体，本地缓存与平台是其依赖）：

1. **Surface Layer**：Web、飞书、CLI、OpenAI-compatible API。
2. **Harness Kernel**：runner、tool loop、streaming、hooks、approval、sandbox、subagent。
3. **Continuity Adapter**：session/memory/knowledge/skill 平台协议客户端。
4. **Local Runtime Cache**：Redis、SQLite、workspace file、offline fallback（离线兜底）。
5. **平台依赖**：云端 Session / Memory / Knowledge / Skill / Governance 五个控制面。

PyClaw 当前已有的优秀边界应保留：

- channel 层拦截命令，不污染 runner。
- ContextEngine 作为重型上下文策略边界。
- Hook 作为轻量扩展边界。
- memory tools 由 agent 显式调用，避免无证据自动记忆。
- skill progressive disclosure 避免 prompt 膨胀。
- affinity gateway 解决多 worker session owner 问题。

## 12. API 与协议草案

### 12.1 Session API

```text
POST /v1/sessions/resolve
POST /v1/sessions/{id}/events
GET  /v1/sessions/{id}
GET  /v1/sessions/{id}/events
POST /v1/sessions/{id}/rotate
POST /v1/sessions/{id}/handoff
POST /v1/sessions/{id}/archive
GET  /v1/session-keys/{key}/history
```

### 12.2 Memory API

```text
POST /v1/memory/search
POST /v1/memory/write
POST /v1/memory/forget
POST /v1/memory/archive
GET  /v1/memory/{entry_id}
POST /v1/context/assemble
```

### 12.3 Knowledge API

```text
POST /v1/knowledge/providers/register
POST /v1/knowledge/search
GET  /v1/knowledge/resources/{resource_id}
POST /v1/knowledge/ingest
GET  /v1/knowledge/jobs/{job_id}
```

### 12.4 Skill API

```text
POST /v1/skills/search
GET  /v1/skills/{skill_id}
GET  /v1/skills/{skill_id}/content
POST /v1/skills/create
POST /v1/skills/{skill_id}/review
POST /v1/skills/{skill_id}/publish
POST /v1/skills/{skill_id}/archive
POST /v1/skills/route
```

## 13. 分阶段路线图

### Phase 0: 设计与边界固化

- 完成 canonical session schema。
- 完成 memory/knowledge/skill 边界文档。
- 完成 PyClaw adapter mapping。
- 明确 tenant/workspace/project/actor/session/event 层级。

### Phase 1: PyClaw Reference MVP

- PyClaw session event log 同步到平台。
- 将 PyClaw L1-L4 memory 与平台 memory schema 对齐。
- Skill Hub 增加 registry metadata mirror。
- ContextEngine 接入平台 `context/assemble` mock 或本地实现。

### Phase 2: Knowledge Provider Center

- 接入 git、markdown/wiki、MCP provider。
- 实现 provider search/fetch/citation。
- 建立 ACL 与 citation payload。
- 增加知识去重、版本、健康检查。

### Phase 3: Skill Lifecycle

- 从 PyClaw SOP/Skill Graduation 接入平台 skill candidate。
- 增加 review queue、version、usage telemetry、archive。
- Skill Router 为 PyClaw 提供路由结果。
- 逐步接 OpenCode/Hermes skill adapter。

### Phase 4: Cross-harness Continuity

- OpenCode adapter 接入 session/memory/skill overlays。
- Hermes adapter 接入 agent-generated skill governance。
- 支持跨 harness resume、handoff、history search。
- 建立统一 dashboard。

### Phase 5: Self-developed Harness

- 抽出 PyClaw Harness Kernel。
- 定义 harness plugin/runtime protocol。
- 支持多 surface、多模型、多工具、多 agent orchestration。
- 平台成为默认 backend，local-only 成为 fallback。

## 14. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 数据模型过早复杂化 | MVP 慢 | 先以 PyClaw schema 为 reference，只抽公共最小集 |
| 跨 harness adapter 不一致 | 上下文污染 | 建 contract tests 与 event schema validator |
| 自动生成 skill 质量不稳定 | 错误复利 | review queue、usage telemetry、rollback、灰度 |
| 中心化云端带来隐私风险 | 不可用或不可部署 | tenant KMS、local cache、export/delete、provider ACL |
| Knowledge 与 Memory 混淆 | prompt 膨胀、记忆错误 | 强制边界：事实进 memory，文档进 knowledge，流程进 skill |
| Provider 过多导致检索噪音 | 回复质量下降 | provider scoring、scope filter、citation、eval set |
| Harness 强耦合平台 | 离线不可用 | adapter 支持 local fallback 和 eventual sync |

## 15. 成功指标

### 15.1 产品指标

- 同一 workspace 跨 harness resume 成功率。
- 用户重复解释上下文次数下降。
- skill 自动路由命中率与人工接受率。
- 知识检索 citation 被采纳率。
- session replay/export 成功率。

### 15.2 工程指标

- event schema validator 覆盖率。
- context assembly token budget 稳定性。
- prompt cache 命中率。
- memory 写入 precision。
- skill rollback 平均恢复时间。
- provider health SLA。

### 15.3 安全指标

- 跨 tenant 检索泄漏为零。
- 高风险 tool call 审批覆盖率。
- agent-generated skill 发布前 review 覆盖率。
- credential prompt leakage 为零。

## 16. 关键决策

1. **Session 是 durable execution unit**：不只存聊天，还存 lineage、permission、model、tool、cost、summary、event。
2. **Cloud canonical session 与 harness local session 分离**：兼容现有 harness，又能跨 harness 连续。
3. **Memory 与 Knowledge 分离**：memory 负责小而稳定的事实和经历，knowledge 负责可引用、可刷新、可授权的外部资料。
4. **Procedural memory 最终进入 Skill Plane**：高频 SOP 不长期停留在 memory，而应毕业为 skill。
5. **Provider protocol 优先于具体后端**：KnowMe、MCP、Git、Wiki、RAG、Graph 都是 provider。
6. **PyClaw 是 reference harness kernel**：现有架构不用推倒，而是提炼为自研 harness 的样板。
7. **自动化必须带治理**：自动记忆、自动 skill、自动路由都要有 provenance、audit、rollback。

## 17. 结论

这套架构的核心不是“给 agent 加一个记忆库”，而是把智能体的连续性抽成平台能力：

- session 解决跨入口的执行连续性；
- memory 解决跨时间的事实连续性；
- knowledge 解决跨资料源的认知连续性；
- skill 解决跨任务的能力连续性；
- governance 解决企业环境下的安全连续性。

短期用 PyClaw 做 reference MVP，能快速验证模型与协议；中期接入 OpenCode/Hermes，形成跨 harness continuity；长期抽象出自研 harness kernel，让 PyClaw 从单项目升级为智能体操作系统的运行时蓝图。

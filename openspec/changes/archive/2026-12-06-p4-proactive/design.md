# Design

## 0. 事实基线（本机实测）

| # | 事实 | 证据 |
|---|---|---|
| G1 | `memorize` 写入路径：`MemoryEntry(id, layer, type, content, source_session_id, created_at, updated_at)` → `memory_store.store(scope_key_for(session_id, owner), entry)` | `core/agent/tools/memorize.py:80–100` |
| G2 | 作用域键由会话 ID 派生；`web:{owner}:*` → `owner:{identity}` | `memory_scope.py`；P2 实测 `web:admin:main` → `personal/owner:me` |
| G3 | 引擎已有 `archive_session_background` 与 `sop_extraction`，但都是"整段会话归档/流程抽取" | `core/memory_archive.py:49`、`core/sop_extraction.py:403` |
| G4 | 显式 memorize 在真实对话里**不是每次都发生** | 实测：普通聊天里"我住杭州"从未触发 memorize；只有被明确要求"记住"时才有 `facts` 记录 |
| G5 | 记忆库是 SQLite，`facts` 表按 `session_key` 分区 | `~/.opensteward/memory/owner_me.db` |
| G6 | 产品层已有 `on_startup` 钩子（E12）与 `TaskManager` | P2 交付；调度循环即走这条路 |
| G7 | `opensteward.db` 是产品自有库（WAL），可自由加表 | P2 交付 |

## 1. 决策

### D1 复用 memorize 的写入路径，不建第二套存储

抽取出来的事实与模型主动 `memorize` 的，**必须是同一种东西**：同一个 `MemoryEntry`、
同一个 `owner.personal_key`。否则会出现"自动记的在 A 表、手动记的在 B 表"，
检索时一半看不见——那种实现比不做更糟。

代价：自动抽取没法用 `memorize` 的"必须先有一次成功工具调用"这条前置条件（那是为了防止
模型空口记忆）。抽取器自己保证"只从用户消息里取"，不需要该条件。

### D2 只抽"用户说的"，不抽"模型猜的"

输入只包含 **user 角色的消息文本**（最近 N 条，默认 20），不含助手输出、工具结果。
理由：助手说的话是我们的推测，把推测写进长期记忆会形成自我强化——下一次检索到它，
又被当成用户事实强化一遍。

### D3 三类事实，明确排除项

| category | 例子 | 用途 |
|---|---|---|
| `identity` | 我住杭州；我是做后端的 | 让它不用每次问 |
| `preference` | 我喝美式不加糖；别给我推辣的 | 影响建议与推荐 |
| `schedule` | 周三下午固定开会 | 安排时间时避开 |
| `goal` | 想在今年换工作 | 长期目标，先作为事实存 |

**排除**：一次性指令（"把那个文件删了"）、寒暄、对当前页面的描述、模型自己的结论。
提示词里写明，并要求"没有新事实就返回空数组"——**宁可少记，不要乱记**。

### D4 增量水位 + 近似去重

- `proactive_state(session_id, last_entry_id, last_run_at)` 记录抽到哪儿；只处理 water mark 之后的新消息。
- 去重：新事实与既有条目做词级 Jaccard（阈值 0.8），命中就跳过。理由是"我喝美式"和
  "我喝美式不加糖"要么同一条，要么后者更具体——先保守跳过，避免记忆里堆十句同义句。
- **不覆盖**：抽取只新增，不修改既有条目。改记忆只能由用户驱动的 `forget`/`memorize` 做。

### D5 默认开、可关、可追溯

- `proactive_memory.enabled`（默认 `true`）：用户能一条配置关掉。
- 每条自动记忆的 `source_session_id` 指向来源会话，`memory_explain` 能说出来源。
- 用户说"别记这个"→ 模型 `forget` 删除；自动记忆必须能被显式撤销，否则就是"偷偷记"。

### D6 循环形态复用 P2 的骨架

`ProactiveLoop` 与 `Scheduler` 同构：`on_startup` 里 `task_manager.spawn`，睡一会儿、
扫一轮、可被唤醒、关停随 drain 取消。不做固定高频轮询：默认 5 分钟扫一次，只在
**有新用户消息**时才调模型（避免空转烧 token）。

## 2. 验证策略

| 层 | 判据 |
|---|---|
| 单测 | 抽取器：只喂 user 消息、空数组时不写、JSON 解析失败不写、去重命中跳过、写入用 owner 键；水位：只处理新消息、重复跑不重复写；开关关闭时**一次 LLM 都不调** |
| 集成 | 用假 LLM + 真 SQLite：跑两轮抽取，记忆条目数不翻倍；`source_session_id` 正确 |
| 真机 | 普通聊天里说"我住杭州，周三下午固定开会"（**不说"记住"**）→ 等抽取 → 新会话问"我住哪/周三有什么安排"能答上来；再说"别记我住哪" → `forget` 后答不上来 |
| 反向 | 关闭开关后跑同样对话 → 记忆库零新增，且日志里没有 LLM 调用 |

## 3. 风险

| 风险 | 处置 |
|---|---|
| 记错（把玩笑当事实） | 提示词只收"用户明确陈述的稳定事实"，宁空勿滥；去重阈值保守 |
| 重复写 | 水位 + Jaccard 去重；一条断言"跑两轮不翻倍" |
| 偷偷记 | 默认开但可关；每条带来源；可用 `forget` 撤销 |
| 成本 | 只在新消息存在时调；每次最多 20 条用户消息、单次输出上限 500 tokens |
| 隐私外泄 | 抽取不写入日志正文；只在库中；`memory_explain` 才显示 |

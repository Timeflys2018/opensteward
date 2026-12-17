# Design

## 0. 事实基线（本机实测）

| # | 事实 | 证据 |
|---|---|---|
| G1 | 引擎里**没有任何** cron/scheduler 实现 | `grep -rln "cron\|scheduler" src/zeyi` 只命中 `integrations/mcp/*`（无关） |
| G2 | 工具面里没有 `cron_*` | `src/zeyi/core/agent/tools/` 无 cron 文件；产品工具只有 `connector_search`/`skill_search`/记忆类 |
| G3 | **8 个**外部技能提到 `cron.*`（**不是 18 个**）；其中**没有一个**仅因 cron 不可用 | 实测：`cron_*` 全部注册后分布仍是 60/5/2，翻转 0；这 8 个同时缺 `browser.*`/`map.*` 等 |
| G4 | 所有 agent 运行都由 `chat.send` 触发 | `src/zeyi/channels/web/chat.py` 的 `_run_chat`；连接断开即运行结束 |
| G5 | 无审批钩子时需审批的调用一律被拒 | P1 真机复验：`mico auth status` 在无人工应答时 `deny / auto:timeout / 60000ms` |
| G6 | 审批回传与 pending 的键已统一 | E11 修复：`web_session_id(user_id, conversation_id)` 两处共用 |
| G7 | 数据根已有明确派生约定 | `settings.data_root`（`~/.opensteward`），credentials、skills-mirror、skills-report 都在其下 |
| G8 | 引擎部署里已有后台循环与分布式锁 | 启动日志：`Curator background loop started`、`curator cycle using RedisLockManager`；无 Redis 时退化为单机 |
| G9 | 运行入口是 `run_agent(request, deps, *, tool_workspace_path)` → `RunResult(final_text)` | `runner.py:218–235`；流式版 `run_agent_stream` 在 `runner.py:238–245`，web 通道用的就是它 |
| G10 | `ensure_session` 按 caller 给的 `session_id` 自动建/续会话 | `runner.py:141–154`：`load()` 为 None 则建 header + save；**不写 `session_history`**（那张表只由 `set_current_session_id` 写） |
| G11 | **默认 per-turn tier 是 `approval`** | `runner.py:749`：`request.permission_tier_override or "approval"` |
| G12 | 钩子缺省时**并不会一律拒绝**：非 forced 的调用自动放行（`auto:not-gated`），只有 MCP `forced_tier` 的调用被 `auto:no-hook` 拒绝 | `approval_gate.py:364–381`、`runner.py:779–789` |
| G13 | 批准判定只看**字面** `"deny"` | `approval_gate.py:454–462`：`decision == "deny"` 才拒，其余（含 `"wait"`）都批准。`hooks.py:51` 的 docstring 说"未知一律拒绝"与实现不符，以代码为准 |
| G14 | 钩子会传到子 agent | `runner.py:325–326` 放进 `tool_ctx.extras`，`subagent/executor.py:114–115` 回落读取 |
| G15 | `web:{user}:cron:{job}` 解析为 **personal** 记忆作用域；`cron:` 前缀会退化成 legacy | 实测 `memory_scope_of`：`cron:admin:job1` → `legacy`（整串作键，**读不到用户记忆**）；`web:admin:cron:job1` → `personal`（`owner:me`） |
| G16 | 任务会话不会污染用户的会话列表 | 列表按 `session_history.session_key` 查（`sqlite.py:278–285`），而该表只由 `set_current_session_id` 写；`ensure_session` 不写它，`session_key` 留空 |
| G17 | `TaskManager.spawn(name, coro, *, category, on_error, owner)`，`category` 是**闭合 Literal**（无 `scheduler`） | `task_manager.py:82–90`、`:24–26`；关闭走 `task_manager.shutdown()`（`app.py:478–486`） |
| G18 | 锁：`LockManager` 协议 3 方法；无 Redis 时 `NoOpLockManager` 恒成功 | `protocols.py:12–15`、`noop.py:16–29`；运行时经 `app.state.runner_deps.lock_manager` 取 |
| G19 | 现有"睡到点但可被事件唤醒"的构建块是 `asyncio.wait_for(event.wait(), timeout)` | `chat.py:60–62`、`feishu/approval_registry.py:29`；没有现成的绝对时刻唤醒 helper，需自己组合 |

## 1. 存储：独立库，不动引擎的两块库

```
<data_root>/opensteward.db        # SQLite, WAL
  cron_jobs(id PK, user_id, prompt, schedule_kind, schedule_value, timezone,
            status, deliver_to, preauth_json, next_due_at, created_at, updated_at)
  cron_runs(id PK, job_id FK, started_at, finished_at, status, summary, error)
  notifications(id PK, job_id FK, conversation_id, message_json, created_at, delivered)
```

**为什么不塞进引擎库**：会话库与记忆库是引擎所有物（上游合并会带着 schema 变化），
产品自己的表混进去，升级时就成了"你的 ALTER 和上游的迁移打架"。用同一个 `data_root`、
不同文件，边界清楚。

WAL 的理由：调度循环写 `runs`，工具调用同时读 `jobs`——默认的 rollback journal 会互相阻塞。

## 2. 调度：睡到最近到期，而不是固定间隔空转

```
while running:
    due = store.next_due()             # 空则 None
    wait = (due - now) if due else None
    await wake.wait_with_timeout(wait)  # 新增/修改任务时 set 唤醒
    for job in store.due_jobs(now):
        run(job)
```

- 空转间隔固定为 0 没有意义：`next_due` 已经是索引查询，睡到点更省。
- **唤醒事件**：`cron_add`/`cron_update`/`cron_resume`/`cron_run` 都会 `set()`，所以新建 1 分钟后的任务不必等下一轮扫描。
- **单飞**：每轮取引擎的 `lock_manager` 锁（单机为 NoOp，多 worker 用 Redis）。拿不到锁就跳过本轮——两个 worker 同时跑同一个任务会重复投递通知。

## 3. 到期计算与补跑

三种表达式，够覆盖"定时盯事"的实际用法，不做五段式 cron 解析（那是给运维用的，用户说的是"每天早上七点半"）：

| 形式 | 例子 | 语义 |
|---|---|---|
| `every` | `5m`、`2h`、`1d` | 从现在起每 N 时间一次 |
| `daily` | `07:30` | 每天该时区的时间点 |
| `once` | `2026-12-06T20:00:00+08:00` | 只在指定时刻跑一次，跑完即 `done` |

**补跑规则**：服务停机期间错过多次到期，恢复后**最多补跑一次**；其余在 `cron_runs` 里记 `missed`。
理由：盯的是"现在的情况"，补发 12 条过期结论是在制造噪音。

## 4. 执行：独立会话 + 只投递结论

- 会话键 **`web:{user_id}:cron:{job_id}`**，跨次复用（任务有连续性：上次查到什么、用户偏好）。
  **不用 `cron:{user}:{job}`**：实测该前缀在 `memory_scope_of` 里落进 `legacy`，键就是整串——
  任务于是读不到用户的任何记忆（"每天早上看我关心的事"会退化成一张白纸）。加 `web:{owner}:`
  前缀后解析为 `personal`（`owner:{identity}`），与用户在网页上的记忆是同一份。
  这个键不会出现在用户的会话列表里：列表按 `session_history.session_key` 查，而该表只由
  `set_current_session_id` 写，`ensure_session` 不写它（`session_key` 留空）。
- 运行期间的工具调用、重试、失败都留在该会话；投递的只有最终文本。
- 投递目标在创建任务时确定（默认 = 创建它的会话），可改。
- 记忆按用户共享（引擎的 `session_key` 按用户派生），所以任务读得到用户偏好。

## 5. 后台审批：预授权是"用户点过名的动作"

**先纠正一个容易误判的前提**（实测）：没有钩子时，引擎并不会拒绝所有调用——非 forced 的调用
自动放行（`auto:not-gated`），只有 MCP 里被服务端标了 `forced_tier` 的调用才会被 `auto:no-hook`
拒绝。而**默认 tier 是 `approval`**（`request.permission_tier_override` 为空时）。所以：

- 我们的 `JobApprovalHook` 必须存在，且 `should_gate` 返回 **True**（否则连 `auto:not-gated`
  的静默放行都拿不到，而是"看起来没人管"地直接执行——这与"预授权"的产品承诺相反）。
- 批准/拒绝的判定只看**字面** `"deny"`（`approval_gate.py:454–462`）：返回 `"wait"` 不会暂停，
  会被当作批准。因此**不实现"等待"语义**，只返回 `"approve"`/`"deny"`，避免"以为在等其实已放行"。


- 建任务时把用户看到的动作存成条目：`{tool, target}`。`target` 是能把"同一个工具的另一个作用对象"区分开的最小特征（例如飞书 `send --to oc_x` 的 `oc_x`、文件写入的路径前缀）。
- 命中 → 放行；未命中 → 拒绝 + `needs_approval` + 向投递目标发审批请求。
- **没有 `*` 通配**：预授权只能是用户读过的具体条目。写 `*` 的配置被当作无效条目丢弃。
- 批准一次加一条；任务立即补跑一次（不等下个到期）。

## 6. 通知：先落库，再推送

- `notify.py` 的顺序写死为：`store.record_notification()` → 成功后才 `push(conversation_id, payload)`。
- 推送用新增的服务端事件 `chat.notify`（引擎改动，E12）：按会话找已连接客户端，找不到就是"没人在线"，不算失败。
- 页面打开时靠会话存储自然读到，`chat.notify` 只是让"正开着页面"的人立刻看到。
- **不宣称浏览器推送**：Web 端的范围是"回到页面能看到"；真正的离线推送由飞书承担。

## 7. 验证策略

| 层 | 判据 |
|---|---|
| 单测 | 存储字段往返、ID 稳定；三种表达式的到期计算（含时区与跨日）；补跑只补一次；预授权命中/未命中（含"同工具不同目标"）；十个工具的本人隔离；运行器只回结论 |
| 集成 | 结论先落库再推送的顺序（假连接记录调用顺序）；写入失败不推送；无连接不报错；调度循环单实例、可唤醒、可取消 |
| 真机 | 建 1 分钟后的任务 → **关掉页面** → 到点跑完 → 重开页面看到结论与未读；重启后任务仍在；审批未命中→批准→补跑；问"是不是实时监听"必须答"到点看一眼" |
| 技能翻转 | `OPENSTEWARD_TEST_EXPORT` 门控：`cron_*` 注册后 unavailable 从 60 下降（预期到 42 左右） |

## 8. 风险

| 风险 | 处置 |
|---|---|
| 后台运行把过程灌进用户聊天 | 独立会话 `cron:{user}:{job}`；投递只取最终文本 |
| 预授权被当成"全部放行" | 条目化 + 拒绝 `*`；命中判定要求工具与目标同时匹配 |
| 多 worker 重复投递 | 每轮取锁，拿不到就跳过 |
| 过期结论集中补发 | 最多补跑一次，其余记 `missed` |
| 调度循环泄漏（关闭后仍在跑） | 生命周期显式取消 + 一条"取消后无残留任务"的断言 |
| 通知"已送达"但其实写库失败 | 顺序写死为落库成功再推送，失败记投递失败 |

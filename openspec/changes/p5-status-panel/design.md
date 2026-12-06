# Design

## A. 为什么先做这一块

P2 交付定时任务时，验收看到的是「45 秒后任务自动执行，结论落进目标会话」。
那是一次**我们**的验收：我们打开页面、我们读日志、我们知道该看哪里。用户不在这条链上。

判断标准很直接：**用户能否不依赖模型的自述，自己回答「我定了什么、跑过没有、结果在哪」。**

## B. 数据从哪来（决定改动面与归属规则）

| 面板要显示 | 数据源 | 归属依据 |
|---|---|---|
| 任务与调度 | `cron_jobs` | 表里的 `user_id` |
| 运行历史与结论 | `cron_runs` | 经 `job_id` 反查任务 |
| 待批与被拒 | `cron_runs.status=needs_approval` + 新表 `job_denials` | 经 `job_id` 反查任务 |
| 通知投递 | `notifications` | **只能** JOIN `cron_jobs`；表里没有 user_id |
| 前台审批判定 | 引擎 `AuditLogger` 的 JSON 行 | **只能**从会话键 `web:<owner>:` 解析 |

### D0 采集器的三种状态要分开

只有两种状态会让面板骗人：把所有空都显示成"还没有后台运行记录"，而其中一种其实是
**采集根本没生效**。还有一个更隐蔽的第三种——飞书专用实例里采集是好的，
只是没有任何网页前台判定。

`level_ok` 必须**每次请求实时算**（`logger.getEffectiveLevel()`），不能存启动快照：
安装时我们自己在 logger 上设了 INFO，快照就永远是真值，恰好抓不到"后来有人调高了级别"。
`dropped` 是进程内计数，重启归零，文案要写"本次启动以来"。

### D1 审计行落库，而不是新写钩子

`AuditLogger.log_decision` 每次判定都 `info` 一行 JSON，logger 名固定
`zeyi.audit.tool_approval`。产品层挂一个 `logging.Handler` 把它写进 `approval_events`。
引擎零改动。

**但「覆盖前后台」这句话是错的，必须收回。** 审查核对到三处硬事实：

1. `AgentRunnerDeps.audit_logger` 默认 `None`，全仓只有按请求替换的 web 与飞书路径赋值；
   调度器用的 `app.state.runner_deps` 从未赋值。
2. `JobApprovalHook` 不持审计器，`invoke_hook_and_apply_decisions` 明确把发审计的责任
   留给渠道钩子——而产品层的钩子没有。
3. 所以后台（cron）的判定**一行审计都不会产生**。

结论：Activity 覆盖的是**网页前台的门禁判定 + 后台运行记录 + 通知**。后台的逐动作结果
体现在运行记录与待批列表里。这条边界写进 spec 与界面文案，不含糊。

为什么不给 `JobApprovalHook` 补审计？两个理由：`AuditLogger.channel` 的类型是
`Literal["web","feishu"]`，加 `cron` 要动引擎一处类型；更实质的是**语义**——后台的放行是
用户事先声明的预授权在命中，把它逐条记成"判定"会让 Activity 被预授权噪音淹没，
反而不如让用户在 Approvals 里看到"当前预授权清单"直截了当。

### D2 归属只能从会话键解析

网页审批行里 `user_id` 是空的——`tool_approval_hook.py` 在超时与用户点按两条路径上都只传
`conv_id`。而 `conv_id` 就是 `web:<owner>:<conv>`。所以：

- 从 `conv_id` 前缀取 owner；取不到 → **丢弃该行**，不给任何用户看。
- 只接受 `channel == "web"` 且键以 `web:` 开头的行；飞书行一律排除。
- 表里存 `owner_key`，不用 `user_id` 这个名字——避免读者以为它来自审计字段。

### D3 通知没有归属字段，也没有外键

Activity 的通知段必须 `JOIN cron_jobs` 取 owner，查不到归属的通知直接丢弃。
spec 里单列一条「MUST NOT 返回无主通知」。

### D4 被拒动作要结构化，且目标只能是原始参数值

`JobApprovalHook.denied` 现在只是 `list[str]`（`"write path=/a.md"` 这种），拿它拼预授权等于
从字符串里猜参数。新表 `job_denials` 存 `{tool, target, description}`。

**不可协商的不变量**：`target` 只能是命中 `_TARGET_FIELDS` 时那个参数的**原始值**。
不能取父目录、不能取命令头部。原因在 `_covers`：空目标等于"这个工具此后一律放行"
（`approval.py` 的 `if not target: return True` 是刻意的）；而命令头部 token 落进预授权，
等于整类 bash 命令永久放行。

所以：还原不出目标 → 该条标记为不可结构化批准，approve 返回 **409** 并说明。
宁可不给批准入口，也不给一个悄悄放宽权限的按钮。

### D5 `job_denials` 是唯一新增业务表，不 ALTER 旧表

`store.init()` 只执行 `CREATE TABLE IF NOT EXISTS`，没有迁移框架。给 P2 的三张表加列
等于自建一套迁移，成本远高于收益。所以：

- "已解决"落在 `job_denials.resolved_at` / `resolution`（新表可随意加列）。
- `cron_runs` 一行不动。待批的取数口径是"任务暂停 + 存在未解决的 denial"，
  **作用域是任务而不是某一次运行**——只按"最新运行是 needs_approval"取会让更早的条目
  既看不见又清不掉，任务永远回不到 active。

## C. 接口面

挂在 `create_app_ext()` 返回的 app 上，前缀 `/api/status`，用引擎既有的 `get_current_user`。

```
GET  /api/status/jobs
GET  /api/status/jobs/{id}                 # 运行历史 20 条
GET  /api/status/activity?limit=50         # 运行 + 通知 + 前台判定 + 采集器状态
GET  /api/status/approvals                 # 待批运行 + 未解决 denial + 任务当前预授权
POST /api/status/jobs/{id}/pause
POST /api/status/jobs/{id}/resume
POST /api/status/jobs/{id}/delete
POST /api/status/approvals/{denial_id}/approve   → 202 {job_id, accepted_at}
POST /api/status/approvals/{denial_id}/deny      → 200
```

### D6 SPA 在 `/` 上的挂载会吃掉后面注册的路由

这是本次审查发现的硬故障，也是最容易被单测放过的一条。

`zeyi/app.py` 在 `create_app()` 的最后一步 `app.mount("/", SPAStaticFiles(...), name="spa")`。
Starlette 按注册顺序匹配，`Mount("/")` 吃一切前缀。所以「拿到 app 之后 `include_router`」
在**任何装了 `web/dist` 的部署里都会失效**：`GET /api/status/jobs` 返回
`index.html` + 200，前端 `res.json()` 直接抛错；`POST` 返回 405。

更隐蔽的是：`web/dist` 在 `.gitignore` 里，CI 里没有这个目录 → 挂载被跳过 → 单测全绿，
只有真实部署挂。

**修法**：`_assemble()` 里先 `include_router`，再把名为 `spa` 的 `Mount` 移到路由表末尾
（用 `app.router.routes[:] = ...` 原地替换，不 pop/append，外部持有引用也不会失效）。
`spa` 挂载 **0 个是合法情况**（未构建前端的检出），1 个是常态，多于 1 个要报错。

还有一半没被第一轮修掉：即使顺序正了，**拼错的子路径**仍会落到 SPA 兜底，
返回 200 的 `index.html`——症状与 B1 逐字相同。所以 `status` router 末尾必须挂一个
catch-all 返回 **JSON 404**，并单列一条 scenario。

**测试缝**：`spa_dir` 目前在引擎里就地算出来，测试只能去造/删仓库里的 `web/dist`——
而本机该目录是真实构建产物，测试会覆盖它，并行跑还会互相踩。
所以给引擎加一个模块级 `spa_dist_dir()`（**E13**，一行函数 + 一处调用），
测试用 monkeypatch 打这个缝。这是本 change 唯一能防"单测绿、线上挂"的测试，
不能建在会动真实产物的地基上。

### D7 写接口的语义

D7e **过期的一次性任务被批准后的终态要是 `done`，不是 `active` + 空档期。**
`set_next_due` 接受 `None`，调度器自己的路径在 `once` 跑完时置 `done`。面板批准若只写
`active` + `next_due=None`，会留下一个永远不会再跑、却显示"进行中"的僵尸任务。

- **暂停 / 恢复 / 删除**：直接映射到工具的语义，恢复时的下次运行时间**复用同一套计算**
  （把 `cron_resume` 里的 `_due_of` 抽到 `scheduling/schedule.py` 的共享函数，两处都调它）。
  顺带修一个既有 bug：一次性任务已过期时，现在的实现会把过去时刻算成"立刻跑"；
  共享函数在这种情况下返回空，调用方报错而不是误触发。
- **批准**：条件更新 denial（`resolved_at IS NULL` 才生效，这是唯一幂等判据）→
  追加预授权（已存在则跳过，第二道防线）→ 若该任务**再无未解决条目**则 `status='active'`
  + 重算 `next_due` + spawn 一次运行 → `scheduler.wake()` → 202。
  **仍然有未解决条目时不重跑**——那会跑出一轮注定被同样拒绝的结果。
- **拒绝**：条件更新 denial 为 rejected，任务保持暂停，界面给出"恢复任务"入口。
  没有这个出口，待批列表永远清不空。

D7a **"未解决"的作用域是任务，不是单次运行。** `/approvals` 必须列出该任务全部未解决条目；
只列"最新一次运行的"会让更早的条目既看不见又清不掉，任务永远回不到 active。
写入时按 `(run_id, tool, target)` 去重——同一运行里同一动作可能被拒两次。

D7b **预授权的读取来源只能是任务自身。** `JobRunner` 上有一个跨调用共享的
`last_preauth` 字段，读它等于把上一个任务（甚至上一个用户）的授权显示给当前用户。
只允许读 `job.preauth`。

D7c **手动 `cron_run` 得到 needs_approval 时也必须暂停任务。** 今天只有调度器的运行路径会暂停
（`scheduler.py`），工具路径不会——于是 denial 写进去了、待批口径却看不到它，
并且永久阻塞"转 active"的判定。这条一并修。

D7d **抽一个 `run_job_now(job)` 给三处共用**：调度器的到期运行、面板的批准重跑、
手动的 `cron_run`。今天这三处各写一遍，投递与暂停逻辑已经出现差异。

### D8 重跑必须异步，返回的标识必须能查到结果

`JobRunner.run` 要跑完整轮 agent 才返回，内联 `await` 会让 POST 挂几分钟。

`TaskManager.spawn` 立刻返回的是内部任务号（`t000123`），而运行记录的行是 `run()` 内部
才创建的——两者不是一回事。把内部任务号当"运行标识"返回，用户就拿不到任何可查的东西。
所以 **202 返回任务标识**，前端按任务详情轮询新出现的运行行。这是唯一不需要改动
`JobRunner.run` 签名就能自洽的做法。

spawn 本身可能抛错（关停期 `TaskManagerClosedError`），如实返回失败。

还有一条更隐蔽的失败路径：`run()` **内部**才调 `start_run`，那一步抛异常时
`TaskManager._wrap` 只把它记进日志——202 已经发出去了，`cron_runs` 里却永远没有新行，
前端会无限轮询。所以必须定一个终止规则：**`accepted_at` 之后超过 30 秒仍没有更新的
运行行，前端显示"未确认触发"并给出重试**，而不是永远转圈。

D8a **批准的四个步骤要按任务串行。** CAS 提交、追加预授权、改状态、spawn 之间如果失败，
会出现"条目已置已解决但预授权没写进去"，重试又返回 200 什么也不做。
而不同条目并发批准时各自 CAS 都能赢，可能 spawn 两次；`update_job(preauth=...)` 是整块
JSON 读改写，会丢一条。所以批准按 `job_id` 加一把进程内 `asyncio.Lock`，四步在同一把锁里。

结论投递不能省——`scheduling` 规格要求结论到达投递目标，重跑必须复用调度器的投递路径（D7d）。

### D9 审批拒绝用 409 而不是 400

400 会被读成"请求格式错"，真实原因是"这条不能安全地转成预授权"。409 更准，
且前端能按状态码给出专门文案。

## D. 前端

### D10 图标栏与面板都做，但图标栏只放两个入口

Chat 与身份。放了没有去处的图标等于画饼。`Cmd+\` 仍然控制会话列表（`ui.ts` 里的既有语义），
面板由身份按钮与 `Esc` 控制——两者不抢同一个键。

### D11 Esc 让位给已处理的层

现在全站有 5 处各自挂 window 的 Esc 监听。面板里嵌删除确认时，一次 Esc 会同时关两层。
面板的监听先看 `event.defaultPrevented`，被处理过就不关自己。不引入事件栈——
那会把 5 处改造都拖进来。

### D12 数据用 `useStatus` hook，不做全局 store

面板打开时 15 秒轮询，页面隐藏时不轮询，回到前台立即拉一次。写操作成功后**立即重取**，
不等下一个轮询窗口——否则用户会看到"删了还在"并再点一次。

### D13 Activity 要过滤前台噪音，且判据要写死到值

默认权限档是 `approval`，而只有 `bash`/`write`/`edit` 需要门禁。所以一个回合里十次只读
工具调用就是十行 `auto:not-gated`；切到 `read-only` 档又变成 `auto:read-only`，
gated bash 的只读命令走 smart override 变成 `auto:bash-smart-read`，
`yolo` 档是 `auto:yolo`。

所以过滤器不能写成"排除 not-gated"，白名单写死：
Activity 只收 `decided_by ∈ {user, auto:timeout, auto:no-hook}` 的行。
其余自动判定一律不进时间线——它们不是"用户做的决定"，而是"系统没有拦"。

## E. 会被误解的地方，写进界面

- Activity 抬头写明覆盖范围：前台判定 + 后台运行 + 通知；模型推理**不在这里**。
- 采集器状态可见：`installed=false` 或 `last_row_at=null` 时显示"采集未生效"，
  与"这段时间没有事件"分开。这是本面板最容易被我们自己做假的地方。
- 下次到期标注估算。
- 被拒动作用「需要你批准」，不是「失败」。
- Approvals 里展示该任务当前预授权清单——`_covers` 是字符串前缀匹配，批准会产生**永久**
  放行，用户必须看得见累积了什么。

## F. 测试策略

单测（假库、假时钟）：
1. Handler：合法行入库；非目标 event 忽略；缺归属丢弃；飞书行丢弃；库异常被吞；
   重复安装不重复落库。
2. 归属解析：`web:admin:main` → `admin`；`web:x` / `cron:...` / 空 → 丢弃。
3. `StatusStore`：`job_denials` 增删改查、`resolved_at` 过滤、级联随任务删除、
   通知 JOIN 过滤孤儿。
4. 预授权结构化：目标还原成功；还原失败标成不可批准；空目标永远写不进去。
5. 路由：401 / 404（越权）/ 409（不可批准）/ 202（批准）/ 幂等（连点两次只一次）。
6. **真实 app 挂载顺序**：造假 SPA 目录 → `create_app_ext` → 断言 401 JSON。

集成（真 SQLite 临时库 + 假 runner）：
建任务 → 插一次 needs_approval 运行 + 两条 denial → 批准一条：
断言 preauth 只多一条、denial 已解决、任务**仍是 paused**（因为还有一条未解决）；
再批准第二条：断言任务转 `active`、`next_due` 已重算、`TaskManager` 上出现一个运行任务。

真机（CDP，真实模型）：
断开页面 → 等任务到点 → 重连 → 面板看到结论原文；
删任务 → 列表消失 → `cron_list` 同步消失；
造一次 needs_approval → 在面板批准 → 结论真的回到会话、任务恢复调度；
390px 无横向滚动；流式中打开面板不打断。

## G. 不做的事与理由

| 不做 | 理由 |
|---|---|
| 给 `JobApprovalHook` 补审计行 | 要给引擎 `channel` 类型加一个值；且预授权命中逐条记录会淹没 Activity |
| 面板里编辑任务 | Muse 也不这么做；两个编辑入口必然分歧 |
| WebSocket 推送任务状态 | 调度器只有内存 Event，不外发；为它改引擎不值得 |
| 给 `cron_runs` 加列 | 没有迁移框架，等于自建一套 |
| 审批历史分页/搜索 | 取 50 条够用；先不做假需求 |
| Identity 里编辑 MEMORY/SOUL | 我们没有这三个文件；照抄会得到空编辑器 |
| 多 worker 部署 | 调度器单飞依赖进程内锁；多 worker 会让定时任务重复执行，比审计重复严重得多 |

## H. 4-slot 审查第一轮发现与处置（结论 NOT READY → 已改）

| # | 发现 | 处置 |
|---|---|---|
| B1 | `mount("/")` 吃掉后注册的路由；CI 无 `web/dist` 时单测假绿 | D6：先 include 再移动 Mount；测试针对真实 app（spec 新增独立需求） |
| B2 | 审计行里 `user_id` 为空；后台判定根本没有审计行 | D1 收回"覆盖前后台"；D2 从会话键解析归属；Activity 范围写进 spec |
| B3 | 批准后任务永久停摆；重跑同步；没唤醒调度 | D7/D8：恢复 + 重算 + spawn + wake，spec 四条 scenario |
| B4 | 空 target 等于整个工具永久放行 | D4：目标只能取原始参数值；不可还原 → 409 |
| B5 | 待批列表永不消空；没有"不批准"的出口 | D5 + 新增 deny 接口 + spec 两条 scenario |
| R5 | 通知没有归属字段，可能跨用户泄露 | D3 + spec「MUST NOT 返回无主通知」 |
| Y5 | 采集失败与"没发生"无法区分 | 采集器状态进接口与界面（spec 独立需求） |
| Y2 | 预授权不可见，点几次后事实上全放行 | Approvals 展示当前预授权清单（spec 需求） |
| — | 既有 `scheduling` 规格里的会话键与代码不符 | 本 change 附一份 `scheduling` delta 修正（MODIFIED） |

## I. 4-slot 审查第二轮（针对上一轮修订）的发现与处置

第二轮仍判 NOT READY，抓的是**修订本身引入**的问题，不是原设计的。

| # | 发现 | 处置 |
|---|---|---|
| B-1 | 部分批准也会 spawn 重跑，跑出注定被拒的一轮；"未解决"作用域在任务与运行之间含糊，较早条目清不掉会让任务永久回不到 active | D7 条件化 spawn；D7a 作用域定死为任务，`/approvals` 列全部未解决条目 |
| B-2 | 幂等键选了"预授权已存在"，挡得住多写一行、挡不住多跑一次 | D7 改为条件更新 `resolved_at IS NULL` 做唯一判据 |
| B-3 | `202 {run_id}` 造不出来：`run()` 内部才分配运行行，`spawn` 返回的是内部任务号 | D8 改返回任务标识 + 按任务详情轮询；spawn 失败如实报告 |
| B-4 | 路由顺序修好后，**拼错的子路径**仍落 SPA 兜底返回 200 HTML | D6 加 catch-all JSON 404 + 独立 scenario |
| 🟡 | 测试缝要动真实 `web/dist`，并行会互相踩 | D6 加引擎 `spa_dist_dir()`（**E13**），测试 monkeypatch |
| 🟡 | 手动 `cron_run` 的 needs_approval 不暂停任务，永久阻塞激活判定 | D7c 一并修 |
| 🟡 | 三处运行路径各写一遍，投递与暂停已出现差异 | D7d 抽 `run_job_now(job)` |
| 🟡 | 飞书专用实例会被误报成"采集未生效" | D0 三分态 |
| 🟡 | `level_ok` 若为启动快照就恒真 | D0 实时算 |
| 🟡 | `Runner.last_preauth` 是跨调用共享字段，读了会串用户 | D7b 只读 `job.preauth` |
| 🟡 | 既有 `notifications` 规格里同样写着错的会话键 | 追加一份 `notifications` delta（MODIFIED） |

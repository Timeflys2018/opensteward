# Tasks

## 1. 存储层

- [x] 1.1 `src/opensteward/status/store.py`：`StatusStore` 复用 `~/.opensteward/opensteward.db`，
      自开连接并显式 `PRAGMA foreign_keys=ON`、`busy_timeout=2000`；`init()` 幂等，
      只 `CREATE TABLE IF NOT EXISTS`（`approval_events`、`job_denials`），不动 P2 三张表。
- [x] 1.2 `approval_events`：列含 `owner_key`／`conv_id`／`channel`／`tool_name`／`decision`／
      `decided_by`／`elapsed_ms`／`created_at`；查询 `list_events(owner_key, limit)` 按时间倒序。
- [x] 1.3 `job_denials`：`(id, run_id, job_id, tool, target, description, approvable, created_at,
      resolved_at, resolution)`，`CHECK (approvable = 0 OR (target IS NOT NULL AND target <> ''))`
      + `UNIQUE(run_id, tool, target)` 把去重下沉到库层。`list_unresolved(job_id)` 是**任务维度**；
      `resolve()` 是条件更新（`WHERE id=? AND resolved_at IS NULL`）并返回受影响行数。
- [x] 1.4 待批口径：`pending_jobs(owner_key)` = 任务 `paused` 且存在未解决 denial；
      `/approvals` 对每个任务列出其**全部**未解决条目（不只最新 run 的），否则较早条目永远清不掉。
- [x] 1.5 单测：幂等建表、级联随任务删除、`resolved_at` 过滤、孤儿通知不出现在结果里。

## 2. 审计落库

- [ ] 2.1 `src/opensteward/status/audit_sink.py`：`ApprovalAuditHandler(logging.Handler)`，
      只接受 `event == "tool_approval_decision"`；解析失败/字段缺失静默忽略。
      另按 `decided_by` 白名单收：只有 `{user, auto:timeout, auto:no-hook}` 进 Activity 时间线，
      其余自动判定（`auto:not-gated`/`auto:read-only`/`auto:yolo`/`auto:bash-smart-read`）
      不落时间线（可落库但查询排除，或直接不落——实现时二选一并写清）。
- [ ] 2.2 归属：只收 `channel == "web"` 且 `conv_id` 匹配 `web:<owner>:<rest>` 的行，
      取中段为 `owner_key`；取不到 → 丢弃（spec「审计行必须按归属过滤」）。
- [ ] 2.3 异常隔离：写库异常捕获后 warning，绝不再抛回原 logger（spec「审计落库不得影响审批判定」）。
- [ ] 2.4 `install(store)`：先移除同类旧 handler（幂等），再挂到 `zeyi.audit.tool_approval`，
      **在 logger 上** `setLevel(INFO)`（设 Handler 上无效）；返回是否达到可记录级别。
- [ ] 2.5 安装时机：放在 `on_startup`（E12 已提供），晚于 uvicorn 的日志配置。
- [ ] 2.6 采集器状态：`collector_status()` → `{installed, level_ok, last_row_at, web_rows,
      non_web_rows, dropped}`；`level_ok` 每次用 `logger.getEffectiveLevel()` **实时算**，
      不用安装快照；`dropped` 注明"本次启动以来"。
- [ ] 2.7 单测：合法/非法/非目标事件、飞书行丢弃、缺归属丢弃、库异常不影响调用方、
      重复安装不重复落库、`dropped` 计数递增。

## 3. 被拒动作结构化

- [ ] 3.1 `src/opensteward/scheduling/approval.py`：除 `denied: list[str]` 外另记
      `denials: list[{tool, target, description}]`；`target` **只取**命中 `_TARGET_FIELDS`
      的原始参数值，不为空时 `approvable=True`，否则 `False`。不得取父目录或命令头部。
- [ ] 3.2 `src/opensteward/scheduling/runner.py`：`needs_approval` 分支把结构化 denials
      写进 `job_denials`（保留既有 `denied` 字符串行为，P2 断言不变）。
      注意 `RunOutcome`/`denied` 的形状不许改，P2 的断言只看字符串列表。
- [ ] 3.3 单测：一次运行拒两个动作 → 两行；空目标 → `approvable=False`；
      工具名为 `*` 的预授权条目仍被丢弃；`denied` 字符串格式不变。

## 4. 共享调度计算

- [ ] 4.1 `src/opensteward/scheduling/schedule.py`：新增 `resume_due(job, *, now)`，
      返回下次运行时间或 `None`（一次性任务已过期）。注释写清它与调度器
      `_after`/`runs_to_backfill` 的区别：活跃任务停机错过仍会补跑一次，暂停后恢复的
      过期一次性任务拒跑，两者不冲突。
- [ ] 4.2 `src/opensteward/tools/cron.py` 的 `CronResume` 改调它；已过期时返回错误文案，
      不再把过去时刻算成立刻跑（既有 bug 修复）。
- [ ] 4.2b 抽 `run_job_now(job)` 给三处共用：调度器到期运行、面板批准重跑、手动 `cron_run`；
      让手动 `cron_run` 得到 `needs_approval` 时也把任务置 `paused`（今天只有调度器路径会），
      否则 denial 写进去了、待批口径却看不到它，且永久阻塞"转 active"。
- [ ] 4.3 单测：`every`/`daily`/`once` 三种；`once` 过期 → `None`；与面板路径同值。

## 5. HTTP 面

- [ ] 5.1 `src/opensteward/status/routes.py`：`APIRouter(prefix="/api/status")`，
      用引擎 `get_current_user`；全部 `async def`。
- [ ] 5.2 `GET /jobs`、`GET /jobs/{id}`、`GET /activity`、`GET /approvals`。
- [ ] 5.3 `POST /jobs/{id}/pause|resume|delete`（删除返回 204）。
- [ ] 5.4 `POST /approvals/{denial_id}/approve` → 202 `{job_id, accepted_at}`
      （**返回任务标识**：`run()` 内部才分配运行行，`spawn` 返回的是内部任务号，拿它当运行标识
      用户查不到任何东西）；`POST /approvals/{denial_id}/deny` → 200。
- [ ] 5.5 批准语义（顺序即语义）：
      ① `resolve('approved')` 条件更新，`rowcount==0` 说明已处理过 → **直接返回 200，不 spawn**（幂等唯一判据）；
      ② 追加 preauth（已存在则跳过，第二道防线）；
      ③ 若任务**再无未解决条目** → `set_status('active')` + `set_next_due(resume_due(...))`，
      并 `run_job_now(job)` + `scheduler.wake()`；**仍有未解决条目则不重跑**；
      ④ 预授权只读 `job.preauth`，**绝不读** `Runner.last_preauth`（跨调用共享，会串用户）。
      不可结构化批准 → **409**。越权 → **404**。spawn 抛错 → 503 并如实说明。
- [ ] 5.6 `src/opensteward/app.py`：抽出 `_assemble()`；`include_router` **之后**用
      `app.router.routes[:] = <其它> + <spa 挂载>` 原地重排（不 pop/append）；`spa` 挂载 0 个是合法、
      1 个常态、多于 1 个报错；在 status router 末尾挂 catch-all 返回 **JSON 404**（拼错子路径
      不许落 SPA 兜底）；`app.state` 挂 store / scheduling runtime / task_manager；
      `create_app` 与 `serve` 共用；`channels.web.enabled` 为假时不挂路由。

- [ ] 5.6b `src/zeyi/app.py`：新增模块级 `spa_dist_dir()`（**E13**），`create_app` 内改调它。
      这是给测试留的缝，避免测试去覆盖真实的 `web/dist`。
- [ ] 5.7 单测：401 / 404 / 409 / 202 / 幂等（连点两次只一次运行）/ 字段白名单。
- [ ] 5.8 **真实 app 挂载顺序测试**：monkeypatch `spa_dist_dir()` 指向临时假 SPA 目录 →
      `create_app_ext` → 断言三件事：无令牌 `GET /api/status/jobs` 是 401 + JSON；
      `GET /api/status/jobz`（拼错）是 **JSON 404**，不是 200 + HTML；路由表末位是 spa 挂载。

## 6. 前端

- [ ] 6.1 `web/src/hooks/useStatus.ts`：四类数据拉取、15s 轮询、visibility 门控、
      写后立即重取。
- [ ] 6.2 `web/src/components/StatusPanel/`：右滑外壳、遮罩、Esc（honor `defaultPrevented`）、
      焦点陷阱与归还。
- [ ] 6.3 Upcoming：任务行、估算标注、展开运行历史、暂停/恢复/删除（删除二次确认）。
- [ ] 6.4 Approvals：待批列表、逐条批准/不批准、任务当前预授权清单、409 专门文案、空状态。
- [ ] 6.5 Activity：分段时序（运行/通知/前台判定）、采集器状态、点条目跳转、空态区分。
- [ ] 6.6 Identity：名字与头像、改名与换头像起草聊天消息。
- [ ] 6.7 左图标栏：Chat 与身份两个入口；`ui.ts` 里加面板开关；`Cmd+\` 仍控制会话列表。

## 7. 验证

- [ ] 7.1 `pytest tests/unit tests/integration -m "not e2e"` 与 `/tmp/baseline.txt` 双向差集为空。
- [ ] 7.2 `mypy src/opensteward` 干净；`ruff check` 逐文件干净；`npx tsc --noEmit` 与 `npm run build` 通过。
- [ ] 7.3 真机 CDP：断页 → 任务到点 → 重连看到结论原文；面板批准 → 结论回到会话且任务恢复调度；
      删任务后 `cron_list` 同步消失；390px 无横向滚动；流式中开面板不打断。
- [ ] 7.4 `openspec validate --strict` 通过；4-slot 复核到最后一轮 0 🔴；归档 + 报告。
- [ ] 7.5 `AGENTS.md` 的 E 表加 E13 一行（改引擎必须登记，否则表与代码不符）。
- [ ] 7.6 改 `src/opensteward/scheduling/scheduler.py` 的审批请求文案：「回复同意后……立即补跑一次」
      在条件化之后不再成立，改成"若无其它待批动作则恢复并补跑"。
- [ ] 7.7 归档时确认 `scheduling` 与 `notifications` 两份 delta 都已合并（会话键统一为
      `web:{owner}:cron:{job_id}`），并删掉 delta 里会被丢弃的 `## Purpose` 段之外的无效文本。

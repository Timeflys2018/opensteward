# OpenSteward P2 报告：定时任务

- 变更：`openspec/changes/archive/2026-12-06-p2-scheduling/`（已归档；生效规格见 `openspec/specs/scheduling/` 与 `openspec/specs/notifications/`）
- 日期：2026-12-06
- 环境：macOS arm64 / Python 3.12.9 / 真实模型 `deepseek/deepseek-v4-pro`

## 1. 结论

产品承诺"关掉页面、过一会儿回来，结果已经在那儿"——P2 把它做出来了，并且**在真机上验过**：
45 秒后到期的任务由运行中的服务自己发现并执行，模型跑 `bash date` 拿到真实输出，
结论写进目标会话，期间没有任何页面打开。

同时抓到 3 个缺陷，其中 2 个只在真机上才会现形：

| # | 缺陷 | 严重度 | 状态 |
|---|---|---|---|
| D1 | `cron_run` 永远回"没有可用的执行器"——工具在注册时捕获 `runner`，那时它还是 `None` | **should-fix** | 已修（晚绑定）+ 回归测试 |
| D2 | 文档断言"P2 落地 `cron_*` 后 18 个技能转可用"是**错的** | should-fix（文档失真） | 已更正为实测：8 个技能提到 cron，**0 个**仅差 cron，翻转数为 **0** |
| D3 | 真机才发现 `write` 不能写出任务 workspace——预授权只放开审批，不放开沙箱 | 产品边界（非缺陷） | 记录在报告；模型自己发现并如实说明 |

## 2. 语义边界（写进规格，也写进提示词）

- **轮询不是监听**：到点看一眼，两次检查之间的变化会漏。真机核对过——问"是不是一变就通知"，
  模型答"定时任务是轮询，不是监听……变了又变回去就彻底漏掉了"。
- **运行历史才是真相**：问"跑了吗/结果如何"按 `cron_runs` 回答，不按调度表推测。
- **补跑只补一次**：停机期间错过多次，恢复后跑一次、其余记 `missed`，不补发积压。
- **任务自我暂停**：审批未命中、连接器掉线等会让它暂停，`cron_status` 必须能直接说"为什么停了"。
- **Web 端不宣称浏览器推送**：范围是"回到页面能看到"；真正的离线提醒由飞书承担。

## 3. 交付物

| 文件 | 内容 |
|---|---|
| `src/opensteward/scheduling/store.py` | `opensteward.db`（WAL）：`cron_jobs` / `cron_runs` / `notifications`；独立于引擎会话库与记忆库 |
| `src/opensteward/scheduling/schedule.py` | `every`/`daily`/`once` 三种人话表达式、`next_due`、`runs_to_backfill` |
| `src/opensteward/scheduling/approval.py` | `JobApprovalHook`：任务级预授权，只产出 `approve`/`deny` |
| `src/opensteward/scheduling/runner.py` | `JobRunner`：`web:{owner}:cron:{job}` 会话里跑一次，只交结论 |
| `src/opensteward/scheduling/notify.py` | 先落库再推送；`metadata.source='cron'` 让前端能区分来源 |
| `src/opensteward/scheduling/scheduler.py` | 睡到最近到期、可唤醒、每轮取锁单飞 |
| `src/opensteward/tools/cron.py` | 十个 `cron_*` 工具；用户身份在 `execute` 时从上下文取 |
| `src/opensteward/app.py` | `SchedulingRuntime` + `on_startup` 装配，循环交给 `TaskManager` |
| `src/zeyi/app.py` | **E12**：`AppExtensions.on_startup` 钩子 |
| `web/src/{types,useChatSocket,MessageBubble}` | `chat.notify` 处理与"来自后台任务"标识 |

## 4. 证据

### 4.1 单元与集成（74 条新增）

| 文件 | 条数 |
|---|---|
| `test_opensteward_cron_store.py` | 7 |
| `test_opensteward_cron_schedule.py` | 22 |
| `test_opensteward_job_approval.py` | 9 |
| `test_opensteward_job_runner.py` | 6 |
| `test_opensteward_cron_tools.py` | 13 |
| `test_opensteward_notifications.py` | 14 |
| `test_opensteward_scheduler_wiring.py` | 3 |

全量：**3579 passed / 10 failed（既有）/ 34 skipped**，与基线双向差集为空；
`mypy src/opensteward` 28 文件 0 error；`ruff` 干净；前端 `tsc` 与 `vite build` 通过。

### 4.2 真机（真模型）

| 场景 | 结果 |
|---|---|
| 45 秒后到期 → 关页面等它跑 | `cron_runs` 记 `ok`，结论 `14:33:56` 写进 `web:admin:main`；期间无页面打开 |
| 无预授权的 `write` | `needs_approval`、任务暂停、原因写明 `write path=…`，**文件确实没写** |
| 批准（`cron_update` 加预授权）+ `cron_run` | 立即补跑成功，`wrote 5 bytes`，文件真存在于 `~/.opensteward/workspaces/cron_admin/probe.txt` |
| 问"是不是一变就通知" | 答"轮询不是监听"，并主动指出"我这边没看到你说的那个任务" |
| `cron_*` 注册后的技能翻转 | **0**（更正文档：8 个技能提到 cron，没有一个仅差 cron；真正翻转靠 P3 的 `browser_*`，实测 60→42） |

## 5. 已知问题（PEF）

| # | 问题 | 影响 | 计划 |
|---|---|---|---|
| P1 | 会话列表的未读标记未做 | 后台结论到达时只有会话内可见 | 下一轮补（数据已具备：`notifications` 表） |
| P2 | 预授权粒度为"工具 + 目标字符串" | 极端情况下同目标不同参数仍需人工判断 | 按设计如此（确认只覆盖用户点名的动作） |
| P3 | `write` 受 workspace 沙箱限制 | 后台任务写不到 workspace 之外 | 有意为之；需要用 `bash` 时由用户显式预授权 |
| P4 | 飞书投递未接 | 真正的离线推送尚缺 | 与 p1-connectors 的飞书真机一起做 |

## 6. 复现命令

```bash
.venv/bin/python -m pytest tests/unit/test_opensteward_cron_*.py tests/unit/test_opensteward_job_*.py \
  tests/integration/test_opensteward_notifications.py tests/integration/test_opensteward_scheduler_wiring.py -q
openspec validate p2-scheduling --strict
```

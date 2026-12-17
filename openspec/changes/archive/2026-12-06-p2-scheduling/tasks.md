# Tasks

依赖顺序：1（存储）→ 2（调度语义与到期计算）→ 3（执行器 + 审批钩子）→ 4（10 个工具）→ 5（通知与 `chat.notify`）→ 6（装配与生命周期）→ 7（真机）→ 8（文档与归档）。

`cron_*` 工具一旦注册，P1 的 18 个依赖 `cron.*` 的技能会**自动**从不可用翻过来——这是 D4 "实际级别跟注册表走"的验收点，不是额外工作。

## 1. 存储

- [x] 1.1 先写失败测试 `tests/unit/test_opensteward_cron_store.py`：①建任务后读回所有字段（正文、调度、时区、状态、投递目标、预授权）；②ID 稳定：同一任务多次读到的 ID 相同，更新不换 ID；③`cron_runs` 追加式写入，最新在最后且可按任务倒序取；④`notifications` 先落库：写入失败时不得报告成功；⑤并发写不丢（WAL + 事务）；⑥打开不存在的库自动建表。验证：六条先红
- [x] 1.2 实现 `src/opensteward/scheduling/store.py`：`SchedulingStore(path)`，表 `cron_jobs`/`cron_runs`/`notifications`，`PRAGMA journal_mode=WAL`、`foreign_keys=ON`；全部读写走参数化 SQL。验证：1.1 转绿
- [x] 1.3 数据根与迁移：库固定在 `settings.data_root/opensteward.db`，建表用 `CREATE TABLE IF NOT EXISTS`；不碰引擎的会话库与记忆库。验证：一条断言"引擎会话库未被创建/修改"

## 2. 调度语义

- [x] 2.1 先写失败测试 `tests/unit/test_opensteward_cron_schedule.py`：①`every: 5m`/`daily: 07:30`/`once: <iso>` 三种表达式的下次到期计算（含时区）；②`daily` 跨日、跨时区偏移；③过去时间的一次性任务 → 立即到期一次后完成；④重启补跑：错过多次只补跑一次，其余标 `missed`；⑤`cron_pause` 后不再到期，`cron_resume` 重算。验证：五条先红
- [x] 2.2 实现 `src/opensteward/scheduling/schedule.py`：解析 + `next_due(job, now)` + 补跑判定（容忍窗口）。验证：2.1 转绿

## 3. 执行器与后台审批

- [x] 3.1 先写失败测试 `tests/unit/test_opensteward_job_approval.py`：①命中预授权（工具名 + 目标约束）→ 放行；②未命中 → 拒绝且状态 `needs_approval`；③预授权只覆盖点名的目标（同一工具不同目标不放行）；④不存在"全部放行"分支（喂 `*` 也不放行，除非显式点名）。验证：四条先红
- [x] 3.2 实现 `src/opensteward/scheduling/approval.py`：`JobApprovalHook`（实现引擎的审批钩子协议）。验证：3.1 转绿
- [x] 3.3 先写失败测试 `tests/unit/test_opensteward_job_runner.py`：①用 `cron:{user}:{job_id}` 会话跑一次并拿回结论；②运行失败时 `cron_runs` 记 `failed` 与原因；③审批未命中记 `needs_approval` 并发起审批请求；④结论只包含最终文本，不含工具明细；⑤同一 job 第二次运行复用会话。验证：五条先红
- [x] 3.4 实现 `src/opensteward/scheduling/runner.py`：`JobRunner.run(job)`，串起"取会话 → 调引擎 → 写 runs → 返回结论"。验证：3.3 转绿

## 4. 十个工具

- [x] 4.1 先写失败测试 `tests/unit/test_opensteward_cron_tools.py`：①`cron_add` 返回稳定 ID 并把预授权/投递目标写进库；②`cron_list` 只列本人任务；③`cron_view` 含正文、调度、状态、下次到期；④`cron_update` 改正文/调度后 ID 不变且重算到期；⑤`cron_remove` 后 `cron_view` 明确"不存在"；⑥`cron_run` 立即跑一次并返回运行 ID；⑦`cron_runs` 按时间倒序且含状态与结论摘要；⑧`cron_status` 回答"为什么停了"；⑨`cron_pause`/`cron_resume` 改变到期；⑩非本人任务一律拒绝。验证：十条先红
- [x] 4.2 实现 `src/opensteward/tools/cron.py` 的十个工具类并注册进 `register_product_tools`。验证：4.1 转绿
- [x] 4.3 验证技能翻转（实测结果与预期相反，已按实测更正）：真导出上注册 `cron_*` 后，不可用**仍是 60**，翻转数为 **0**。原因：提到 `cron.*` 的只有 8 个技能（不是 18），且每一个都同时依赖 `browser.*`/`map.*` 等其他缺失工具——没有任何技能"只差 cron"。真正会带来大面积翻转的是 P3 的 `browser_*`（实测进表后不可用 60→42）。这条不再作为 `cron_*` 的验收项，改为记录事实

## 5. 通知与 `chat.notify`

- [x] 5.1 先写失败测试 `tests/integration/test_opensteward_notifications.py`：①结论先写会话存储再推送（用假连接记录顺序）；②写入失败不推送且运行历史记投递失败；③通知带任务标识；④目标会话没有连接时不报错，事后能读到。验证：四条先红
- [x] 5.2 实现通知投递：`src/opensteward/scheduling/notify.py`；引擎侧新增服务端事件 `chat.notify` 与"按会话推送"入口（引擎改动，登记 E 表 E12）。验证：5.1 转绿
- [x] 5.3 前端：后台任务消息样式 + 会话未读（`web/src`）。验证：真机截图

## 6. 装配与生命周期

- [x] 6.1 先写失败测试 `tests/integration/test_opensteward_scheduler_wiring.py`：①启动后调度循环在跑且只跑一个；②新增任务能唤醒循环（不必等固定间隔）；③关闭时循环被取消、无残留任务；④多 worker 时用锁保证单飞（无 Redis 时退化为单机）。验证：四条先红
- [x] 6.2 实现 `src/opensteward/scheduling/scheduler.py` + `app.py` 装配（`TaskManager.spawn` + 锁 + 关闭清理）。验证：6.1 转绿

## 7. 真机验证（真模型）

- [x] 7.1 **核心验收**：创建一个 1 分钟后的任务（检查某网页/某条命令），**关掉页面**，等它跑完；重新打开页面 → 目标会话里有结论消息、会话列表有未读；`cron_runs` 有对应记录。留证到 `/tmp/opensteward-p2/`
- [x] 7.2 重启存活：创建任务 → 重启服务 → `cron_list` 仍列出、下次到期正确
- [x] 7.3 审批链路：建一个需要副作用动作且未预授权的任务 → 运行以 `needs_approval` 收尾并发出审批请求 → 批准 → 立即补跑一次
- [x] 7.4 语义文案：问"是不是一有变化就通知我"，回答必须是"到点看一眼"，不许承诺实时监听
- [x] 7.5 技能翻转实测：问"现在有哪些技能可用"，对比 P1 的 5/2/60，确认 `cron` 族翻档

## 8. 文档与归档

- [x] 8.1 `docs/reports/2026-12-06-p2-scheduling.md`：语义边界、证据分层、缺陷清单、复现命令
- [x] 8.2 `AGENTS.md` 补调度小节（库位置、轮询语义、预授权边界）；设计文档登记引擎改动 E12
- [x] 8.3 全量回归 + ruff + mypy → `openspec validate p2-scheduling --strict` → 归档

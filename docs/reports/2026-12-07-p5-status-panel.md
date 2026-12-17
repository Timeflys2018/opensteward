# P5 报告：状态面板

- 日期：2026-12-07
- 变更：`p5-status-panel`（已归档），新增 `status-panel` 16 条需求，修改 `scheduling`、`notifications` 各 1–2 条
- 引擎改动：**E13**（`spa_dist_dir()`，一行测试缝）

## 一句话

P2/P3/P4 都交付了"用户不在场时也在工作"的能力，但用户没有任何地方能核实它做了什么。
这块面板补的就是这条落差：**跑了吗、待批什么、我定了什么**，三个问题各一个分页。

## 交付

| 面 | 内容 |
|---|---|
| 数据 | `approval_events`（引擎已发出的审计行落库）、`job_denials`（结构化被拒动作） |
| 接口 | `GET /api/status/{jobs,jobs/{id},activity,approvals}`；`POST .../pause\|resume\|delete\|approve\|deny` |
| 界面 | 右侧抽屉，四个分页 Activity / Approvals / Upcoming / Identity；`Cmd+J` 开关 |
| 引擎 | E13：`spa_dist_dir()`，让"路由顺序"这条测试不去动真实的 `web/dist` |

## 三个只有真机才会暴露的缺陷

这三个都不是设计缺陷，是**实现与真实运行环境对不上**：

1. **路由被 SPA 挂载吃掉。** 引擎在 `create_app` 最后一步 `mount("/")`，Starlette 按注册顺序
   匹配、`Mount("/")` 吃一切前缀。拿到 app 之后再 `include_router`，`GET /api/status/jobs`
   返回的是 `index.html` 加 200。更糟的是 `web/dist` 在 `.gitignore` 里——没构建过的环境
   挂载被跳过，**单测全绿，只有真实部署挂**。修法：先 include，再把 `spa` 挂载原地挪到
   路由表末尾；并加 catch-all 让拼错的子路径也回 JSON 404（否则症状一模一样）。
2. **`cron_scheduler` 我写成了 `scheduler`。** 于是 202 正常返回、什么都没跑，用户会一直等
   一个不会来的结论。现在拿不到组件直接 503，不再静默受理。
3. **`active` 标成"运行中"是误导。** 它的意思是"会按调度继续跑"，不是"此刻正在跑"。
   这块面板最不该犯的就是这种误读，已改成"已启用"。

## 4-slot 审查：三轮

| 轮 | 结论 | 主要发现 |
|---|---|---|
| 一 | NOT READY（5 🔴） | 路由遮蔽；后台判定根本没有审计行（"覆盖前后台"是错的）；批准后任务永久停摆；空目标等于整个工具永久放行；待批列表永不消空 |
| 二 | NOT READY（4 🔴） | 部分批准也会重跑（跑出一轮注定被拒的结果）；幂等键选成 preauth（挡多写一行、挡不住多跑一次）；`202 {run_id}` 在当前代码里造不出来；拼错子路径仍落 SPA |
| 三 | NOT READY（2 🔴） | 同一批修订只改到一半：design D5 的取数口径没跟着改；既有 `scheduling` 里「批准后补跑」仍是无条件的 |
| 复核 | 0 🔴 | B-2/B-4 的修法经实测成立（CAS 并发只一个赢家；路由行为逐条核对） |

**第一轮最有价值的一条**：我原本以为"审计行已经把判定全量吐出来了，产品层接住即可"，
实际后台（cron）的判定**一行都没有**——`AgentRunnerDeps.audit_logger` 在调度器那条路径上
是 `None`，产品层的钩子也不持审计器。省下的"引擎零改动"是拿掉后台覆盖换来的，
而原设计没有承认这笔交易。现在 Activity 的范围写死在界面与规格里：**前台判定 + 后台运行 + 通知**，
后台的逐动作结果体现在运行记录与待批列表里。

## 真机证据

```
无令牌 GET /api/status/jobs            → 401 JSON  （不是 200 的 index.html）
拼错 GET /api/status/jobz              → 404 JSON
批准空目标条目                          → 409（拒绝，不写入空预授权）
批准唯一一条                            → 202，2 秒内产生新运行（ok，结论 00:03:23）
                                        → 结论以通知投递到 web:admin:main
                                        → 任务转 active，next_due 按原调度重算
连点两次批准                            → 两次 202，只有一条预授权、只跑一次
还有其它未解决时批准                     → 任务仍 paused，不重跑
拒绝最后一条                            → 待批清空
面板（真实登录）                         → 四个分页、范围声明、估算标注、真实结论原文
390px                                  → 面板整宽 390，无横向滚动
```

## 校验

```
pytest tests/unit tests/integration -m "not e2e"  → 3721 passed / 10 failed（既有）/ 34 skipped
comm 双向差集                                     → 空
mypy src/opensteward                                 → 41 files, 0 error
ruff / tsc / npm run build                        → 干净
openspec validate --all --strict                  → 16 passed
```

新增测试 100 条（存储 25、审计 15、结构化拒绝 6、接口 29、路由顺序 7、既有 18 条扩展），
每条关键不变量都做了 RED 铁证：改坏实现 → 测试真红 → 还原 → 真绿。

## 已知边界与后续

| 项 | 说明 |
|---|---|
| 飞书的判定不进 Activity | 飞书用审计行的 `channel` 排除。它的审批卡本身就是它的界面，混进来只会产生"无法归属"的行。飞书专用实例会显示"本实例没有网页前台判定"，与"采集未生效"分开 |
| 后台逐动作放行不进时间线 | 预授权命中逐条记录会淹没 Activity；改为在 Approvals 里展示"当前预授权清单"，让累积的放行范围可见 |
| 批准后"触发了但没跑起来" | 前端在受理后 30 秒仍无新运行行时提示"未确认触发"，不无限等待（spec 有独立需求） |
| 深色主题次级文字对比度 | 全站 `--c-text-secondary` 在深色下约 4.09:1，低于 AA 的 4.5。面板里已把**内容**改用主墨色，但这个 token 本身是既有问题，需要单独一次修复 |
| `JobRunner.run` 没传 `user_id` | P2 既有缺陷：任务内部调 `cron_*` 时 `context.user_id` 为空，`cron_list` 在自己的任务里会列出 0 个任务。面板按 `cron_jobs.user_id` 查不受影响。属后续项 |

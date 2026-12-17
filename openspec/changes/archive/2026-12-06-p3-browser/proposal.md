# Proposal

## Why

P1/P2 之后，产品能对话、能记忆、能定时盯事——但**不能在网页上办事**。这是"主动智能"的最后一块：67 个外部技能里 41 个的主流程依赖 `browser.*`，今天是不可用级别（实测不可用的 60 个里，`browser` 是 41 个的主因）。

具体缺口：

1. **工具面里没有任何浏览器能力**。没有 `browser_*`，技能里"打开这个网站、找到这个表单、填完提交"的步骤全部走不通，模型只能建议用户自己去点。
2. **没有可复现的取证方式**。网页上的操作必须能截图留证，否则"我提交了"和"我以为我提交了"分不清。
3. **副作用没有审批边界**。提交表单、登录、结账都是不可撤销的动作，必须走审批；而审批链路的 blocker（E11）在 P1 已修，正好可以接。

## What Changes

- **新增 CDP 驱动层**（`src/opensteward/browser/`）：**不引入新依赖**，用系统 Chrome 的 DevTools 协议。
  - 惰性启动一个 headless Chrome（独立 profile 在数据根下，`--remote-debugging-port` 绑回环），进程退出时关闭。
  - 提供 `navigate` / `evaluate` / `screenshot` / `click` / `type` / `get_text` / `list_pages` 原语，全部带超时与可读错误。
- **新增 6 个工具**（与设计 §8 对齐）：`browser_browse`（打开并返回标题与正文摘要）、`browser_open`（切到指定页/新开）、`browser_search`（在页内检索并返回命中片段）、`browser_find`（按选择器找元素并返回其可见文本）、`browser_windows`（列出标签页）、`browser_screenshot`（截图存数据根并返回路径）。
- **副作用走审批**：`browser_click`/`browser_type` 这类会改页面状态的动作用 `side_effect=True`，命中 `tools_requiring_approval` 时走既有审批层；后台任务则用 P2 的任务级预授权。
- **验证码与二次验证**：截图并把控制权交回用户，不在无头环境里硬猜。

## Impact

- 受影响规格：新增 `browser`。
- 受影响代码：`src/opensteward/browser/`（新增：`driver.py` 驱动、`session.py` 进程与页面管理）、`src/opensteward/tools/browser.py`（新增 6 个工具）、`src/opensteward/app.py`（装配与关闭）。
- 不受影响：`src/zeyi/` **零改动**（CDP 走 HTTP + WebSocket，与引擎无关）。
- 技能面：`browser_*` 一旦注册，依赖它们的技能会**自动**翻档（这是 P2 报告里"真正带来翻转的是 browser 族"的兑现点）。

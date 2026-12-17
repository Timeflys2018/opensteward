# Tasks

全部落在 `src/opensteward/`；`src/zeyi/` 零改动（CDP 走 HTTP + WebSocket，与引擎无关）。

## 1. 驱动层

- [x] 1.1 先写失败测试 `tests/unit/test_opensteward_cdp.py`：①命令 id 严格递增且响应按 id 配对；②请求超时 → 抛可读错误（含方法名）；③CDP 返回 `{"error": {...}}` → 映射成含原始 code/msg 的异常；④`captureScreenshot` 的 base64 能落成合法 PNG；⑤连接断开时给出可读错误而不是 `KeyError`。用**假 CDP 通道**（可编程 ws 替身），不碰真浏览器。验证：五条先红
- [x] 1.2 实现 `src/opensteward/browser/driver.py`：`CDPSession.call(method, params, timeout)`、事件分发、错误映射。验证：1.1 转绿

## 2. 浏览器进程与页面

- [x] 2.1 先写失败测试 `tests/unit/test_opensteward_browser_session.py`：①惰性启动——构造后不启动，首次用时才启动；②端口取回环随机、从 `/json/version` 确认；③同一实例复用（第二次调用不重复启动）；④关闭后进程被终止；⑤找不到浏览器可执行文件 → 可读错误 + 指出配置项。验证：五条先红
- [x] 2.2 实现 `src/opensteward/browser/session.py`：`BrowserSession`（启动/复用/关闭、profile 在数据根、截图目录与保留上限）。验证：2.1 转绿

## 3. 六个只读工具

- [x] 3.1 先写失败测试 `tests/unit/test_opensteward_browser_tools.py`：①`browser_browse` 返回标题/最终 URL/正文，超长截断并标注原长度；②非法 URL → 可读错误；③`browser_open` 新开与切换；④`browser_search` 命中/未命中都给出范围；⑤`browser_find` 命中返回可见文本，未命中明确说"没找到"；⑥`browser_windows` 列出多个标签页并标活动页；⑦`browser_screenshot` 返回路径且文件是 PNG；⑧六个工具都标记无副作用；⑨工具在未启动时触发惰性启动。验证：九条先红
- [x] 3.2 实现 `src/opensteward/tools/browser.py` 六个工具并注册进 `register_product_tools`。验证：3.1 转绿
- [x] 3.3 截图保留上限：超过 N 张删最旧（默认 50）。验证：一条断言"写入 51 张后最旧的被删"

## 4. 装配与生命周期

- [x] 4.1 装配：`app.py` 构造 `BrowserSession` 注入工具；关闭时随生命周期 terminate（走 `on_startup` 注册的清理，或 shutdown 钩子）。验证：`browser_windows` 真机可用
- [x] 4.2 技能翻转实测：`OPENSTEWARD_TEST_EXPORT` 门控，注册 `browser_*` 后不可用数从 60 降到 ~42。验证：贴实测分布

## 5. 真机验证

- [x] 5.1 真 Chrome + 本机表单页：`browser_browse` 打开 → `browser_find` 找到输入框 → 填入 → 提交 → `browser_screenshot` 留证。贴真实输出与截图路径到 `/tmp/opensteward-p3/`
- [x] 5.2 关闭产品后确认没有残留 Chrome 进程
- [x] 5.3 真服务对话里问"帮我看看这个网页写了什么"，核对回答与页面内容一致

## 6. 文档与归档

- [x] 6.1 `docs/reports/2026-12-07-p3-browser.md`：方案取舍（为什么不用 Playwright）、证据分层、缺陷清单
- [x] 6.2 `AGENTS.md` 补浏览器小节；设计文档登记"首版只读、写入留 P3.1"
- [x] 6.3 全量回归 + ruff + mypy → `openspec validate p3-browser --strict` → 归档

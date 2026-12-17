# Design

## 0. 事实基线（本机实测）

| # | 事实 | 证据 |
|---|---|---|
| G1 | Python `playwright` **没有安装** | `import playwright` → `ModuleNotFoundError` |
| G2 | 系统有 Chrome 158，且 CDP 可用 | 以 `--headless=new --remote-debugging-port=9333` 启动，`/json/version` 返回 `Chrome/158.0.8127.108`、`Protocol-Version 1.3` |
| G3 | 导航 / 取值 / 截图 / 表单输入**全通** | 探针实测：`Page.navigate` → `Runtime.evaluate` 取到标题；`Page.captureScreenshot` 返回合法 PNG（7947 字节，`\x89PNG` 头）；`document.getElementById('q').value='hello'` 读回 `hello` |
| G4 | 本机已下载 Playwright 的 chromium（远端 MCP 用的），但产品侧没有 Python 包 | `~/Library/Caches/ms-playwright/` 有 `chromium-1255` 等；`pyproject.toml` 无 playwright 依赖 |
| G5 | 技能面里 `browser` 是最大的一块缺口 | P2 实测：不可用 60 个中 `browser` 是 41 个的主因；browser 族进表后不可用降到 42 |
| G6 | 审批链路的 blocker 已在 P1 修好 | E11：`web_session_id` 两处共用，真机审计从 `deny/auto:timeout/60000` 变为 `approve/user/0` |

## 1. 决策

### D1 用系统 Chrome 的 CDP，不引入 Playwright

三条路都试过（G1–G4）：

| 方案 | 代价 | 结论 |
|---|---|---|
| 装 Python `playwright` | 新依赖 + 首次还要下浏览器（约 200 MB），且要管理版本与已下载缓存的对齐 | 否 |
| 复用已有的 Playwright MCP | 它是**开发工具**，不是产品运行时；把产品能力绑在一个外部 MCP 上，用户装了产品还得再装一遍 | 否 |
| **系统 Chrome + CDP** | 自己写协议层（约 300 行），零新依赖，用的就是用户机器上的浏览器 | **采用** |

代价与对策：CDP 协议是稳定接口（`Protocol-Version 1.3`），但我们只依赖极小的一组方法
（`Page.navigate` / `Runtime.evaluate` / `Page.captureScreenshot` / `Input.dispatch*`），
不追逐新特性；每条命令带超时与错误映射，协议升级只会让"某方法不存在"变成可读报错。

另外：同名 `browser_*` 的下划线映射（P1 的 `mapping.py` 已按前缀族登记）不需要改，
工具一注册，技能分级自动翻档——这是 P2 报告里"真正带来翻转的是 browser 族"的兑现点。

### D2 一个进程内一个 Chrome，惰性启动

- 首次调用任意 `browser_*` 时启动；不调用就不占内存。
- profile 落在 `<data_root>/browser/profile`，端口取回环随机空闲端口（不写死 9333，避免与开发工具的 MCP 撞）。
- 关停：产品关闭时 `terminate()` 并删掉临时 profile 里的锁文件；不在磁盘上留一个孤儿 Chrome。
- **不允许多实例**：一个进程只管理一个浏览器；`browser_windows` 列的是标签页，不是进程。

理由：每工具调用开一个浏览器会让"登录后的上下文"丢掉——而"登录后继续办事"正是要它的原因。

### D3 6 个工具的形状

| 工具 | 参数 | 副作用 | 说明 |
|---|---|---|---|
| `browser_browse` | `url`, `wait_until?` | 否（但会留下历史） | 打开 URL，返回标题、最终 URL、正文前 N 字符 |
| `browser_open` | `url?`, `page_id?` | 否 | 新开标签页或切到已有页 |
| `browser_search` | `query`, `page_id?` | 否 | 在页面文本里检索，返回命中片段与次数 |
| `browser_find` | `selector`, `page_id?` | 否 | 定位元素并返回其可见文本与属性摘要 |
| `browser_windows` | — | 否 | 列出标签页（id/标题/URL/是否活动） |
| `browser_screenshot` | `page_id?`, `full_page?` | 否 | 截图存 `<data_root>/browser/shots/<ts>.png`，返回路径与字节数 |

点击与输入不单独暴露成工具：它们必须成对出现（点开表单 → 填 → 提交），拆成工具会让模型
在中途丢上下文。**第一步只做只读 + 截图**，写入类动作走 `bash` + 脚本或后续 P3.1；
这样不会在 P3 就引入"后台点错按钮"的风险。

> 修正 proposal 里的表述：`browser_click`/`browser_type` **不在首版工具面**。它们需要
> "选择器稳定性 + 审批粒度"两件事先定清楚，留到 P3.1。首版的副作用边界靠"只读工具 +
> 截图取证"划住。

### D4 验证码与二次验证：交回用户，不硬猜

检测到 401/403、`captcha` 关键词、或页面出现二次验证表单时：截图 + 明确告知"需要你在界面上
接手"，并保留同一浏览器实例，用户接手后同一标签页继续。**不做自动过验证码**——那既不可靠，
也在道德与条款上越界。

### D5 错误要可读

CDP 的报错是 `{"code": -32000, "message": "Cannot navigate to invalid URL"}` 这种。
映射成中文可读文案并带上原始 code/msg（与 P1 飞书 CLI 同样处理）：模型据此能自己纠正参数，
用户也能看懂。

## 2. 验证策略

| 层 | 判据 |
|---|---|
| 单测 | 驱动层用**假 CDP 通道**（可编程的 ws 替身）：命令 id 递增、超时、错误映射、截图 base64 落盘；6 个工具各自的参数校验与结果格式；未启动时惰性启动一次 |
| 集成 | 用 `data:` URL 做真导航（不碰外网）：`browser_browse` 拿到标题与正文；`browser_screenshot` 产出合法 PNG；`browser_find` 命中元素；`browser_windows` 列出标签页 |
| 真机 | 真 Chrome + 一个**本机表单页**（file:// 或本地 http）：导航 → 找到输入框 → 填 → 提交 → 截图；贴真实输出与截图路径 |
| 技能翻转 | `OPENSTEWARD_TEST_EXPORT` 门控：`browser_*` 注册后不可用从 60 降到 42 左右（这是 P2 报告中已验证的预期） |

**为什么真机不用外网站**：外网站的表单随时会变、可能需要登录或验证码，用它做验收等于把
"我们能不能用"绑在"对方今天长什么样"上。本机表单页能稳定验证整条链路；外网站留给用户真实使用。

## 3. 风险

| 风险 | 处置 |
|---|---|
| 用户机器上没有 Chrome | 启动失败时明确报"找不到 Chrome，可设 `browser.executable`"，`connector_search` 同款诚实报错 |
| 端口被占用 | 取 0 让系统分配，再用 `/json/version` 确认 |
| 关闭后残留 Chrome 进程 | 生命周期里 terminate + 等待退出；一条断言"关闭后进程不在" |
| 截图堆积占满磁盘 | 存 `<data_root>/browser/shots/`，保留最近 N 张（默认 50），超出的删最旧 |
| 页面加载慢/不结束 | 导航带超时（默认 15s），失败返回可读原因而不是挂住 |
| 模型把整页正文塞进回答 | 正文默认截断（默认 4000 字符），并说明"已截断" |

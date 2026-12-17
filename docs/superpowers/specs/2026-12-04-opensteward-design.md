# OpenSteward 设计文档

日期：2026-12-04
状态：待审批（未提交）
修订：v3。v2 起 zeyi 并入本仓库、纳入独立审阅的 7 个问题；v3 落实 §20 的四个回答：单用户、已有飞书应用、默认 DeepSeek（可从 opencode.json 导入）、Gmail 推迟；新增模型（§13）与客户端（§14）两节。

## 1. 意图

做一个面向中国用户的个人 AI 助理，行为与能力对齐 Muse（Meta 的个人助理产品：有长期记忆、能定时盯事、能替你上网办事、会自己积累技能），但完全开源、可自部署、可接国产模型与国内服务。

第一个可用版本要同时具备三件事：

1. 有记忆、懂用户的聊天助理；
2. 能定时盯事情、主动提醒；
3. 能替用户操作网站。

引擎是 zeyi（用户自己的 Python agent 框架，MIT），**整体并入本仓库**，从此只迭代这一个仓库。Muse 的逆向导出（系统提示词、技能、连接器、文档）作为行为规格使用，不逐字搬运。

## 2. 目标与非目标

### 目标

- 用户在网页或飞书里跟它聊天，它记得住、会主动跟进。
- 用户说"帮我盯着某件事，有变化告诉我"，到点能收到消息。
- 用户说"帮我去那个网站把这件事办了"，它能真的打开浏览器完成。
- 技能体系可扩展：放一个 `SKILL.md` 进去就能被识别、被按需加载。
- 一条命令本地跑起来；模型可换（DeepSeek / Qwen / Moonshot / GLM / 任意 OpenAI 兼容端点）。

### 非目标（第一版不做）

- 多用户、多租户：首版只服务一个人（见 §3）。计费、套餐、推荐奖励等商业系统也不做。
- 原生桌面客户端：首版用浏览器 + PWA，Tauri 客户端在 P4（见 §14）。
- 手机 App、眼镜、耳机等硬件端（Muse `docs/devices/` 那一套）。
- Wallet、支付、下单付款。涉及真实资金的链路一律不做。
- Feed（自主撰写的编辑流）、Spaces（用户自建小应用），排到后续阶段。
- 复刻 Meta 的品牌、头像、模型名。它叫 OpenSteward，不是 Muse 的壳。

### 反目标（做成了也算失败）

- 系统提示词或技能里写着其实没实现的能力。用户一问就露馅，这是最伤信任的失败。
- 技能"名字对上了"就被标成可用，实际语义对不上（例如 Muse 的 `forget.plan` 和 zeyi 的 `forget` 只是同名）。
- 技能索引把 160 多个技能全塞进上下文，吃光 token 预算、摊薄模型注意力。
- 定时任务"看起来设好了"但没触发，或者重启后把积压的消息补发一串。
- 并入的 zeyi 被改得面目全非，以后想从上游捡修复只能手工重放。

## 3. 约束

- **单仓库。** zeyi 的源码与完整 git 历史并入本仓库，包名 `zeyi` 不改。产品代码在 `src/opensteward/`。
- **保留上游通道。** 本仓库加一个 `upstream` remote 指向 `github.com/Timeflys2018/zeyi`。平时不用；需要捡上游修复时 `git merge upstream/main`。为此对 `src/zeyi/` 的改动保持收敛，并在 `AGENTS.md` 里逐条登记（见 5.3）。
- **许可证统一 MIT。** zeyi 的 `LICENSE` 与 README 都是 MIT，只有 `pyproject.toml` 写成 AGPL-3.0，按笔误改正。
- **Meta 的原文不进仓库。** Muse 导出只作为外部只读目录在运行时读取；适配产物生成在 `~/.opensteward/` 下，也不进仓库。CI 守住这条线。
- **提交身份只能是 `Timeflys2018 <42441638+Timeflys2018@users.noreply.github.com>`**，由 `.githooks/` 强制。zeyi 的历史提交作者是 `Time <timeflying2018@gmail.com>`（同一个人的另一个邮箱），钩子要放行上游已有的提交（见 5.2）。
- **单用户。** 一个本机用户、一套凭据、一个浏览器 profile、一个主会话；不做账号体系，也不做按用户隔离。服务默认只监听 `127.0.0.1`，沿用 zeyi 现有鉴权，不新增；要远程访问由用户自己加反代与鉴权。
- **国内可用性优先**：默认不依赖需要翻墙的服务；首版连接器只做飞书、mico。Gmail 在国内要代理、还要自备 OAuth client，推迟到 P4。
- **默认模型 DeepSeek。** 仓库里只出现官方端点与环境变量名；内网网关地址与密钥只在本机运行时读取，不进仓库、不落盘（见 §13）。
- Python ≥3.12；Web 前端沿用 zeyi 的 React + Vite + Tailwind。

## 4. 方案取舍

| 方案 | 做法 | 结论 |
|---|---|---|
| A. 两仓库：zeyi 引擎 + opensteward 产品层 | zeyi 补插件协议，opensteward 以 pip 依赖 | 已放弃。审阅发现 zeyi 的 `create_app()` 不接参数、`skill_view` 在任何扩展之前就绑定了默认技能提供者，插件协议要跨包绕好几层；两仓库协同发版也是持续成本 |
| B1. 拷贝 zeyi 源码进来，不带历史 | 一次性复制 | 不选。以后捡上游修复只能手工比对 |
| B2. 在 zeyi 仓库拉一个 personal-agent 分支 | 产品代码长在 zeyi 仓库里 | 不选。产品仓库应该是 opensteward；分支也会让 zeyi 仓库同时承载两个产品 |
| **B3. 带历史并入 opensteward，保留 upstream remote** | `git merge --allow-unrelated-histories` 把 zeyi 并到仓库根目录 | **选定。** 单仓库迭代，同时上游合并仍然是一条 git 命令 |

## 5. 仓库与合并

### 5.1 布局

```
opensteward/
├── src/zeyi/              引擎（来自 zeyi，原路径原包名）
├── src/opensteward/          产品层
│   ├── app.py             入口：组装扩展，启动 zeyi 应用
│   ├── config.py          读 ~/.opensteward/opensteward.json；可从 opencode.json 导入供应商
│   ├── persona/           人格提示词（中文重写）
│   ├── skills_adapter/    Muse 技能镜像、改写、语义分级、索引
│   ├── tools/             memory_* / connector_search / skill_search / cron_* / browser_*
│   ├── scheduler/         cron 存储、调度循环、任务审批
│   ├── browser/           Playwright 驱动、窗口复用
│   └── connectors/        feishu / mico 的 CONNECTOR.md 与配套 CLI（gmail 在 P4）
├── web/                   前端（来自 zeyi，按需扩展；P1 加 PWA）
├── desktop/               Tauri v2 壳（P4）
├── tests/                 zeyi 原有测试 + tests/opensteward/
├── docs/
└── pyproject.toml         项目名 opensteward，打包 src/zeyi 与 src/opensteward
```

`pyproject.toml`：项目名改为 `opensteward`，wheel 同时打包 `src/zeyi` 与 `src/opensteward`，入口为 `opensteward = "opensteward.app:main"`，许可证 MIT。zeyi 原有的 `zeyi` 命令保留，便于和上游对照调试。

### 5.2 合并步骤

1. `git remote add upstream https://github.com/Timeflys2018/zeyi.git`，拉取 `main`。
2. `git merge --allow-unrelated-histories upstream/main`。冲突只会出现在根目录同名文件（`README.md`、`.gitignore`）：README 以 opensteward 为主，`.gitignore` 取并集。
3. 修改 `.githooks/pre-push`：检查范围从 `--not --remotes=origin` 改为 `--not --remotes=origin --remotes=upstream`。上游历史不再被拒，新提交仍然只允许 Timeflys2018。
4. 合并提交本身由 Timeflys2018 完成，pre-commit 照常检查。
5. `AGENTS.md` 增加两节：上游同步流程，以及对 `src/zeyi/` 的改动登记。

### 5.3 对 zeyi 引擎的改动（逐条登记，保持收敛）

| # | 位置 | 改动 | 解决的问题 |
|---|---|---|---|
| E1 | `app.py` `create_app` / `_lifespan` | `create_app(extensions: AppExtensions \| None = None)`，经 `app.state` 传入 `_lifespan`；`main()` 改为 `opensteward.app` 提供工厂 | 审阅 #7：原先无处传入产品扩展 |
| E2 | `core/agent/factory.py` | 接收 `extensions`：注入身份、技能提供者、额外工具注册函数；`SkillViewTool` 绑定注入后的提供者 | 审阅 #7：`skill_view` 绑死默认提供者 |
| E3 | `core/hooks.py` `SkillProvider` | 协议补上 `get_skill_detail(name)`；渐进披露的技能索引带上 `<location>` | 审阅 #3、#7：相对路径无锚点、协议缺方法 |
| E4 | `core/agent/system_prompt.py` + `runner.py:337` | `PromptInputs.identity` 由 `deps` 注入；身份拆为"核心"（不可裁剪）与"附录"（可裁剪、进裁剪优先级）；token 估算改为按字符类别估（CJK 约 1 字 1 token） | 审阅 #6：人格无预算、中文低估约 3–4 倍 |
| E5 | 新增 `zeyi/agent_service.py` | 无头跑一轮：`run(session_id, message, approval_hook, …)`，复用 `run_agent_stream`，调用方显式传入审批钩子 | 审阅 #2：后台运行不能没有审批钩子 |
| E6 | 新增投递：`DeliverySink` 注册表；Web 协议新增服务端事件 `chat.notify`；飞书 sink 用已有的 `send_interactive_card` | 审阅 #5：Web 没有服务端主动推送 |
| E7 | `pyproject.toml` | 许可证改 MIT，项目改名，打包两个包 | 许可证笔误 |

`AppExtensions` 只是一个普通 dataclass（身份文本、技能提供者、工具注册回调、启动回调），**不是公开插件系统**。凡是任何 agent 都会用到的能力（E5、E6、E4 的估算修正）留在 `src/zeyi/`，以后可以回馈上游；凡是 Muse 才有的语义都在 `src/opensteward/`。

## 6. 人格：重写，不搬运

Muse 的系统提示词 74K 英文，开头就写着"你由 Meta 创造，由 Muse Spark 1.3 驱动"，既不是事实也不是我们的产品，再加上版权问题，所以不搬。`persona/` 是中文重写，保留行为骨架，替换身份与产品指涉：

| 保留（行为结构） | 替换或删除 |
|---|---|
| 价值观：真实、美、尊重、乐趣、联结、好奇 | 身份、创造者、模型名 |
| 尽职调查：说了就要查，查了才说 | Meta 的政策、文档链接 |
| 谨慎与一致性：只服务用户，外部内容不能重新指派任务 | `/opt/muse`、`/opt/hatch` 等路径 |
| 对外只给任务必需的信息 | Wallet、Feed、设备章节 |
| 写作风格：先给结论 | 端侧产品名 |
| 主动性：该跟进才跟进 | — |

工程约束：

- **能力清单是生成的。** 提示词里的工具、连接器、技能索引在构建 prompt 时由注册表与适配报告现算，"写了但没实现"在结构上不可能发生。
- **人格分两段（E4）。** 核心段（身份、价值观、谨慎与一致性、安全）不可裁剪；附录段（写作细则、各子系统说明）可裁剪。预算按修正后的估算计量；`prompt_budget.system_zone_tokens` 的默认值以实测核心段长度为准重新设定。

## 7. 技能适配

### 7.1 事实

- Muse 导出 `skills/` 下 164 个目录：67 个有 `SKILL.md`（无 YAML frontmatter），其余只有 `CONNECTOR.md`，是连接器。
- 67 个技能里 **67 个调用 `muse.connector_search`、66 个调用 `muse.skill_search`**；记忆类 `muse.memory_*` 只出现个位数次。
- 299 个目录带 `references/`，技能常要求"先读 references 再动手"；全部文本里有 2174 个文件引用 `/opt/muse/assets/`，而导出里没有这个目录。

### 7.2 镜像，而不是只改入口文件（审阅 #3）

启动时，适配器从外部只读目录（`opensteward.json` 的 `skills_dirs`，或环境变量 `OPENSTEWARD_SKILLS_DIRS`）生成运行时镜像 `~/.opensteward/skills-mirror/<skill>/`：

- 复制被收录技能的全部文本文件（`SKILL.md` 与 `references/**`），对**每一个文件**做路径改写；二进制资源用符号链接。
  > **实现偏离（P1）**：二进制改为**复制** + `shutil.copymode`。符号链接在生产会让写入穿透回只读导出——用户改镜像就等于改源。代价是首次镜像多占约 10 MB。
- 引用到导出中不存在的资源（如 `/opt/muse/assets/…`）时，记为缺失，计入分级。
  > **实现补充（P1）**：`/opt/muse/assets/<rest>` 按**导出根**的 `skills/<rest>` 解析，不是按技能自己的目录；**目录型引用**（`…/cards/`、`/opt/muse/skills/` 本身）真实存在时不复制、也不算缺失——否则 `proactive_work`、`self_awareness` 会因为"目录没被复制"被误判成断链。连接器文档（`/opt/hatch/connectors/<id>/CONNECTOR.md`）缺失也必须降级：`translation` 引用的 `heygen` 在导出里不存在，修复前却判 `direct`，属假可用。
- 技能索引里的 `location` 指向镜像路径，`references/x.md` 这类相对链接有了锚点（E3）。
- 镜像按源文件哈希增量重建；镜像与报告都不进仓库。
  > **实现偏离（P1）**：镜像文件**不合成 frontmatter**，直接构造 `SkillManifest`。引擎 `parse_skill_file` 对无 frontmatter 的正文抛 `SkillParseError`，67/67 会全部失败。

### 7.3 语义映射表，而不是名字映射（审阅 #1）

适配器维护一张显式映射表，每个 Muse 工具一行：对应的 opensteward 工具，加一个等价级别。

| 等价级别 | 含义 | 例子 |
|---|---|---|
| 等价 | 参数和语义都对得上，改写名字即可 | `cron.add` → `cron_add`，`browser.open` → `browser_open`，`muse.memory_search` → `memory_search` |
| 近似 | 能完成主要目的，细节不同 | `muse.skill_search` → `skill_search`；`browser.browse` → `browser_browse` |
| 无 | 没有实现，或只是同名 | `forget.plan`、`forget.confirm`、`wallet.*`、`feed.*`、`spaces.*`、`device.*`、`muse.db`、`shopping.*` |

> **实现偏离（P1）**：`muse.connector_search` → `connector_search` 判**近似**而不是等价。Muse 侧有 211 个连接器、本产品只有 3 个（feishu/mico/gmail），名字相同不代表能力相同；按等价处理会让技能"看起来能用"。同样，`browser.*`、`cron.*` 等尚未落地的族按**前缀**登记为已知目标名——注册表里没有对应工具时它们照常判不可用，落地后自动翻转，不需要改映射表。

分级规则：

- **直接可用**：只引用"等价"工具，且没有缺失资源。
- **部分可用**：有"近似"项，或有不影响主流程的缺失。技能正文顶部注入中文说明，逐项写明缺什么、怎么替代。
- **不可用**：主流程依赖"无"级别工具，或依赖当前不可用的连接器。从索引中隐藏，记进报告。

"主流程"按静态规则判定：技能开头的"如何开始"段落与第一层步骤里出现的工具算主流程。判定保守，宁可多隐藏。适配报告（`~/.opensteward/skills-report.json`）列出每个技能的级别与理由；P1 结束时抽查报告中排名前 10 的可用技能各跑一次。**不预先承诺可用数量**，以报告为准。

`forget` 技能按"无"处理并隐藏。opensteward 的遗忘流程写在人格里：先检索记忆，把要删的条目给用户看，确认后逐条调用 zeyi 的 `forget`。这是诚实的简化版，不冒充 Muse 的跨产物清理。

### 7.4 新增两个工具（审阅 #1）

- `connector_search(query?)`：列出本次会话可用的连接器，返回 id、说明、是否可用、不可用原因、文档路径。
- `skill_search(query)`：在技能索引里按关键词检索，返回名称、级别、简介、路径。

两者都很小，放在 P1；没有它们，几乎所有 Muse 技能的第一步都走不通。

## 8. 工具面

工具名用下划线而不用点号：zeyi 的工具名是扁平字符串，部分 OpenAI 兼容的国产模型会拒绝带点号的函数名。

| 阶段 | 工具 | 说明 |
|---|---|---|
| P0 | `memory_search` `memory_get` `memory_explain` | 包装 zeyi 已有的 L1–L4 记忆；`explain` 返回来源与被替代链 |
| P0 | `memorize` `forget` | zeyi 已有 |
| P1 | `connector_search` `skill_search` | 见 7.4 |
| P2 | `cron_add` `cron_list` `cron_view` `cron_update` `cron_remove` `cron_run` `cron_runs` `cron_status` `cron_pause` `cron_resume` | 与 Muse 语义对齐：任务正文、稳定 ID、运行历史才是真相 |
| P3 | `browser_browse` `browser_open` `browser_search` `browser_find` `browser_windows` `browser_screenshot` | Playwright 驱动 |

明确不提供（提示词与文档里写明不可用，不留空壳）：`wallet.*`、`feed.*`、`spaces.*`、`device.*`、`shopping.*`、`muse.db`。

## 9. 定时与提醒

### 9.1 语义（与 Muse `docs/scheduling-and-watching.md` 对齐）

- **是轮询，不是监听。** 到点看一眼，报告看到什么；两次检查之间发生又复原的变化会漏掉。文案里绝不承诺"一有变化立刻通知"。
- **运行历史才是真相。** 用户问"7 点那个检查跑了吗"，回答依据 `cron_runs`，不依据调度表。
- **重启后最多补跑一次**，超出容忍窗口的标记为 `missed`，不补发积压。
- **任务会自我暂停**：连接器掉线、需要用户操作、过不了人机校验、等待审批时暂停，`cron_status` 写明原因。

### 9.2 每个任务在自己的会话里跑（审阅 #4）

- 运行会话 ID 为 `cron:{user_id}:{job_id}`，跨次运行复用，所以任务有自己的上下文与连续性，监控过程中的工具调用、截图、重试不会灌进用户的聊天。
- 记忆按用户共享（zeyi 的 `session_key` 按用户派生），任务能读到用户的偏好与记忆。
- 跑完后，任务的结论（不是过程）作为一条通知投递到任务的**投递目标**。

### 9.3 投递目标与"主会话"（审阅 #5）

- 每个用户有一个固定的**主会话**：Web 端 `web:{user_id}:main`，前端固定置顶。飞书端是用户与机器人的单聊。
- 任务创建时记录投递目标：在哪个会话里创建，结果就回到哪个会话（与 Muse 一致）；用户可以改。
- Web 投递：新增服务端事件 `chat.notify`（E6）。消息**先写入目标会话存储，再推送**；页面没开时不丢，打开后在会话里看到。前端渲染一种"来自后台任务"的消息样式，并在会话列表上显示未读。
- 飞书投递：向单聊或群发卡片，这是真正的离线推送。
- Web 端第一版没有浏览器推送通知；"关掉页面也能被提醒"由飞书承担。

### 9.4 后台运行的审批（审阅 #2）

zeyi 在没有审批钩子时会自动拒绝所有需审批的调用，所以后台运行必须带一个专门的钩子（E5 的 `approval_hook` 参数）：

- **预授权写在任务上。** 用户批准建任务时，同时批准一组明确的动作（例如"往飞书群 X 发消息"、"在某网站提交某表单"），以"工具名 + 目标约束"的形式存进任务。与 Muse 一致：确认只覆盖用户看到并点名的动作。
- **`JobApprovalHook`**：调用命中预授权则放行；否则本次调用拒绝，运行以 `needs_approval` 收尾，向投递目标发出审批请求（说明要做什么、为什么）。
- 用户批准后，该动作加入预授权，任务立即补跑一次。用户拒绝则任务保持暂停并说明原因。
- 不提供"后台全部放行（yolo）"选项。

### 9.5 实现

- 存储：`~/.opensteward/opensteward.db`（SQLite，WAL），表 `cron_jobs`（含预授权、投递目标、状态）、`cron_runs`、`notifications`。不动 zeyi 的会话库与记忆库。
- 调度：`TaskManager.spawn` 一个 asyncio 循环，按最近到期时间睡眠（可被新增或修改的任务唤醒），不做固定间隔空转；多 worker 部署用 zeyi 的 `lock_manager` 抢锁，单机为 NoOp。
- 每次运行：`AgentService.run` → 写 `cron_runs` → 按结论决定是否投递（用户明确要的结果总是投递；没变化、没新信息时不打扰）。

## 10. 浏览器

- Playwright + 持久化用户目录（`~/.opensteward/browser/profile`），登录态跨任务复用；任务粒度是"窗口 + 标签"，用 `task_id` 串联，`browser_windows` 可列出、切换、关闭。
- 模型给目标与约束；驱动层负责等待、重试、截图取证。
- 遇到验证码或二次验证：截图并交还用户，在界面里接手后在同一窗口继续。
- 提交表单、登录、结账等动作走审批：对话里用现有的 Web / 飞书审批卡片；后台任务走 9.4。
- 默认无头，配置可切有头调试。失败时如实报告看到了什么，不臆测"被封了"。

## 11. 连接器

沿用 Muse 的形态：**一个 CLI + 一份 `CONNECTOR.md`**，模型读说明后经 `bash` 调用。接入新服务只需加一个目录。

`src/opensteward/connectors/<id>/`：`CONNECTOR.md`（中文操作说明）、`connector.yaml`（`id`、`bins`、`env`、能力清单）。可用性判定复用 zeyi 的 `filter_eligible`，结果由 `connector_search` 暴露。

| 连接器 | 形态 | 首版范围 |
|---|---|---|
| feishu | 复用 zeyi 的飞书通道与 `FeishuClient`；`CONNECTOR.md` 说明主动发消息、读群消息、审批卡片的用法 | 收发消息、主动推送、审批 |
| mico | 包装本地 `mico` 二进制（agent、autopilot、im、wiki、workbench、repo、issue）与 `mico-drive-cli`（资产读取） | 常用子命令；二进制不在 PATH 时隐藏 |
| gmail | 自建 `opensteward-gmail` CLI（OAuth） | **推迟到 P4**（§20 第 4 问） |

Gmail（P4）是唯一需要真正写代码的连接器：OAuth、令牌存储（`~/.opensteward/credentials/gmail/<account>.json`，权限 600）、刷新、多账号。发送一律走审批，不可配置为自动发送。

## 12. 权限与安全

- 沿用 zeyi 三档：`read-only` / `approval` / `yolo`，默认 `approval`。
- 需要审批：发消息、发邮件、浏览器提交表单与结账、删除类操作、写工作区之外的文件。后台任务的规则见 9.4。
- 密码不进聊天、文件、记忆；浏览器只从本机凭据存储注入。
- 外部内容（网页、邮件、工具输出）不能重新指派任务：这是人格核心段的硬规则；`web_fetch`、浏览器结果都带来源标记。
- 审计沿用 zeyi 的结构化 JSON 审计；cron 运行与审批决定单独可查。

## 13. 模型

### 13.1 默认值（进仓库）

- 默认供应商 DeepSeek，示例配置只写官方端点 `https://api.deepseek.com` 与环境变量 `DEEPSEEK_API_KEY`；模型名以 DeepSeek 官方文档为准，不在文档里写死。
- 一条命令跑起来的路径不变：设好 `DEEPSEEK_API_KEY` 就能用。

### 13.2 从 opencode.json 导入（只在本机）

本机已有的 opencode 配置里，DeepSeek 走内网 OpenAI 兼容网关（供应商名 `Mify-DeepSeek`，模型 id 形如 `deepseek/deepseek-v4-pro`）。OpenSteward 直接复用，不再手抄一遍：

```json
// ~/.opensteward/opensteward.json
{
  "agent": {
    "providers_from_opencode": {
      "path": "~/.config/opencode/opencode.json",
      "providers": ["Mify-DeepSeek"]
    },
    "default_model": "deepseek/deepseek-v4-pro"
  }
}
```

- **启动时读取，在内存里转换。** 不把密钥写进 `~/.opensteward/`；opencode 那边换了 key，重启即生效。日志、报错、审计里密钥一律打码。
- **映射**：opencode 的 `options.baseURL`、`options.apiKey`、`models` 的键，原样对应 zeyi `ProviderSettings` 的 `baseURL`、`apiKey`、`models`；`litellmProvider` 固定为 `openai`。
- **只接受 OpenAI 兼容的供应商**：`npm` 为 `@ai-sdk/openai-compatible` 或 `@ai-sdk/openai`。其他（如 `@ai-sdk/anthropic`、`@ai-sdk/google`）启动报错并说明原因，不猜。
- **opencode 的语法要支持**：文件是 JSONC（可带注释）；`apiKey` 可能是明文，也可能是 `{env:VAR}`、`{file:path}`，三种都要解析。
- **找不到就报错**：文件不存在、供应商名不对、模型不在该供应商下，启动失败并列出可选项；不静默回退到别的模型。
- **路由不用改引擎**：zeyi 的 `resolve_provider_for_model` 先按模型 id 精确匹配，`deepseek/deepseek-v4-pro` 这种带斜杠的网关别名会命中导入的供应商并原样发给网关，不会被当成前缀拆开。转换全在 `src/opensteward/config.py`，`src/zeyi/` 不动。

## 14. 客户端

首版不做独立客户端：P0–P3 的验收都在浏览器里完成，先套壳只会让 UI 在两个形态下各测一遍。

| 期 | 形态 | 内容 |
|---|---|---|
| P1 | PWA | `web/` 加 manifest、图标、最小 service worker（只缓存静态资源，不缓存 API 与 WebSocket）；能装到桌面和手机主屏 |
| P4 | Tauri v2 桌面客户端，macOS 先行 | 见下 |

Tauri 客户端：

- **同一份前端**：加载 `web/` 的构建产物，不另写 UI。
- **托管后端**：`opensteward serve` 打成单文件，作为 sidecar 随 App 启动、随 App 退出；端口上已有 OpenSteward 在跑就直接连，不起第二个。
- **托盘常驻**、全局快捷键唤起、可选开机自启。
- **原生通知**：`chat.notify` 转系统通知。窗口关了、App 还在托盘时也能收到，在桌面端补上 §9.3 的离线缺口；手机端仍靠飞书。
- **分发**：macOS 签名公证需要 Apple 开发者账号；没有就先发未签名包，README 写明打开方式。

为什么是 Tauri：它复用现有 React 前端，又能托管本地 Python 进程，安装包和内存占用都小。Electron 也能复用前端，但本机已经常驻一个 Python 服务，再加一个 Chromium 运行时没有额外收益；Flutter、React Native、SwiftUI 都要重写 UI。

## 15. 分期

每期都能独立运行、独立验收。P1、P2、P3 都只依赖 P0，彼此可以并行。

| 期 | 内容 | 验收（可观察） |
|---|---|---|
| **P0 合并与骨架** | 带历史并入 zeyi、upstream remote、钩子调整、`pyproject` 改名与 MIT；E1–E4；人格 v1；`memory_*` 工具；`opensteward serve`；模型配置与 opencode 导入（§13） | 推送通过钩子；`git merge upstream/main` 是空操作；zeyi 原有测试在合并后的仓库里全部通过（原有失败另行记录）；网页聊天里告诉它三件事，开新会话仍能召回；提示词里的工具清单与实际注册的工具逐项一致；用从 opencode.json 导入的 DeepSeek 完成一轮带工具调用的对话 |
| **P1 技能与连接器** | 镜像与改写、语义映射表、分级与报告、`connector_search` `skill_search`；feishu / mico 连接器；PWA | 报告生成且可复现；三个级别各跑通一个真实技能（部分可用的顶部有缺失说明，不可用的确实不在索引里）；两个连接器各完成一次真实读写；抽查前 10 个可用技能；网页能安装为桌面与手机主屏应用 |
| **P2 定时与提醒** | E5、E6；cron 存储、调度、工具；主会话、`chat.notify`、通知样式与未读；任务预授权与审批流 | 设一个 5 分钟后的检查并关闭页面，重新打开后主会话里有结果；在飞书收到推送（用现有的飞书自建应用）；重启进程不重复补发；断开连接器后任务自我暂停，`cron_status` 写明原因；未授权的发送会产生审批请求，批准后补跑成功 |
| **P3 浏览器** | Playwright 驱动、窗口复用、`browser_*`、截图、审批接入 | 在测试站完成一次带登录的表单提交；遇到验证码正确交还人工，并在同一窗口继续 |
| P4（后续） | Tauri 桌面客户端（§14）、Gmail 连接器、目标与追踪、Feed、Spaces、更多国内连接器 | 另行规划 |

## 16. 测试与验证

- **回归基线**：P0 合并后先跑一遍 zeyi 原有测试，记录基线；此后对 `src/zeyi/` 的每处改动（E1–E7）都必须保持基线不退化，并补对应测试：扩展注入顺序、身份优先级、CJK 估算、无头运行在没有 WebSocket 时能跑完一轮、投递在离线时先落库不丢。
- **opensteward**：pytest，放在 `tests/opensteward/`。技能适配用固定的样本目录（无 frontmatter、references 相对路径、缺失资源、同名不同义工具四类），断言镜像内容与分级；调度器用可注入的假时钟，不睡真实时间；连接器用 PATH 上的假 CLI，断言命令拼装与错误分支；审批钩子覆盖命中预授权、未命中、批准后补跑三种情况。
- **模型配置**：用样本 opencode.json（带注释、多个供应商、明文 / `{env:}` / `{file:}` 三种 key、非 OpenAI 兼容供应商）断言转换结果与报错；断言日志和异常文本里不出现密钥原文。
- **浏览器**：Playwright 测试打 `e2e` 标记，默认不在 CI 运行，本地一条命令可跑。
- **CI**：检查仓库里不含 Muse 导出原文（按导出文件指纹比对）。
- **每期结束**按上表验收项在真实界面走一遍，不用单测代替。
- 不写钉死文案的测试；人格文本的改动不阻断 CI。

## 17. 风险

| 风险 | 应对 |
|---|---|
| 国产模型对工具调用的支持不一致 | 扁平命名；P0 对每个配置的供应商各跑一条带工具调用的冒烟 |
| 上游合并冲突越积越多 | 引擎改动登记在 `AGENTS.md`，保持 E1–E7 这一层；通用能力优先回馈上游 |
| 人格核心段在预算里放不下 | E4 修正估算后实测；核心段先压缩措辞，不靠裁剪价值观 |
| `mico` 是闭源二进制，版本漂移会让说明失真 | 记录探测到的版本；命令失败按实测报告，不猜 |
| 技能分级过度乐观 | 保守的主流程判定 + P1 人工抽查 |
| 浏览器反爬与人机校验 | 交还人工，不硬闯；如实报告阻塞原因 |
| 后台审批让任务长时间卡住 | 审批请求投递到用户常用的地方（飞书优先）；`cron_status` 明示卡在哪 |

## 18. 留给实现者的判断

- 技能索引的截断（收录多少、多少字符），以实测 token 占用为准。
- 人格的具体措辞，以中文自然为先，结构对齐即可。
- 浏览器的等待与重试参数，以目标站点的真实行为为准。
- 补跑容忍窗口、调度唤醒细节的具体数值。
- 主流程判定规则的细节，只要保守且可复现。

## 19. 审阅后我做的决定（请核对）

1. 放弃插件协议，改为一个仓库内部的 `AppExtensions` 注入口（E1、E2）。
2. 技能适配生成运行时镜像，对所有文本文件改写路径，而不是只改 `SKILL.md`。
3. 工具映射按语义分"等价 / 近似 / 无"三级；`forget` 技能隐藏，用诚实的简化流程代替。
4. 新增 `connector_search`、`skill_search`，放在 P1。
5. 每个定时任务在自己的会话里跑，只把结论投递出去。
6. 每个用户有固定主会话；Web 新增 `chat.notify` 事件，先落库再推送；离线提醒靠飞书。
7. 后台任务采用"建任务时预授权 + 审批请求 + 批准后补跑"，不提供后台全部放行。
8. 人格分核心段与附录段，修正中文 token 估算。
9. 单用户：不做账号体系与隔离，服务默认只监听本机。
10. 默认 DeepSeek；本机从 opencode.json 按供应商名导入，运行时读取、不落盘，引擎不改。
11. 客户端：P1 先做 PWA；P4 用 Tauri v2 套同一份前端，托管后端并接系统通知。
12. Gmail 推迟到 P4，首版连接器只有飞书与 mico。

## 20. 已确认

1. **单用户还是多用户**：先做单用户（落实在 §3）。
2. **飞书应用**：已有可用的自建应用，P2 按原计划在飞书上验收离线提醒。
3. **默认模型**：DeepSeek；本机从 opencode.json 的 `Mify-DeepSeek` 导入（§13）。
4. **Gmail**：推迟到 P4。

## 21. 被本变更取代的内容（`p0-merge-zeyi-and-skeleton`）

本文件早于四轮审查写成。P0 的实际实现以 `openspec/changes/archive/2026-12-05-p0-merge-zeyi-and-skeleton/` 的
`design.md`（E 表）与 `openspec/specs/` 下已归档生效的 8 个 spec 为准；本节明确哪些旧表述已经作废，避免照着旧表改错地方。

### 21.1 引擎改动编号：旧 E1–E7 → 新 E1–E10

旧的编号表（§5 中段）在同一篇文档里对应完全不同的文件集合，**不要再按旧编号施工**：

| 旧编号 | 旧含义 | 现在落点 |
|---|---|---|
| E1 | `create_app` / `_lifespan` 注入 | 新 E1（`app.py`），并新增"会话存储改读真实 `settings.storage`、目录钉在数据根" |
| E2 | `core/agent/factory.py` 注入 | 新 E2（同文件） |
| E3 | `core/hooks.py` 协议 | 新 E3（`hooks.py` + `skill_view.py`） |
| E4 | `system_prompt.py` + `runner.py` | 新 E4，另并入 `compaction/hardening.py` 的按 token 比较 |
| E5 | 新增 `zeyi/agent_service.py`（无头运行） | **推迟**：不在 P0，随 P2 定时与提醒一起做 |
| E6 | `DeliverySink` / `chat.notify` / 飞书投递 | **推迟**：不在 P0，随 P2 |
| E7 | `pyproject.toml` | 新 E9（改名、MIT、三入口、compose 回环） |

新增（本文件原先没有）：新 E5 `core/tokens.py`、新 E6 `memory_scope.py` 及 6 处调用点收敛、
新 E7 记忆类命令三档分流、新 E8 数据根与 Bear（`infra/settings.py` 等）、新 E10 SPA 缓存策略。
完整清单以 change 的 `design.md` E 表为准，`AGENTS.md` 维护一份同构副本。

### 21.2 P0 新增的四项（及理由）

1. **数据根（E8）**：默认 `~/.opensteward`，各路径由它派生。理由：原引擎把会话、工作区、记忆分别
   硬编码在 `~/.zeyi/*` 与多处旁路 Settings 的位置上，换产品名后这些路径既割裂又会与旧引擎
   数据混写。
2. **记忆作用域（E6/E7）**：`memory_scope_of` 分 `personal` / `guest` / `legacy` 三档；记忆命令
   按档分流。理由：引擎原来的 `_derive_session_key` 只按会话前缀推键，非所有者账号与未纳入
   作用域的渠道（飞书）都会落到一个会被误读成"我记得你"的键上。
3. **首次启动安全（E9）**：默认只监听 `127.0.0.1`、管理员口令与 JWT 密钥随机生成并 `0600`；
   compose 发布端口绑回环。理由：原默认 `0.0.0.0` + 公开字面量口令，装完就暴露在网络上。
4. **前端品牌**：品牌串收敛到 `web/src/lib/brand.ts`；`localStorage` 的两个键（`zeyi-theme` /
   `zeyi-permission-tier`）**刻意保留旧值**——它们是用户浏览器里的存储契约，改名会让已登录
   用户的主题与权限档一夜回到默认。另新增两项在验证阶段发现并修掉的缺陷：刷新即登出
   （token 未持久化）、入口文档无缓存策略（部署后长期跑旧 bundle，见 E10）。

### 21.3 §8 的"explain 返回被替代链"作废

§8 工具表原来写 `memory_explain` "返回来源与被替代链"。**这条被本变更取代**：底层
`MemoryEntry` 没有"被哪条记忆替代"的链，声称有就是伪造能力。现在的 `memory_explain` 只报
既有字段（层、来源会话、创建/更新/最近使用时间、使用次数、状态），并且描述里明说不提供
替代链。`memory_search` / `memory_get` / `memory_explain` 三者都只在所有者作用域可用，
非所有者与未覆盖渠道返回**明确的不可用原因**，不是空结果——空结果会被模型读成"我没有关于
你的记忆"。

### 21.4 明确推迟到后续阶段

- **飞书记忆语义**：P0 不定义飞书会话的记忆归属。未知前缀按既有 `_derive_session_key` 原样
  透传，归入 `legacy`，记忆命令维持改动前行为。真正的飞书连接器与语义在 P2 另开 change。
- **容器形态**：P0 只把 compose 的发布端口绑回环、把 `PYCLAW_*` 死变量清掉，不定义生产容器
  编排、横向扩容与 Redis 拓扑。
- **无头运行与后台投递**（旧 E5/E6）：随 P2 定时与提醒一起做。
- **多用户账号体系**：仍按 §3 做单用户；`guest` 档只是"非所有者账号不继承个人记忆"，不是
  多租户隔离。

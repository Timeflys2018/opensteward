# Design

## Context

- 事实基线：`docs/superpowers/audits/2026-12-04-p0-ground-truth.md`（**GT**），锚点基准 `zeyi@dfa88fc`。
- seam 决策：`docs/superpowers/audits/2026-12-04-p0-seams.md`（**SEAM**）S1–S7；其中 **S1（`chars_for_tokens`）与 S6（`settings_loader`）已被本文件的 D4 / D2 取代**，其余仍然有效。
- 审查与处置：`...-review-r1.md`（R1）、`...-r2.md`（R2）、`...-review-r3.md`（R3）、`...-review-r4.md`（R4）。本文件是四轮处置后的结论。R4 的 9 条红色落在本文件的 D3/D5/D6/D8 与 E8 行、`tasks.md` 的 1.4/1.9/5.1/5.3/6.1/6.3/6.4/6.6/6.7/6.9/7.2/9.5/9.6/12.6，以及两个 spec（`memory-scope`、`model-providers`）；逐条对应关系见 R4 文档的处置表。
- 回归基线：6 项缺 `python-docx` + 4 项技能测试读宿主 home。
- 真实依赖已验：`litellmProvider="openai"` + 网关别名模型可流式返回并正确发起工具调用（GT §A1）。

## Goals / Non-Goals

**Goals:**

- 注入在真实发布形态里生效（`opensteward serve`、启动脚本），而不只在测试里生效。
- 网页通道里"记住这个人"跨会话成立；非所有者账号拿不到所有者的记忆。
- 首次启动不读写宿主机的 zeyi 数据；默认发布形态不可被局域网利用。
- 每个 Requirement 都有可执行的验证方式。

**Non-Goals（P0 明确不做，避免为未实现功能付设计成本）:**

- **飞书通道的记忆语义**：连接器排在 P1；P0 不改 `channels/feishu/*` 的任何文件，不改群/线程/反应路径的作用域，不在 P0 引入场所（venue）概念。落到 D5 上是一条可执行的规则而不是一句承诺：任何非 `web:`/`openai:`/`sdk:` 的会话标识（含 `feishu:*`）一律**按既有键原样透传**，MUST NOT 解析到所有者（见 D5「未知前缀」）。
- **容器形态**：只在 P4 验收；P0 只需把 `docker-compose.yml` 的发布端口绑回环。
- 不做插件系统；不做技能镜像与语义分级；不做 cron / 浏览器 / 连接器。
- 不迁移 `~/.zeyi` 既有数据。

## Decisions

### E 表（引擎改动的唯一权威清单；任务 1.8 的登记表逐条引用）

| # | 位置 | 改动 |
|---|---|---|
| E1 | `src/zeyi/app.py` + 新增 `src/opensteward/app.py` | 引擎 `create_app(extensions=None)` 用注入的 `Settings` 注册路由并把同一对象存进 `app.state`；`load_settings()` 不再在引擎运行路径被隐式调用。产品层提供 `build_extensions` / `create_app_ext` / `create_app`（零参数）/ `serve` / `dev` / `main`；**会话存储改读真实 `settings.storage`（原先就地新建只带 backend 的 `StorageSettings`，丢掉其余存储配置）并把目录钉在 `settings.data_root/sessions`** |
| E2 | `core/agent/factory.py` | 接受 `persona` / `skill_provider` / `tool_registrar(tools, deps)`；`SkillViewTool` 绑定注入后的提供者；**无条件**校验 `get_skill_detail`（不依赖 `progressive_disclosure`） |
| E3 | `core/hooks.py` + `core/agent/tools/skill_view.py` | `SkillProvider` 协议补 `get_skill_detail`；区分"空正文"与"不存在" |
| E4 | `core/agent/system_prompt.py` + `core/agent/runner.py` + `core/agent/compaction/hardening.py` | 人格拆 core/appendix；身份由注入提供；估算与裁剪改调 `tokens.py`；`hardening.py:78` 的超长阈值改为**按估算 token 比较** |
| E5 | 新增 `core/tokens.py` + `core/agent/compaction/planning.py` | `estimate_tokens` / `truncate_to_tokens`；`planning.py:37` 改调它 |
| E6 | 新增 `memory_scope.py` + `core/agent/tools/memorize.py` + `core/agent/tools/forget.py` + `core/memory_archive.py` + `core/sop_extraction.py` + `core/context_engine.py` + `_resources.py` | 作用域解析；6 处调用点收敛到 `memory_scope`；SDK 按标识解析 |
| E7 | `core/commands/memory.py` + `core/commands/curator.py` | 记忆类命令按作用域分流：所有者读所有者键、非所有者拒绝、未覆盖渠道保持原样（D5 读写规则表） |
| E8 | `infra/settings.py` + `storage/workspace/file.py` + `storage/session/factory.py` + `core/agent/factory.py` | `data_root` 派生；2 处旁路 Settings 的硬编码与 `factory.py:59` 改读 Settings；`CONFIG_SEARCH_PATHS` 去掉两条 `~/.zeyi`（**不加入产品配置路径**）；`_ensure_example_config` 写数据根；**`storage.session_backend` 默认 `memory` → `sqlite`**（原默认等于重启即丢对话历史，且与 SDK 侧 `_client.py` 的默认不一致） |
| E9 | `pyproject.toml` + `scripts/start.sh` + `scripts/install.sh` + `docker-compose.yml` | 名称/许可/`all` extra/入口；两个脚本都启动产品形态；`install.sh` 改为从源码树安装到数据根、包装器叫 `opensteward`；compose 发布端口绑回环 |
| E10 | `channels/web/spa.py` | 入口文档 `no-cache`、`assets/*` 长期不可变缓存。原先两者都不发 `Cache-Control`，浏览器按启发式缓存 `index.html`，部署后会长期跑旧 bundle（12.3 的 CDP 验证正是被它挡住：页面跑的是上一次构建的 `index-*.js`） |

### D1. 带历史合并 + 保留 upstream remote

`git merge --allow-unrelated-histories upstream/main`（`dfa88fc`）。同名文件只有 `README.md` 与 `.gitignore`；`AGENTS.md` 在 zeyi 侧不存在。

上游 371 个提交中 370 个的作者不是本仓要求的 noreply 身份（354 个 `timeflying2018@gmail.com` + 16 个 `timeflys2018@gmail.com` 属不合规；仅 1 个 noreply 身份合规），因此 `pre-push` 必须排除 `upstream`——**两个 range 分支都排除**：新分支走 `--not --remotes=origin --remotes=upstream`；已存在远端分支走 `$remote_sha..$local_sha` 时那段范围含上游历史，需同样过滤。

**`.gitignore` 取并集时排除 `openspec/`**（zeyi 的 `.gitignore` 第 20 行忽略该目录）。并集同时会带来 `dist/`（匹配任意层目录，含 `web/dist`，这正是我们想要的）与 `zeyi.json` 等，逐条判定见任务 1.4。

**合并后的树必须先能装**：`pyproject.toml` 的 force-include 要求 `web/dist` 存在，而它是被忽略的构建产物。合并后先构建前端、再建 venv 安装；此后所有回归在新树里跑。**新克隆的树同样需要先构建前端才能安装**，这一点写进 README 的安装步骤。

### D2. 注入面是一个窄 dataclass

`AppExtensions(settings, persona, skill_provider, tool_registrar)`，全部可选。`settings` 由产品层构造并随 extensions 传入——不是回调，因为 E1 要求 `create_app` 自己就用这份配置注册路由。

**`tool_registrar` 的签名是 `(tools, deps)`**：记忆工具要包在 `MemoryStore` 上，而 store 只存在于工厂内部（构造 `AgentRunnerDeps` 时才有）。只传注册表，产品层拿不到 store，三个记忆工具无处落地。

**被否**：`settings_loader` 回调（SEAM S6 的形态）——它会让 `create_app` 用默认配置判定 `web.enabled`，而 `/health` 报注入后端，形成验证假绿。

### D3. 两个启动命令

```
opensteward/app.py:
  load() -> Settings                     # $OPENSTEWARD_CONFIG else ~/.opensteward/opensteward.json
  build_extensions(settings) -> AppExtensions
  create_app_ext(extensions) -> FastAPI
  create_app() -> FastAPI                # 零参数 = create_app_ext(build_extensions(load()))
  serve()                                # 生产：load() 一次 → 应用实例 → uvicorn.run(app, reload=False)
  dev()                                  # 开发：uvicorn.run("opensteward.app:create_app", factory=True, reload=True)
  main()                                 # argparse: serve（默认）| dev
```

**为什么生产形态不用字符串工厂**：`reload=True` 要求工厂是导入字符串，父进程只绑端口、子进程零参数调工厂；且子进程崩溃时父进程不退出、端口一直被占（已核对 uvicorn 的 supervisor 实现）。`serve()` 传**应用实例**、`reload=False`：全进程一次装载、一个对象。

**`dev()` 的已知行为**：它自己装载一次用于取 host/port，服务子进程再装载一次（两个进程、同一来源）。**并且 reload 的父进程只绑端口、不装载应用，子进程因配置出错退出时父进程不会退出、端口一直被占**——开发时改坏配置就会撞上这个现象（`kill` 掉父进程即可）。仅开发用，两条都登记进 KNOWN-ISSUES（任务 1.9）。生产形态 `serve()` 用应用实例 + `reload=False`，两条都不存在。

**一次加载的落实**：`serve()` 里 `settings = load()` → `create_app_ext(build_extensions(settings))` → 同一对象既决定路由注册也存进 `app.state.settings` → lifespan 从 `app.state` 取，不再自己加载。

**`load()` 的行为（含首次启动）**：
- `$OPENSTEWARD_CONFIG` 已设置且**非空** → 该文件必须存在，否则启动失败（这是显式指定，不该猜）。变量存在但为空串视同未设置（`""` 不是路径，`Path("")` 会变成当前目录，猜不起）。
- 未设置 → 读 `~/.opensteward/opensteward.json`；**文件不存在时创建数据根并写入一份最小默认配置**，然后按默认值启动（首启必须能用，见 data-root 场景）。
- 解析失败 → 启动失败并退出进程。
- **写默认配置失败（数据根不可写、路径被占、权限不足）→ 启动失败并输出尝试写入的路径与底层错误**。MUST NOT 静默按默认值继续（下一次启动会再试一遍写入，用户永远看不到原因），也 MUST NOT 抛裸 traceback 而不说明是哪条路径写不了。这与 D8「凭据写入失败即退出」是同一条规则，先于凭据写入发生。

### D4. 人格分段 + 精确裁剪

- `PersonaParts(core, appendix)`：core → `identity` 段（`truncatable=False`，不在裁剪优先级中）；appendix → `persona_appendix`（可裁剪，置于 `_TRUNCATION_PRIORITY` 首位）。**core 为空或仅空白**视为注入错误，启动即失败。
- `core/tokens.py`：
  - `estimate_tokens(text)`：CJK（Han 各区段含扩展区、全角假名、谚文、全角形式）计 1；**半角假名与其余字符一律每 4 字符计 1、向上取整**；空串 0；非 `str` 抛 `TypeError`；**同一字符串在任何调用点得到同一数值**。
  - `truncate_to_tokens(text, n)`：返回满足 `estimate_tokens(prefix) <= n` 的最长前缀（二分）。**不提供** `chars_for_tokens(int)`——对混排文本不是逆函数。
- 5 处 `len//4`（`system_prompt.py:47`、`:229`、`runner.py:559`、`:1274`、`compaction/planning.py:37`）与两处反向换算全部处理：
  - `system_prompt.py:223` → `truncate_to_tokens`。
  - `compaction/hardening.py:78` → **语义变更**：`threshold_chars` 与 `len(text) > threshold_char` 改为 `estimate_tokens(text) > context_window * oversized_fraction`。函数比较的仍是同一个 `_extract_text(...)` 字符串，纯英文阈值与原来等价（差 ≤1 token），中文按新计量提前触发。
- **能力清单不写进人格**：工具与技能清单由 `tooling_section` / `skills_section`（`system_prompt.py:67`、`:77`）从运行时派生。人格附录只写散文。
- `system_zone_tokens` 用**真实中文人格**实测后重定，并测"中文工具段 + 技能段在场时 l1_snapshot 与 bootstrap 仍存活"。

### D5. 记忆作用域：单一所有者 + 非所有者隔离（P0 只覆盖网页通道）

**P0 的作用域范围只到网页通道**。飞书、群聊、反应路径、定时任务的记忆语义**不在 P0**，本 change 不改 `channels/feishu/*` 的任何文件。理由：飞书连接器排在 P1；在连接器还不存在时替它定记忆语义，是为未实现的功能付设计成本，并且会引入一批 P0 无法验证的边界。

**"不改飞书"必须是规则，不能只是承诺**：E6 收敛的 6 处调用点是**渠道无关**的，飞书会话同样会流经它们。因此 D5 的规则表里不能有"其它前缀 → 个人"这种兜底——`feishu:{app}:{open_id}` 一旦落进兜底就等于所有飞书私聊者共用所有者记忆，飞书群里的**任何人按一个表情**（`feishu/handler.py:92` 的反应路径）也能写进它。这正是要防的那件事，而它不需要改 `channels/feishu/*` 的任何一行就能发生。

**所有者是配置值，且可判定**：

```
Settings.identity = "me"
Settings.owner.web_user_ids = []   # 空 = 唯一配置的网页用户；网页用户多于一个且为空 → 启动失败
```

- `memory_scope.memory_scope_of(session_id, *, owner) -> MemoryScope(kind, key)`，`kind ∈ {"personal", "guest", "legacy"}`：
  - `web:{user_id}`、`web:{user_id}:<任意尾段>`、`openai:{user_id}`、`openai:{user_id}:<任意尾段>` → 在所有者为个人（`key = owner:me`），否则非所有者（`key = guest:{user_id}`）。
  - `sdk:<任意>` → 个人（SDK 是所有者自己的工具）。
  - **未知前缀 → `kind="legacy"`，`key` = 既有派生结果原样透传**（今天 `memorize`/`forget`/`context_engine` 里的 `_derive_session_key` 语义：取第一个 `:s:` 之前的部分），既不是 `owner:me` 也不是 `guest:*`。当前落入这一档的只有 `feishu:` 的全部形状（引擎实际只产生 `web:`/`openai:`/`sdk:`/`feishu:` 四种前缀）。MUST NOT 因为"像是本地入口"就归个人——归个人等于把所有未知渠道都接进所有者的记忆。
  - 空串或全空白 → `ValueError`。
- **用户标识的解析规则必须唯一且可判定**（`web:`/`openai:` 两族）：
  - 取前缀之后、**第一个 `:` 之前**的整段作为 `user_id`；尾段（含更多 `:`）一律视为客户端自造会话标识，不参与作用域判定。
  - 匹配所有者 MUST 用**整段相等**，MUST NOT 用不带分隔符的 `startswith`（`alice` 不得捕获 `alice2`）。这是 6.7 同一个缺陷在记忆路径上的复现，只是不再有 HTTP 层兜着。
  - **网页账号标识 MUST NOT 含 `:` 或首尾空白**，违反者启动失败。理由：`web:{uid}:{尾段}` 的形状使含 `:` 的 `uid` 与"更短 uid + 含分隔符尾段"产生**完全相同**的字符串（`a` 的会话 `web:a:b:x` 与 `a:b` 的会话 `web:a:b:x`），此时"解析出确定作用域"与"两个账号互不可见"无法同时成立。这条约束把不可判定的情况挡在启动时，而不是留给运行时猜。
- **为什么返回 `(kind, key)` 而不是三个键**：每种会话只该拿到"这一次该用哪把键"。多键结构会让调用方拿错键，而拿错键正是最该防的错。
- **workspace 派生不在收敛范围**：`context_engine.py:28-31` 派生的是工作区桶，不是记忆键。

**读写规则**（三种 `kind`，不是两种）：

| 路径 | `guest`（非所有者网页账号） | `personal`（所有者） | `legacy`（未纳入作用域的渠道） |
|---|---|---|---|
| 上下文召回（L1/L2/L3/L4） | 只用 `guest` 键 | `owner` 键 | 该会话既有键 |
| 自动存档 / SOP 抽取 | 写 `guest` 键 | `owner` 键 | 该会话既有键 |
| 显式 `memorize` / `forget` | 写 `guest` 键 | `owner` 键 | 该会话既有键 |
| 记忆工具 `memory_*` | **不可用**，返回"当前会话无个人记忆" | 可用 | **不可用**（见下） |
| 记忆类命令 | **拒绝**并说明 | 可用 | 与改动前一致：用 `ctx.session_key` 原样查 |

**`legacy` 的键与命令可用性都必须与改动前一致**。`/memory` 与 `/curator` 在 `dfa88fc` 注册为 `channels=ALL_CHANNELS`（`builtin.py:768`、`:782`），飞书会话今天就能用，且 `_cmd_memory_list` 直接用 `ctx.session_key` 查（`core/commands/memory.py:98`）——因此对 legacy 的唯一正确改法就是**什么都不改**。这不是"顺带放行"：`legacy` 的键是既有键，`owner:me` 不在它的可达范围内，放行不削弱隔离；反过来禁止它，就是在"不改飞书行为"的同一份文档里改了飞书行为。

**但 `memory_*` 三个工具对 legacy 不可用**，这一条与上面的逻辑不矛盾：它们是**本 change 新增**的，飞书会话从来没有过，所以"保持原样"对它们不成立；把它们在飞书里打开，等于在连接器还不存在的阶段替它定记忆语义——正是 Non-Goals 要避免的。

**命令的"拒绝"只对 `guest` 生效**，理由正是 P0 的核心目标：`guest:{user_id}` 是一把新造出来的键，`/memory list` 若可用，等于对外暴露一个不该存在的入口；而 legacy 是既有功能，既有功能不因为本 change 被收回。

**兼容**：`CommandContext.session_key` 继续服务会话存储（rotate/history/tier/tasks）；记忆类命令按上表分流——`personal` 读所有者键，`guest` 拒绝并说明，`legacy` 保持原样。SDK 外部 `session_key=` 参数保留，`sdk:` 前缀 → 个人，登记为行为变化。

**迁移**：不迁移 `~/.zeyi`；检测旧 `memory` 与旧 `sessions` 目录，各自提示一次。

### D6. 数据根与配置来源

- 配置位置固定：`$OPENSTEWARD_CONFIG` else `~/.opensteward/opensteward.json`。数据根在配置**内部**；改变数据根不移动配置文件。
- 产品层用 `load_settings(<显式路径>)`（该分支只读指定文件，不搜索、不写示例）；文件缺失时按 D3 建立默认配置。
- `Settings.data_root`（默认 `~/.opensteward`）；`memory.base_dir`、`workspaces.default`、`skills.managed_skills_dir`、`subagent.managed_subagents_dir`（注意字段名是 `subagent`，不是 `subagents`）、sessions 与 workspace 存储默认路径由它派生。
- **2 处**旁路 Settings 的硬编码（`storage/workspace/file.py:7`、`storage/session/factory.py:28`）与 `core/agent/factory.py:59` 改读 Settings。`channels/feishu/handler.py:138` 与 `webhook.py:65` 的 `Path.home() / ".zeyi/workspaces"` 是**默认值**（`workspace_base: Path | None = None` 之后的 `or` 回退），装配时一律被覆盖：`app.py:166` 从 `settings.workspaces.default` 派生 `workspace_base` → `app.py:264` 传给 `FeishuChannelPlugin`（类定义在 `channels/feishu/webhook.py:31`，接收于 `:44`）→ 存为 `self._workspace_base`（`webhook.py:65` 的 `or` 左侧）→ 构造 `FeishuContext` 时显式传 `workspace_base=self._workspace_base`（`webhook.py:173`）。`handler.py:138` 是 `FeishuContext` 的 dataclass 字段默认值，同样被显式传参覆盖。因此这两个默认值在装配后的路径上不可达，**P0 不改这两个文件**——E8 的文件集合因此不含 `channels/feishu/*`，与 Non-Goals 一致。
- `CONFIG_SEARCH_PATHS`：只**去掉**两条 `~/.zeyi`，**不加入**产品配置路径。理由：引擎的隐式搜索会被引擎测试与 `create_app()` 无参路径触发；把产品配置加进去等于让测试去读真实用户配置，也让引擎默认行为依赖产品文件。保留的 `zeyi` CLI 与 SDK 通过数据根默认值对齐；配置对齐的差异登记为已知限制（任务 1.9）。
- `_ensure_example_config` 写数据根。

### D7. 模型配置：默认显式、导入用真解析

- 默认：供应商 DeepSeek，端点 `https://api.deepseek.com`，密钥变量 `DEEPSEEK_API_KEY`；`agent.default_model` **显式**设置且必须**在某供应商的 `models` 里声明过**（仅"可路由"会让未声明模型被前缀规则放行，首轮才在 API 侧失败）；`models` 为每个可用模型填 `modalities`。
- 导入：`agent.providers_from_opencode: {path, providers: [...]}`。
  - **真 JSONC 解析**（行/块注释、尾逗号），不逐行正则去注释——真实配置里 9 个供应商的 `baseURL` 全含 `http://`。
  - 密钥三种形式：明文、`{env:VAR}`、`{file:path}`。`{env:}` 未设或仅空白视为缺失；`{file:}` 去掉**首尾**所有空白与 CR/LF（首部也要去，否则 BOM 或前导空格会变成首轮 401）。不满足则启动失败并指出变量名/路径。
  - 只接受 `@ai-sdk/openai-compatible` 与 `@ai-sdk/openai`；其他报错并列出可导入项。
  - 优先级：`providers` 列表顺序即优先级；同一模型多处声明取最靠前者并输出一次说明；导入名与内置同名时拒绝。
  - 密钥只在内存；日志与异常统一掩码。

### D8. 首次启动安全

- `server.host` 默认 `127.0.0.1`。`scripts/start.sh` 改为启动产品形态；**容器内监听保持 `0.0.0.0`**（容器里绑回环会让发布端口不可达），对外由 `docker-compose.yml` 的发布端口绑回环决定（`127.0.0.1:8000:8000`）。容器形态的完整验收在 P4。
- `web.jwt_secret` 与默认管理员口令：首次启动若仍是引擎公开字面量则随机生成并写入 `data_root/credentials/web.json`。**顺序固定**：先判定内容（是公开字面量则重生成），**最后**收紧权限到 0600——重新生成 MUST 以临时文件 + `rename` 替换（不是原地 `open(...)` 覆盖），替换后权限是 umask 默认值，所以收紧必须在其后；顺序颠倒会让漏洞复活。**为什么强制 rename**：原地写会跟随符号链接——`data_root` 里若存在指向 `~/.bashrc` 之类的 `web.json` 符号链接，原地写就变成向任意文件写入；`rename` 换的是目录项本身，符号链接被替换而非被穿过。chmod 失败按写入失败处理（退出进程）。
- 默认用户 `tier_default` 不得为 `yolo`，改 `approval`。
- 验证：真实启动后看监听地址（`lsof`）、无 token 401、有 token 可聊、文件权限 600、局域网访问被拒。

### D9. 三个记忆工具

`memory_search(query, layer?, limit?)`、`memory_get(entry_id)`、`memory_explain(entry_id)`，**仅在解析到所有者作用域（`personal`）的会话可用**，按所有者键。`guest` 与 `legacy` 两档都不可用——这三个是本 change 新增的工具，在飞书等未覆盖渠道里不开放（见 D5 读写规则表）。

- `search` → `MemoryStore.search`；`get` → `index_get` 命中；`explain` → `source_session_id`、`created_at`、`updated_at`、`use_count`、`status` 与所在层。
- **诚实边界**：`MemoryEntry` 没有"被替代"链（GT §A6）。`explain` 只报告既有字段；工具描述与人格不得声称能显示替代链。这是原设计文档 §8 那句"返回被替代链"的**取代**（任务 12.7 回填）。
- `guest` 与 `legacy` 会话调用时返回明确的不可用原因，不返回空结果（空结果会被误读成"没有记忆"）。提示词里的工具清单是进程级派生的，工具在这两档会话里仍会出现在清单中——这是已知取舍：运行时返回明确原因，而不是为每个会话重建工具清单（后者需要 runner 按会话过滤工具，P0 不做，登记进 KNOWN-ISSUES）。
- 描述首行独立可读（提示词只取首行，`system_prompt.py:72`）。

### D10. 前端

- 品牌串收敛到 `web/src/lib/brand.ts`：`MessageBubble.tsx`、`Chat.tsx`、`Login.tsx`、`index.html`、`EmptyStateSuggestions.tsx` 改读它；`web/package.json` 的 `name` 同步改名。localStorage 键 `zeyi-theme`（`web/src/stores/ui.ts:4`）与 `zeyi-permission-tier`（`web/src/stores/permission.ts:5`，另在 `index.html:10` 内联读取）**保留**并在 brand.ts 集中定义、写明理由。
- `Chat.tsx:100` 的 `conv_${Date.now()}` 兜底删除：拿不到会话就重试建立真实会话，仍失败则向用户报错。
- 品牌属于展示层，不单独占 capability；其可验行为（会话兜底）归 `memory-scope`。

## Risks / Trade-offs

| 风险 | 应对 |
|---|---|
| 合并提交巨大 | 同名冲突只有 `README.md`、`.gitignore`（后者排除 `openspec/`） |
| `pre-push` 两个 range 分支漏改 | 三组真实用例：推新分支、推已存在远端分支、伪造作者被拒 |
| 记忆作用域改动使既有断言变红 | 逐文件列出（第 6 组），与实现同提交 |
| 只改估算不改裁剪 | 混排文本裁剪后重新估算 ≤ 预算；grep 同时匹配 `//` 与 `*` |
| 中文工具段挤掉 l1/bootstrap | 预算测试用真实人格，覆盖非人格段存活 |
| 第二个网页账号拿到所有者记忆 | 所有者绑定白名单；多于一个网页用户且白名单为空时启动失败；账号标识整段相等匹配；标识含 `:` 或首尾空白时启动失败 |
| 飞书会话（含群里任一成员的反应）落进所有者记忆 | 未知前缀一律 `legacy` 原样透传，规则表里不留"其它前缀 → 个人"兜底；6.3(e) 用飞书形状的键做 RED |
| 网页账号标识 `alice` / `alice2` 互相越权 | 6.7 改根键相等或带分隔符前缀；记忆路径用整段相等，不复用 `startswith` |
| 首次启动写凭据失败 | 退出进程并说明，不回落公开字面量 |
| reload 下崩溃留僵尸端口 | 生产形态不用 reload；`dev` 标注仅开发用 |
| 测试环境未装 dev 依赖导致回归跑不起来 | 安装 `-e ".[all,dev]"` 写进任务 1.5/1.6 |
| `python-docx` 缺失掩盖真实回归 | 登记 PEF，基线数字进测试报告 |

## Migration Plan

1. 基线：在 **zeyi 检出目录**跑 `pytest tests/unit tests/integration -m "not e2e"`，记录数字。
2. 合并提交（upstream remote、钩子两个分支、`.gitignore` 排除 `openspec/`）。
3. 合并后的树：构建 `web/dist` → 建 venv → `pip install -e ".[all,dev]"`；此后所有回归在新树里跑并与第 1 步比对。
4. E1–E9 按 tasks 顺序实现，每组 RED→GREEN；既有断言同步更新与实现同提交。
5. 全量回归 + 真实服务验证（`opensteward serve`）：监听地址、缺密钥报错、导入模型对话、跨会话召回、中文预算。
6. 回退：全部在分支上，`git reset --hard <合并前>`；不涉及用户数据迁移。

## Open Questions

无。会影响 spec、方案或任务拆分的未知项已在 D2（registrar 带 deps）、D3（serve/dev 与首启配置）、D4（裁剪用前缀二分 + hardening 改语义）、D5（P0 只覆盖网页通道）当场决定。

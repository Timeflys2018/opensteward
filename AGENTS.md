# AGENTS.md

## 提交账号（强制）

本仓库只允许 GitHub 账号 `Timeflys2018` 开发、提交和推送。

- 提交身份：`Timeflys2018 <42441638+Timeflys2018@users.noreply.github.com>`
- 不得使用全局 git 身份（如公司邮箱）提交，不得修改上述本地配置。
- `.githooks/` 中的 pre-commit / pre-push 钩子会拒绝其他身份的提交和推送。

新克隆后执行一次：

```sh
git config user.name "Timeflys2018"
git config user.email "42441638+Timeflys2018@users.noreply.github.com"
git config user.useConfigOnly true
git config credential.https://github.com.username Timeflys2018
git config core.hooksPath .githooks
```

## 与上游引擎同步

引擎 `zeyi` 从 <https://github.com/Timeflys2018/zeyi.git> 以 `upstream` remote 跟踪，带完整 git 历史合并进来，包名保持不变。

```sh
git fetch upstream
git log --oneline upstream/main -5          # 看有什么新提交
git merge upstream/main                     # 同步（通常只有 .gitignore/README 之外的冲突）
.venv/bin/python -m pytest tests/unit tests/integration -m "not e2e" -q
```

注意：上游 371 个提交里 370 个的作者不是本仓要求的身份，因此 `.githooks/pre-push` 用 `git log <sha> --not <refs/remotes/*>` 只校验**本仓新增**的提交。不要把它改回 `$remote_sha..$local_sha`——那样会把上游历史当成违规提交，任何推送都过不去。

## 引擎改动登记表

改引擎前先读这张表，改完必须同步更新。**这张表的文件清单以 `openspec/changes/archive/2026-12-05-p0-merge-zeyi-and-skeleton/design.md` 的 E 表为唯一权威**；两者不一致时以 E 表为准并修正此表。（新的引擎改动另开 change，届时以该 change 的 `design.md` E 表为准。）

| # | 文件 | 改动内容 |
|---|---|---|
| E1 | `src/zeyi/app.py` | `create_app(extensions=None)` 用注入的 `Settings` 注册路由并存入 `app.state`；运行路径不再隐式调用 `load_settings()`；**会话存储是否落盘改读真实 `settings.storage`（原处新建只带 backend 的 `StorageSettings`，丢掉其余存储配置）并把目录钉在 `settings.data_root/sessions`** |
| E1 | `src/opensteward/app.py`（新增） | `build_extensions` / `create_app_ext` / `create_app`（零参数）/ `serve` / `dev` / `main` |
| E2 | `src/zeyi/core/agent/factory.py` | 接受 `persona` / `skill_provider` / `tool_registrar(tools, deps)`；`SkillViewTool` 绑定注入后的提供者；**无条件**校验 `get_skill_detail` |
| E3 | `src/zeyi/core/hooks.py` | `SkillProvider` 协议补 `get_skill_detail` |
| E3 | `src/zeyi/core/agent/tools/skill_view.py` | 区分"正文为空"与"技能不存在" |
| E4 | `src/zeyi/core/agent/system_prompt.py` | 人格拆 core/appendix；身份由注入提供；估算与裁剪改调 `tokens.py` |
| E4 | `src/zeyi/core/agent/runner.py` | 同上：5 处 `len//4` 折算点改调 `estimate_tokens` |
| E4 | `src/zeyi/core/agent/compaction/hardening.py` | 超长阈值由字符数改为**按估算 token 比较**（语义变更） |
| E5 | `src/zeyi/core/tokens.py`（新增） | `estimate_tokens` / `truncate_to_tokens`；不提供 `chars_for_tokens` |
| E5 | `src/zeyi/core/agent/compaction/planning.py` | 改调 `tokens.py` |
| E6 | `src/zeyi/memory_scope.py`（新增） | `memory_scope_of(session_id, *, owner) -> MemoryScope(kind, key)`，`kind ∈ {personal, guest, legacy}` |
| E6 | `src/zeyi/core/agent/tools/memorize.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/agent/tools/forget.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/memory_archive.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/sop_extraction.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/context_engine.py` | 两处 `_derive_session_key` 调用点（`:127`、`:151`）改调 `memory_scope` |
| E6 | `src/zeyi/_resources.py` | SDK 按标识解析（`sdk:` → 个人） |
| E7 | `src/zeyi/core/commands/memory.py` | 记忆命令按作用域分流：个人读所有者键，非所有者拒绝，未覆盖渠道保持原样 |
| E7 | `src/zeyi/core/commands/curator.py` | 同上 |
| E8 | `src/zeyi/infra/settings.py` | `data_root` 派生各路径；`CONFIG_SEARCH_PATHS` 去掉两条 `~/.zeyi`；`_ensure_example_config` 写数据根；**`storage.session_backend` 默认 `memory` → `sqlite`**（原默认等于重启即丢历史，与 SDK 侧默认不一致） |
| E8 | `src/zeyi/storage/workspace/file.py` | 路径改读 Settings（原硬编码 `~/.zeyi/workspaces`） |
| E8 | `src/zeyi/storage/session/factory.py` | 路径改读 Settings（原硬编码 `~/.zeyi/sessions`） |
| E9 | `pyproject.toml` | 名称 `opensteward`、license MIT、`all` extra 指向自身、入口 `opensteward` 并保留 `zeyi`/`zeyi-skill`、packages 含 `src/opensteward` |
| E9 | `scripts/start.sh` | 改为启动产品形态 |
| E9 | `scripts/install.sh` | 改为从源码树安装到数据根，包装器名 `opensteward` |
| E9 | `docker-compose.yml` | 发布端口绑回环 `127.0.0.1:8000:8000` |
| E10 | `src/zeyi/channels/web/spa.py` | 入口文档 `no-cache`、`assets/*` 长期不可变缓存（原两者都不发 `Cache-Control`，浏览器会启发式缓存 `index.html`，部署后长期跑旧 bundle） |

| E11 | `src/zeyi/channels/web/chat.py` | `web_session_id(user_id, conversation_id)` 统一会话键派生；`chat.send` 与 `handle_tool_approve` 都必须用它。**修的是一个 blocker**：前端发裸 uuid，登记审批 pending 用 `web:{user}:{conv}`，回传却用裸 uuid 查——键永不相等，任何需审批的工具都只能等 60 秒超时被拒（真机审计日志 `decided_by=auto:timeout, elapsed_ms=60000`）。原 `test_stores_decision` 断言的正是这个错误行为，已一并改正 |

| E12 | `src/zeyi/app.py` | `AppExtensions.on_startup` 启动钩子：产品层据此在引擎启动完成后挂后台循环（P2 的调度），spawn 的任务归 `TaskManager` 管、关停随 drain 取消 |

| E13 | `src/zeyi/app.py` | 抽出模块级 `spa_dist_dir()`（保留 `src/zeyi/web/dist` 与仓库 `web/dist` 两个候选），`create_app` 改调它。**给测试留的缝**：测「产品路由不被 SPA 的 `/` 挂载遮蔽」必须能替换前端产物目录，否则只能去造/删真实的 `web/dist`（本机真实构建产物，并行跑互相踩）。**同时提醒**：引擎在 `create_app` 末尾 `mount("/")`，产品层拿到 app 之后 `include_router` 会被遮蔽——必须先 include 再原地重排路由表（P5 的 `_assemble()` 有实现与测试） |
| E14 | `src/zeyi/channels/feishu/webhook.py` | `start()` 里 `probe_bot_identity()` 失败时**不许向上抛**：记 `disconnected` 并 return。**修的是一个 blocker**：P6 在界面里填错 appId/appSecret 并开启入站后重启，引擎向飞书换令牌失败 `ObtainAccessTokenException`，整个应用起不来——用户于是打不开设置界面，也就无法把凭据改回去，只能手改配置文件才救得回来。凭据错误与网络不可达都是运行期可恢复，正确处置是这条通道自己停用 |
| E14 | `src/zeyi/app.py` | 飞书通道日志按**真实状态**写（原先是无条件 `Feishu channel started`）：`start()` 失败返回后仍打印"已启动"，与 `disconnected` 自相矛盾；另补 `Awaitable` 导入（E12 的 `on_startup` 注解用到但没导入） |
| E15 | `src/zeyi/channels/web/passwords.py`（新增） | PBKDF2-SHA256 口令摘要（`pbkdf2_sha256$迭代$salt$digest`）与 `verify_password`：摘要按算法常量时间校验；**旧明文**仍按常量时间比较（兼容直接写在配置 `channels.web.users` 里的账号）；空值与格式损坏的摘要一律不通过 |
| E15 | `src/zeyi/channels/web/auth_routes.py` | 登录校验从 `hmac.compare_digest(user.password, ...)` 改为 `verify_password(user.password, ...)`：产品层写进 `web.users` 的是摘要而不是明文（旧明文账号照常能登） |
| E15 | `src/zeyi/memory_scope.py` | `OwnerSpec` 去掉 `frozen=True` 并新增 `set_web_user_ids()`：首次设置页改了用户名后要**原地**更新唯一的 `OwnerSpec` 实例（工具、上下文引擎、巡检循环持有的是同一个引用）；换新对象改不到它们手里的引用，新名字的记忆会掉进 `guest:` |
| E16 | `src/zeyi/core/agent/llm.py` | `LLMClient.stream` 在调 litellm 之前校验供应商 `apiKey`：缺失抛 `LLMError(AUTH_ERROR)` 并点名供应商（不然 litellm 拿它自己的 `OPENAI_API_KEY` 报认证失败，用户不知道填哪）；`ollama`/`lm_studio`/`llamafile` 这类本机无密钥供应商放行。`_resolve_credentials` 多返回 provider 名供报错用 |

`src/zeyi/` 下共 **26 个文件**（19 个既有 + 3 个新增：`tokens.py`、`memory_scope.py`，以及 E13 抽出的 `spa_dist_dir()` 仍在 `app.py` 内；另加 E14 改到的 `channels/feishu/webhook.py` 与 E16 改到的 `core/agent/llm.py`）。`channels/feishu/*` 原先**不在表内**（P0 不改它的任何文件：`handler.py:138`/`webhook.py:65` 的默认值在装配时已被 `app.py` 注入覆盖，见对应 change 的 design D6）；**P6 起是例外**——E14 改了 `webhook.py` 的启动容错，理由是该缺陷会让填错凭据的用户连设置界面都打不开。

## 技能导出与镜像（P1 起）

产品能把一份**外部只读技能导出**变成模型可用的技能目录。开关只有一个：配置文件里的
`skills_dirs`（或环境变量 `OPENSTEWARD_SKILLS_DIRS`，冒号分隔）。注意键名是下划线——
引擎 `Settings` 是 `extra=forbid`，写成 `skillsDirs` 会让启动直接失败。

```jsonc
{
  "skills_dirs": ["/path/to/muse/skills"]   // 相对路径相对**配置文件所在目录**解析
}
```

运行期产物都落在数据根（`~/.opensteward`），**都不入库**：

| 落点 | 内容 | 何时产生 |
|---|---|---|
| `skills-mirror/<dir>/` | 技能目录的完整副本（文本路径已改写、权限位保留） | 启动时按内容哈希增量重建 |
| `skills-report.json` | 67 条分级审计（级别、理由、缺失清单、是否进提示词） | 首次对话后，分级重算时重写 |

**未配置 `skills_dirs` 时两者都不产生**——技能来源与未引入该能力的版本逐字相同。

判级的唯一真相源是**活的工具注册表**：`direct` = 目标工具都在（含等价实现）、
`partial` = 只有近似实现或引用了缺失资源、`unavailable` = 有工具在本机不存在。
所以 P3 的 `browser_*` 一落地，相关技能会自动从不可用翻过来，
**不要手工维护可用清单**。

反向提醒（实测）：P2 的 `cron_*` 落地后翻转数是 **0**——8 个提到 `cron.*` 的技能
每个都同时缺 `browser.*`/`map.*` 等其他工具。别把"注册了新工具"当成"技能会变多"。

改这块之前先读 `openspec/specs/skill-catalog/spec.md` 与 `docs/reports/2026-12-05-p1-skill-catalog.md`；
三个容易踩的坑：镜像文件**没有 frontmatter**（不能调 `parse_skill_file`）、
`/opt/muse/assets/<rest>` 要按**导出根**的 `skills/<rest>` 解析、
`skill_view` 与索引必须用**同一份**判据（否则不可用技能能被读出来）。

## 连接器（P1 起）

沿用 Muse 的形态：**一个 CLI + 一份 `CONNECTOR.md`**，模型读说明后经 `bash` 调用。
`src/opensteward/connectors/<id>/` 下放这两样，外加 `connector.yaml`。

```yaml
id: feishu
title: 飞书
status: active          # active | planned
cli: opensteward feishu    # 模型应调用的命令前缀；没有入口就写 ""（不要省略）
bins: []                # 本机可执行文件，缺任一即不可用
env: []                 # 必需环境变量
required_config:        # 必需配置项，缺任一即不可用
  - channels.feishu.appId
  - channels.feishu.appSecret
capabilities: [...]
```

可用性由 `probe()` 四项实时判定（`status`/`bins`/`env`/`required_config`），
**每次调用都重新判**——装了 CLI 不必重启；`connector_search` 把 `cli` 一并返回，
模型不用猜前缀。

三条机械约束（`tests/integration/test_connector_docs.py`，改这块前先读）：

- `cli` 的前缀必须在本进程可解析（`opensteward` → 子命令真实存在）。
- `mico` 的 `CONNECTOR.md` 必须与 `mico --help` **双向**一致（漏写或写错都算失败）。
- `status: planned` 的连接器文档必须明说"未实现"，且 `cli` 为空。

飞书的分工要记清：引擎的飞书通道是**入站**的（用户先说话才触发），
`opensteward feishu probe|send|read` 是**主动**那一半，复用同一个 `FeishuClient`。
引擎若将来提供 `send_text`，`connectors/feishu/transport.py` 里的直连实现要改调它
（那里有注释标注）。

## 定时任务（P2 起）

数据在 `<数据根>/opensteward.db`（SQLite WAL），**独立于**引擎的会话库与记忆库——
混进去等于让自己的 ALTER 和上游迁移打架。三张表：`cron_jobs`、`cron_runs`、`notifications`。

三件必须记牢的事：

- **是轮询不是监听**。到点看一眼，两次检查之间的变化会漏；文案不许承诺"一变就通知"。
  停机期间错过多次只补跑一次，其余记 `missed`——补发 24 条过期结论是噪音。
- **运行历史才是真相**。用户问"跑了吗/为什么停了"，答案来自 `cron_runs` 与 `status`，
  不来自调度表。
- **任务会话键必须是 `web:{owner}:cron:{job}`**。裸 `cron:` 前缀在 `memory_scope_of` 里
  落进 `legacy`（键就是整串），任务于是读不到用户记忆。`web:` 前缀才解析成 `personal`。
  这个键不会污染用户的会话列表：列表按 `session_history.session_key` 查，而该表只由
  `set_current_session_id` 写，`ensure_session` 不写它。

后台审批走**任务级预授权**（`approval.py`）：条目形如 `{tool, target}`，命中才放行，
`*` 直接丢弃。两条来自实测的约束：

- 没有钩子时引擎**并不会**一律拒绝——非 forced 的调用走 `auto:not-gated` 自动放行，
  只有 MCP 的 `forced_tier` 调用被 `auto:no-hook` 拒绝。所以"我们有钩子"本身不是安全保证，
  `should_gate` 必须真的把要管的工具报上去。
- 批准判定只看**字面** `"deny"`：返回 `"wait"` 等于放行。所以钩子只产出 approve/deny，
  不实现"等待"语义。

调度循环经 `AppExtensions.on_startup`（引擎改动 **E12**）在引擎启动后交给 `TaskManager`，
关停时随 drain 一起取消。工具在 registrar 里构造，此刻执行器还不存在——**必须晚绑定**
（传 `lambda: runtime.runner`），否则 `cron_run` 永远回"没有可用的执行器"（真机踩过）。

反向提醒（实测）：`cron_*` 注册后技能翻转数是 **0**——8 个提到 `cron.*` 的技能每个都同时缺
`browser.*`/`map.*`。别把"注册了新工具"当成"技能会变多"。

## 浏览器（P3 起）

`src/opensteward/browser/` 用**系统 Chrome + CDP**，不引入 Playwright：Python 包要连带下
约 200 MB 浏览器，而产品要用的本来就是用户机器上的浏览器。只依赖极小一组 CDP 方法
（`Page.navigate` / `Runtime.evaluate` / `Page.captureScreenshot` / `Target.getTargets`），
协议实测 1.3 稳定。

三条实现要点：

- **惰性 + 单实例**：首次调用 `browser_*` 才启动；一个进程一个 Chrome，profile 在
  `<数据根>/browser/profile`，调试端口绑回环且**取系统分配的空闲端口**（别写死，会和开发工具撞）。
- **必须能关停**：`close()` 与 `atexit` 双保险，否则 `kill -9` 之外都会留孤儿进程。
- **截图按上限删旧**（默认 50 张），命名带自增序号——毫秒时间戳会撞，同毫秒连拍会互相覆盖。

首版**只有只读工具**（browse/open/search/find/windows/screenshot）。点击与输入必须成对出现
（点开表单 → 填 → 提交），拆开会让模型中途丢上下文，后台点错按钮也不可撤销；写入留 P3.1，
配按元素/表单的审批粒度一起做。

真导出实测：`browser_*` 进表后技能分布 5/2/60 → **17/8/42**，16 个技能翻档——这兑现了
P2 报告里"真正带来翻转的是 browser 族"的预测。

踩过的坑（都是测试逼出来的）：CDP 通道断开时错误必须说出**哪个方法**没完成；显式配置的
`browser.executable` 不可用时**不许静默换用别的浏览器**（那是掩盖配置错误）；截图命名必须
带序号。

## 主动记忆（P4 起）

`src/opensteward/memory/` 在后台把"用户说过的话"变成长期事实，**不依赖模型主动调 `memorize`**。
这是"会长期记住你"与"一个会话内记住你"的分界。

四条不能破的约束：

- **只喂用户消息**。助手输出是我们的推测，写进长期记忆会自我强化——下次检索到它又被当成
  用户事实强化一遍。`new_user_messages` 只取 `role == "user"`。
- **宁少勿滥**。解析失败、空数组、字段不全一律零写入；去重阈值 0.8 偏保守，宁可多一条也
  不要误合并。
- **写入走 memorize 的同一条路径**（同一 `MemoryEntry`、同一把 `owner.personal_key`）。
  另建一套存储会让检索"一半看不见"。
- **水位只前进不后退**（`proactive_state` 表）。倒退会让同一段对话被反复抽取、既重复记忆
  又白烧 token。

开关在配置里：`proactive_memory.enabled / min_messages / interval_seconds`，与其他产品层
键一样必须在校验前剥离（引擎 `Settings` 是 `extra=forbid`）。**关闭后连会话都不读**。

删除有个坑（真机踩过，`docs/reports/2026-12-06-p4-proactive.md`）：引擎的 `forget`
只查 `procedures` 表，够不到 `facts` 表里的用户事实；`index_get` 也看不到它们。
所以产品层自带 `memory_forget`：按 ID 直查 `facts`/`procedures`，按内容先收敛成强匹配
（包含或 Jaccard ≥ 0.6），唯一才删、多条列候选——猜错就是删错。

目标追踪目前**只作为 `goal` 类事实存在**，没有独立的进度/子任务工具集：硬塞进抽取器会让
两者都做不实。

## 设置与连接器配置（P6 起）

用户在界面里填连接器配置，**保存后看到的是"现在能不能用"，不是"保存成功"**。

```jsonc
// 密钥不写进主配置；主配置只留引用
"channels": { "feishu": {
  "appId": "cli_xxx",
  "appSecret": "{file:~/.opensteward/secrets/feishu-appSecret}",
  "enabled": true
}}
```

| 落点 | 内容 | 权限 |
|---|---|---|
| `opensteward.json` | 可公开的标识与开关 | 默认 |
| `secrets/<连接器id>-<字段>` | 密钥本体（一个密钥一个文件） | 0600 |

四条容易踩的：

- **通道密钥必须被装载解析**（`_resolve_channel_secrets`）。只让"可用性判定"那一层解析
  是最坏的假绿：界面说可用，引擎拿到的是字面 `{file:...}` 串，第一次换令牌就失败。
  解析失败**置空不抛**——抛就复活了"填错凭据连设置界面都打不开"。
- **写前校验要与启动装载同判**（`validate_engine`）。它走同一条流水线，只省掉会写盘的
  `apply_credentials`。少一步就放过"保存时不说、启动时必炸"的配置。
  `validate_engine` **不得修改调用方的 dict**（`dict(data)` 是浅拷贝）。
- **`connector_search` 不能持有启动快照**。改配置后工具仍按旧值报缺配置，就是
  "保存后立刻可用"是假的。传可调用对象，每次取当前值。
- **能力要能分条判定**（`capabilities` 支持 `{name, requires}`）。飞书填了凭据就该能
  **主动发**，但要能**被动收**还得开 `channels.feishu.enabled`；合成一条必然对一半。

密钥名由 `连接器 id + 配置路径末段` 拼出，**不允许 yaml 决定写哪个文件**，且拒绝
`/ \ { } ..` 与空——否则一份自定义 `connector.yaml` 就能往数据根外写文件，或让
`{file:...}` 匹配不上而把引用串当密钥用。

## 模型密钥（用户自填，不能依赖作者的网关）

别人用这个产品时要填**自己的**模型密钥，不能沿用开发机上的 `MIFY_GATEWAY_KEY`。四条：

- **启动不再因为缺密钥而失败**。缺密钥时 `missing_model_key(settings)` 只给一句可操作的话；
  服务起得来，界面才有地方填（旧行为 `require_model_key` 在 `build_extensions` 里抛
  `ConfigError`，等于把唯一的配置入口关在门外）。失败提前到**发起对话**：`LLMClient.stream`
  先校验 `apiKey`，缺失抛 `LLMError(AUTH_ERROR)` 并点名供应商（E16）——不然 litellm
  会拿它自己的 `OPENAI_API_KEY` 报认证失败。Ollama 这类本机无密钥供应商放行。
- **`{env:VAR}` / `{file:path}` 解不开不许把服务挡在门外**（`_resolve_provider_keys`
  置空 + 告警）。真机踩到：配置里是 `{env:MIFY_GATEWAY_KEY}`，在没 export 的 shell 里
  `scripts/desktop.sh` 整个起不来、界面打不开，也就无从把密钥填进去。`load_with_skills`
  与 `validate_engine` 同判"按未配置"；缺的那把由 `missing_model_key` 报给界面。
- **密钥只进 secrets 文件**：`POST /api/settings/model` 把 key 写进
  `secrets/<provider>-apiKey`（0600），主配置里是 `{file:...}` 引用；响应只回 `api_key_set`，
  永不回显；空 key 表示不改。
- **保存后立刻生效**：`settings` 与 `runner_deps.llm` 共享同一批 `ProviderSettings`
  对象（`LLMClient` 浅拷贝了 providers 字典），所以只能原地改属性、不能换新对象——
  换新对象时 LLM 客户端手里的仍是旧的。默认模型同理要同步改 `llm.default_model`。
- **写回前把 `ModelEntry` 转成 JSON**（`model_dump(mode="json")`）：`modalities` 是 `set`，
  直接 dump 写盘会 `TypeError`（保存接口 500）。模态集合排序后再写，文件才稳定。

`scripts/desktop.sh` 不再从本机 opencode 配置里取 `MIFY_GATEWAY_KEY`——那是开发机的密钥，
发布给别人的壳里不能带。

## Library 文件浏览（P7 起）

只读文件浏览，暴露产品自己产出的东西（截图 / 工作区 / 引擎工作区 / 报告）。

**集合在代码里登记，客户端只给「集合 id + 集合内相对路径」**——数据根里
`credentials/` 与 `secrets/` 就在隔壁，任何"按客户端路径读文件"的接口都是把它们
变成可下载。

```python
resolve_entry(data_root, collection_id, relative)  # 唯一的判定入口
```

四条不能破：

- 归一化用 `resolve()` 之后 `is_relative_to()`，**不用字符串前缀**——
  `workspaces-evil` 与 `workspaces` 只是前缀相同。
- **绝对路径要拒绝，不能 strip 前导斜杠**：否则 `/etc/passwd` 会被改写成
  "集合里的 `etc/passwd`"，语义变了。
- **下载与预览共用同一个 `resolve_entry`**。两套判定必然分歧（E11 付过学费）。
- 未知类型与 `.html`/`.svg`/`.xhtml`/`.xml` 一律 `application/octet-stream` + `nosniff`。
  用户可写的文件绝不能被当 HTML 在本站执行。

逃逸的符号链接：列目录时过滤、直接访问时拒绝。集合根**自己**是符号链接要能工作
（把 `workspaces` 链到外置盘是常见用法），所以先拼再 `resolve()`。

`reports` 集合只暴露点名的文件：数据根根目录还有 `opensteward.db` 与 `opensteward.json`。

下载必须走 **fetch + blob**，不能用裸 `<a href>`：鉴权是 `Authorization` 头，
裸链接带不上，浏览器里必然 401。

## 消息全文搜索（P8 起）

索引建在产品库 `opensteward.db`（`search_docs` + `search_fts`），**不塞进引擎会话库**。
补齐器只读引擎库（`mode=ro`）。

**中文必须按双字词搜。** SQLite 自带的两个分词器都不行（实测）：

| 分词器 | 搜 `咖啡` | 搜 `咖啡因` |
|---|---|---|
| `unicode61` | 0 条（整段中文当一个词） | 0 条 |
| `trigram` | 0 条（要求 ≥3 字符） | 1 条 |

所以在索引侧做二分法（`手冲咖啡` → `手冲 冲咖 咖啡`），查询按同规则切、多 token `AND`。

三件必须记牢：

- **归属键是 `session_id`，不是 `sessions.session_key`。** 真库 22/26 个会话该列为
  **空串**（引擎常规对话路径不写它），`.get(sid, sid)` 的默认值永远不生效。web 通道的
  `session_id` 本身就是 `web:{user}:{conv}`。踩过：1833/1868 条索引被归属过滤掉，
  搜什么都 0 条。
- **补齐要键集翻页，不能 `DESC LIMIT` 后再过滤。** 窗口停住后索引不再增长，界面上
  只表现为"老消息搜不到"。踩过：连跑 4 次 indexed 依次 170/0/0/0。
- **归属过滤下推到 SQL**（前缀 `web:{user}:`，与引擎侧同口径）。后置过滤会让别人的
  命中把 LIMIT 占满，用户自己有命中却得到 0 条还报 `truncated=false`。

`entry_id` 只有 32 bit（会话内唯一），主键必须是 `(session_id, entry_id)`，
否则跨会话同 id 会互相删掉。

测试夹具要用**真实 schema**：把会话键塞进 `workspace_id`（真库恒为 `default`）
会让上面第一条的假绿永远测不到。

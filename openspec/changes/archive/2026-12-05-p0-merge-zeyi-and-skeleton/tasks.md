# Tasks

依赖顺序：1（合并 + 可安装）→ 2（计量）→ 3（组合根）→ 4（注入）→ 5（人格 + 按真人核定预算）→ 6（记忆作用域，仅网页通道）→ 7（数据根 + 真启动）→ 8（模型配置）→ 9（首次启动安全）→ 10（记忆工具）→ 11（前端）→ 12（集成）。

引擎改动编号只在 `design.md` 的 E 表定义（E1–E9）；组 8、10、11 是产品层，不属 E 表。P0 **不改** `channels/feishu/*` 的任何文件——飞书记忆语义随 P1 连接器一起做；未知前缀（含 `feishu:*`）的会话标识按既有键原样透传，见 `design.md` D5。

## 1. 合并、可安装、钩子

- [x] 1.1 在 **zeyi 检出目录**（`.venv` 在那里）跑 `.venv/bin/python -m pytest tests/unit tests/integration -m "not e2e" -q`，保存输出。验证：出现 `10 failed`，且为 6 个 `test_office_read` + 4 个 `TestEndToEndPipeline`（若不同，逐条查明并先登记 PEF）
- [x] 1.2 加 `upstream` remote 并 fetch。验证：`git remote -v` 含 `upstream https://github.com/Timeflys2018/zeyi.git`；`git rev-parse upstream/main` = `dfa88fc…`
- [x] 1.3 改 `.githooks/pre-push`：**两个 range 分支**都排除 `upstream`。验证三组真实用例：(a) 推含上游历史的新分支不被拒；(b) 向**已存在的远端分支**推送（合并后推 main 的真实形态）不被拒；(c) `--no-verify` 造的冒充他人作者提交被拒并打印
- [x] 1.4 `git merge --allow-unrelated-histories upstream/main` 并解决冲突；`.gitignore` 取并集时**排除 `openspec/`**，并逐条判定并集带来的其他规则（`dist/` 会忽略 `web/dist`，正确；`zeyi.json`/`configs/zeyi.json` 是用户本地配置，正确）。**`.omo/` 不需要新增整目录规则**：opensteward 现在**没有** `.omo` 规则（`git check-ignore .omo/` 当前非零），本地只有 `.omo/run-continuation/` 一个会话状态文件；zeyi 并集带来的 `.omo/run-continuation/`、`.omo/ulw-research/` 两条正好覆盖它，而 zeyi 自己入库的 `.omo/plans/*`（5 个文件）随合并进入本仓并保持入库——再加一条 `.omo/` 整目录规则会与这批入库文件冲突，故不加。**README.md 冲突取 opensteward 侧**并补上"先构建前端再安装"的步骤。验证：冲突只在 `README.md` 与 `.gitignore`；`git merge upstream/main` 二次输出 `Already up to date.`；`git check-ignore openspec/` 非零；`git check-ignore .omo/run-continuation/` **成功**；`git check-ignore web/dist` **成功**（构建产物不入库）；`git ls-files .omo/` 仍有 5 个 `plans/` 文件；`README.md` 含构建步骤
- [x] 1.5 合并后的树先能装：`cd web && npm ci && npm run build` 产出 `web/dist`，再 `python -m venv .venv && .venv/bin/pip install -e ".[all,dev]"`（**含 dev**：`pytest`/`respx`/`ruff`/`mypy` 都在 dev extra 里，不装则后续所有回归命令跑不起来）。**用 npm 而不是 bun/pnpm**：仓库既有 5 处前端构建全是 npm（`Dockerfile:5` 的 `npm ci`、`scripts/{build,build-frontend,dev-frontend,start}.sh`），`web/package-lock.json` 已入库；换工具会引入第三份锁文件，与 `npm ci` 的确定性安装冲突。验证：`web/dist/index.html` 存在；安装退出码 0；`.venv/bin/python -m pytest --version` 可用；`git ls-files web/ | grep -c lock` = 2（不新增锁文件）
- [x] 1.6 改 `pyproject.toml`（E9）：项目名 `opensteward`、license MIT、`packages` 含 `src/zeyi` 与 `src/opensteward`、入口 `opensteward = "opensteward.app:main"`，保留 `zeyi` 与 `zeyi-skill`，`all = ["zeyi[redis,feishu]"]` 改为指向自身；落 `src/opensteward/__init__.py` 存根（含版本号）。验证：`.venv/bin/pip install -e ".[all,dev]"` 不报 unknown extra；`python -c "import opensteward"` 成功
- [x] 1.7 在合并后的树里重跑 1.1 命令并与基线比对。验证：失败集合与 1.1 逐条一致，无新增（此后回归一律在新树里跑）
- [x] 1.8 在 `AGENTS.md` 追加：上游同步流程、引擎改动登记表。验证：登记表的**文件清单**与 `design.md` E 表逐条相同（比对 `src/zeyi/` 路径集合，不止比对 E 号）
- [x] 1.9 记录 PEF 到 `docs/KNOWN-ISSUES.md`：`python-docx` 不在依赖组、技能集成测试读宿主 `~/.agents/skills`、引擎命令行/SDK 与产品的配置来源差异、`dev` 形态两次装载、`dev` 形态下子进程崩溃留僵尸父进程占端口、非所有者会话与未覆盖渠道的会话里工具仍出现在提示词清单、`sdk:` 前缀归个人属行为变化、非所有者作用域无保留期策略（只增不减，仅该会话自己的 `forget` 能删）、**已签发的凭据在账号被移出配置后仍有效至过期（引擎只验签名与过期，不复查账号是否还存在；移除账号需轮换 `jwt_secret` 才会立刻失效）**、**会话级模型覆盖不受"默认模型必须已声明"的约束（该检查只覆盖默认模型，覆盖值仍会被前缀规则路由到未声明的模型）**。验证：十条各一行，含复现方式与触发条件

## 2. Token 计量统一（E5、E4 的 hardening 部分）

- [x] 2.1 RED：`tests/unit/core/test_tokens.py`——纯英文 400→≈100；纯汉字 400→≈400；全角假名 400、谚文 400、**扩展区汉字 400**、全角数字 400、半角数字 400、**半角假名 400（按非中韩计）**；中英混排 200+400→≈300；空串 0；纯空白不抛；非字符串抛 `TypeError`；`truncate_to_tokens` 对中文、混排、预算 0、超长文本；同一文本两次调用结果相同。验证：全红
- [x] 2.2 GREEN：实现 `src/zeyi/core/tokens.py`。验证：2.1 全绿
- [x] 2.3 收敛折算点：5 处 `len(...) // 4`（`system_prompt.py:47`、`:229`、`runner.py:559`、`:1274`、`compaction/planning.py:37`）改调 `estimate_tokens`；`system_prompt.py:223` 改 `truncate_to_tokens`；`compaction/hardening.py:78` 改为按估算 token 比较（`estimate_tokens(text) > context_window * oversized_fraction`），删掉 `threshold_chars` 与 `len(text) > threshold_char`。验证：`grep -rnE '(\*|//)\s*4' src/zeyi` 的每条命中都被解释；超长判断函数仍比较同一个 `_extract_text(...)` 字符串
- [x] 2.4 RED（裁剪回归）：超预算的中文段与"英文结尾的混排"段，断言裁剪后重新估算 ≤ 预算且不是整体删除。验证：在 2.3 之前为红（`git stash push -- src/zeyi/core/agent/system_prompt.py` 对照，保存输出）
- [x] 2.5 RED（超长消息）：纯中文超长消息与扩展区汉字超长消息各一条；再加一条"纯英文刚好在阈值附近"确认没有明显提前触发。验证：在 2.3 之前前两条为红
- [x] 2.6 同步既有断言（与 2.3 同提交）：`tests/unit/core/agent/test_prompt_section.py`（`estimated_tokens` 由整除改为向上取整，`"a"*7` 从 1 变 2）、`tests/unit/core/agent/test_compaction_planning.py`、`tests/unit/core/agent/test_compaction_hardening.py`。验证：这三个文件全绿，且不是靠 `skip` 变绿

## 3. 产品层组合根（E1）

- [x] 3.1 实现 `src/opensteward/settings.py`（`load()`：`$OPENSTEWARD_CONFIG` else `~/.opensteward/opensteward.json`；显式路径缺失则失败；默认路径缺失则建数据根 + 写最小默认配置后按默认值启动；空字符串环境变量视同未设置；写默认配置失败则启动失败并说明路径）与 `src/opensteward/app.py`。验证：`opensteward --version` 与 `opensteward serve --help` 可用；在**隔离临时 HOME**（`HOME=$(mktemp -d)`）下 `opensteward serve` 能起（首启路径）——不能用真实 HOME，"空 HOME"若指"真实 HOME 里没有 `~/.opensteward`"，引擎默认路径仍会落到 owner 真实的 `~/.zeyi`
- [x] 3.2 RED：`tests/unit/test_opensteward_app.py`——(a) 注入关闭网页通道的配置，实际路由表无网页路由与 SPA 挂载；(b) 开启时有；(c) 注入非法配置时启动失败并透传错误；(d) `serve()` 只装载一次（同一对象既决定路由也写入 `app.state.settings`）；(e) 显式配置路径缺失时启动失败。验证：红
- [x] 3.3 GREEN：引擎 `zeyi.app.create_app(extensions=None)` 用注入的 `Settings` 注册路由并把同一对象存进 `app.state`；lifespan 从 `app.state` 取，不再 `load_settings()`。验证：3.2 全绿
- [x] 3.4 同步 `tests/integration/test_app_curator_wiring.py` 的源码文本断言（第一处 `create_agent_runner_deps(` 调用仍需含 `lock_manager=lock_manager`）。验证：该文件绿
- [x] 3.5 复验安装：`.venv/bin/pip install -e ".[all,dev]"` + `opensteward --version`。验证：退出码 0

## 4. 注入身份 / 技能提供者 / 工具（E2、E3）

- [x] 4.1 RED：身份注入两场景（注入生效、未注入回落默认），断言最终系统提示词的身份段内容。此阶段人格仍是单一字符串，MUST NOT 断言 `PersonaParts`。验证：红
- [x] 4.2 GREEN：`PromptInputs` 支持注入身份文本，`runner.py:337` 构造时从 deps 取注入值。验证：4.1 绿
- [x] 4.3 RED：技能提供者替换——(a) 索引含自定义技能 alpha；(b) **不 mock 中间层**，真实工厂 + 真实 `skill_view` 工具，断言返回 alpha 正文；(c) 正文为空返回"正文为空"而非"不存在"；(d) 缺 `get_skill_detail` 时启动报错，**且 `progressive_disclosure` 为 false 时同样报错**；(e) 提供者返回索引时抛异常，本轮给出可理解错误且会话循环不被打断。验证：五例红
- [x] 4.4 GREEN：`SkillProvider` 协议补 `get_skill_detail`；工厂接 `skill_provider` 并让 `SkillViewTool` 绑定注入后的提供者（`factory.py:103-106`）；缺方法校验放在不受开关控制的位置；`resolve_skills_prompt` 调用点加异常兜底并向上报告。验证：4.3 五例绿
- [x] 4.5 RED：工具注册——(a) 注册后出现在注册表与提示词；(b) 重名抛错并指出冲突名；(c) 组内一个非法则整体失败；(d) **registrar 能拿到 `deps`（含 memory_store）**：用一个只依赖 store 的工具证明它能被注册并在调用时拿到 store。验证：红
- [x] 4.6 GREEN：`tool_registrar(tools, deps)` 注入（E2）；实现 `src/opensteward/tools/` 的注册入口（按能力分组、幂等、失败即中止启动）。验证：4.5 绿
- [x] 4.7 工具面一致性测试：提示词里的工具清单与注册表逐个相等。验证：该测试绿，后续新增工具自动被覆盖

## 5. 人格与预算（E4）

- [x] 5.1 RED：预算四场景——充足则两段都在；不足时附录先被裁且核心段逐字完整（**含"安全"小节**：核心段里五个小节逐一断言仍在场）；仅核心超预算时核心仍完整并有明确告警；核心为空或仅空白时启动失败。验证：红
- [x] 5.2 GREEN：`PersonaParts(core, appendix)`；附录进裁剪优先级首位，核心段不进裁剪范围；空白核心视为空。验证：5.1 绿
- [x] 5.3 写中文人格 v1（`src/opensteward/persona/`）：核心段（身份、价值观、尽职调查、谨慎与一致性、安全）与附录段（写作细则）。附录不写能力清单。验证：`grep` 确认无人格文本里的工具/技能枚举、无第三方公司或模型家族名称；**核心段含"安全"小节**（`grep` 断言该小节标题在 core 段而非 appendix 段——写进附录等于预算紧时优先被裁掉）；核心段与附录段估算值记入测试报告
- [x] 5.4 **用真实人格核定预算**：中文工具段 + 技能段 + 5.3 的人格在场时，`l1_snapshot` 与 `bootstrap` 仍存活；据此确定并记录 `system_zone_tokens` 的产品默认值。验证：该测试绿且报告写明选定值与测量条件（MUST 用 5.3 的真实人格）
- [x] 5.5 RED：归属与边界断言——最终提示词不含第三方归属表述；人格不含"能查看被哪条记忆替代"这类未实现承诺。验证：红（先在实现前跑一次）
- [x] 5.6 GREEN：接入人格，能力清单只由运行时派生的工具段与技能段承担。验证：5.5 绿 + 4.7 仍绿
- [x] 5.7 把 spec `agent-persona` 每个 Scenario 落成可执行断言。验证：Scenario 与测试对应表写进测试报告

## 6. 记忆作用域（E6、E7，仅网页通道）

- [x] 6.1 RED：`tests/unit/test_memory_scope.py`——已绑定网页账号 → 个人；第二个网页账号 → 独立；**多个网页账号且白名单为空 → 启动失败**；**网页账号标识含 `:` 或首尾空白 → 启动失败**；**`alice2` 的会话不得解析到 `alice`**（整段相等，不是不带分隔符的 `startswith`）；`web:{uid}` 与 `web:{uid}:<任意尾段>` 同解析；`openai:{uid}` 与 `web:{uid}` 同解析；`sdk:<任意>` → 个人；**未知前缀（`feishu:{app}:{open_id}`、`feishu:{app}:{chat_id}:thread:{id}`、`cli:...`）→ `legacy`，且键与改动前 `_derive_session_key` 的结果逐字相同，MUST NOT 等于 `owner:me`、MUST NOT 以 `guest:` 开头**；workspace 派生不受影响；空串与全空白抛错。验证：红
- [x] 6.2 GREEN：实现 `src/zeyi/memory_scope.py`（`memory_scope_of(session_id, *, owner) -> MemoryScope(kind, key)`）。验证：6.1 绿
- [x] 6.3 RED（**不 mock 存储**）：(a) 同一所有者会话 A 写入，会话 B 检索能召回；(b) 非所有者写入后个人作用域零新增；(c) 非所有者检索不到个人记忆；(d) 非所有者轮转触发的自动存档与经验抽取只写它自己的作用域；(e) **飞书形状的会话（`feishu:{app}:{open_id}`）走一遍显式 `memorize` 与轮转存档，所有者作用域零新增、该会话自己的键下正常新增**。验证：红（现状下五条均不成立）
- [x] 6.4 GREEN：`memorize`、`forget`、`memory_archive`、`sop_extraction`、`context_engine`（:127 与 :151）、`src/zeyi/_resources.py` 全部改调 `memory_scope`；按 D5 表分个人/非所有者/**legacy 透传**。**不改** `channels/feishu/*` 任何文件（这两处默认值已由 `app.py:166/264` 注入覆盖，见 design.md D6）。验证：6.3 全绿
- [x] 6.5 `core/commands/memory.py` 与 `core/commands/curator.py` 按作用域分流：`personal` 读所有者键；`guest` 拒绝并说明原因；**`legacy` 与改动前逐字一致**（继续用 `ctx.session_key` 原样查，`core/commands/memory.py:98` 的 `list_for_user(ctx.memory_store, ctx.session_key, …)` 不动）。`CommandContext` 保持 `session_key` 供会话存储。验证：新增断言——记忆命令在 `guest` 会话被拒绝并说明原因、在 `personal` 读出个人记忆、**在 `feishu:cli:user` 这样的 legacy 会话仍正常返回该键下的结果**；轮转/历史/档位/任务归属行为不变
- [x] 6.6 同步既有断言（与 6.4 同提交）。**必须先分类，不要见红就改断言**——D5 的 legacy 透传让一批测试的行为实际上没变：
  - **需要改**：`tests/unit/core/commands/test_memory.py`（第 36 行 `session_key="web:user_x"`，默认唯一用户是 `admin`，`user_x` 是非所有者 → 记忆命令从"列出结果"变成"被拒绝"）。
  - **预期仍然绿（只需确认，不改断言）**：`tests/integration/test_self_evolution_e2e.py`（会话键是裸 `user1`、`user1:s:ses_*`，不含任何已知前缀 → legacy 透传，键不变）、`tests/integration/commands/test_command_integration.py`（绝大多数用 `feishu:cli:user`、`feishu:user` → legacy；网页那几条测的是 status/whoami/idle/history/help，不是记忆命令）、`tests/unit/core/commands/test_curator.py`。
  - **需要核对后改**：`tests/unit/core/test_context_engine_memory.py`、`test_context_engine_retrieval_strategy.py`、`test_context_engine_l4.py`、`test_context_engine_bootstrap.py`、`tests/unit/core/agent/tools/test_memorize.py`（含 `_derive_session_key` 导入）、`test_forget.py`、`test_sop_extraction.py`、`tests/unit/core/test_memory_archive.py`、`tests/integration/test_memory_e2e.py`、`tests/unit/cli/test_skills_curator.py`（含 `base_dir` 字面量）。
  验证：这 14 个文件全绿；"预期仍然绿"那三个若变红，说明 legacy 透传实现错了，MUST NOT 改断言绕过
- [x] 6.7 修复网页会话归属校验的前缀匹配：`channels/web/routes.py:145` 的 `startswith(f"web:{user_id}")` 缺尾随分隔符，`alice` 会匹配 `alice2` 的会话。改为**根键相等或带分隔符前缀**：`key == f"web:{user_id}" or key.startswith(f"web:{user_id}:")`——只加尾随冒号会把所有 `POST /api/sessions` 建出的会话判成 403，因为它们的 `session_key` 正是 `web:{user_id}` 本身（`storage/session/base.py:88` 的 `session_key=session_key` 原样存传入的键，`create_new_session` 从 :76 起）。验证：RED 测试用**真实 `POST /api/sessions` 建出的会话**，断言 (a) `alice` 拿不到 `web:alice2:...`；(b) `alice` 能拿到自己刚建的会话（`GET /api/sessions/{id}` 与带该 `session_id` 的 `get_models`）
- [x] 6.8 回归：跑 1.1 的命令。验证：仍只有既有 10 个失败
- [x] 6.9 旧键断言清点：在 `tests/` 全仓检索 `_derive_session_key`、`:s:`、`"web:`、`"openai:`、`"sdk:`、`archive_calls`，逐条判定该断言在 D5 之后是否仍成立；把 6.6 之外仍需改的文件补进 6.6。验证：每条命中都有"仍成立（理由）/ 已列入 6.6 / 本 change 不动（理由）"三种判定之一，无未判项

## 7. 数据根与配置来源（E8）

- [x] 7.1 RED：默认根、覆盖根后六个子系统全部跟随、显式单子系统覆盖、不读写历史目录、产品不读工作目录里的同名配置、显式路径不触发示例写入、首次启动不在旧目录建文件、**引擎搜索路径里不再有 `~/.zeyi`**。验证：红
- [x] 7.2 GREEN：`Settings.data_root` 与各路径字段派生；**2 处**硬编码（`storage/workspace/file.py:7`、`storage/session/factory.py:28`）+ `core/agent/factory.py:59` 改读 Settings；`CONFIG_SEARCH_PATHS` 去掉两条 `~/.zeyi`（**不加入**产品配置路径）；`_ensure_example_config` 写数据根。`channels/feishu/handler.py:138` 与 `webhook.py:65` **不改**——它们是数据类字段默认值，装配时已被 `app.py:166/264` 注入的 `workspace_base` 覆盖（design.md D6 有链路）。验证：7.1 绿；`git diff --stat` 不含 `channels/feishu/`
- [x] 7.3 同步既有断言（与 7.2 同提交）：`tests/unit/infra/test_settings_completeness.py`、`test_settings_deprecation.py`、`test_builtin_tool_settings.py`、`test_subagent_handoff_settings.py`，以及 `tests/unit/storage/workspace/test_workspace_factory.py`、`tests/unit/skills/test_prompt.py`（路径前缀断言）。验证：这 6 个文件全绿
- [x] 7.4 旧数据提示：造历史 `memory` 与历史 `sessions` 两个非空目录，启动一次。验证：两类各出现一次提示；目录内容未变；只有会话非空时也会提示
- [x] 7.5 残留核查：`grep -rnE '~/.zeyi|zeyi-workspace|\.config/clawhub' src/zeyi src/opensteward`。验证：每条命中被解释为"Schema 默认值（已被 data_root 覆盖）""迁移提示文本""本 change 之外的 P5 项"，无未说明项
- [x] 7.6 **真启动（隔离 HOME）**：`HOME=$(mktemp -d) opensteward serve`，配置把会话后端设为 sqlite。验证：`curl /health` 的 `storage` 值为 `SqliteSessionStore`；`lsof -nP -iTCP -sTCP:LISTEN` 只显示回环；临时 HOME 之外没有新文件（尤其 `~/.zeyi` 未变）

## 8. 模型配置与导入（产品层）

- [x] 8.1 RED：JSONC 解析——行注释、块注释、尾逗号、**端点值含 `http://`**；三种密钥形式；`{env:}` 未设或仅空白报变量名；`{file:}` 含 CRLF / 前导空格时都能去掉首尾空白、不可读时报路径；非 OpenAI 兼容供应商报错并列出可导入项；供应商名不存在；模型不在供应商下；**默认模型未被任何供应商声明时启动失败**；同一模型多处声明按列表顺序取首个并输出说明；导入名与内置同名时拒绝；命名空间模型标识原样保留。验证：红
- [x] 8.2 GREEN：`src/opensteward/config.py` 用真正的 JSONC 解析实现导入与转换。验证：8.1 绿
- [x] 8.3 RED：默认供应商——缺密钥时报出具体环境变量名；默认模型被显式声明；可用模型列表非空；图片请求按声明给出支持/不支持。验证：红
- [x] 8.4 GREEN：默认配置与示例配置落地（含模态与默认模型声明）。验证：8.3 绿
- [x] 8.5 RED：密钥不外泄——构造会失败的导入，断言异常与日志不含密钥原文；数据根内无含密钥文件；打印配置时密钥被掩码。验证：红
- [x] 8.6 GREEN：统一掩码与内存持有。验证：8.5 绿
- [x] 8.7 真实依赖验证：用本机 `opencode.json` 的供应商跑一次带工具调用的对话。验证：输出含一次工具调用请求（证据层：真实模型）

## 9. 首次启动安全（E8 相关、E9 的启动面）

- [x] 9.1 RED：监听默认回环、显式放开时有提示、凭据首次生成（0600）、**既有凭据权限过宽时收紧并告警**、**既有凭据里是公开字面量时重新生成且最终仍是 0600（顺序：先内容后权限）**、chmod 失败时退出、数据根不可写时退出、默认档位不是全放行。验证：红
- [x] 9.2 GREEN：改默认值 + 首启生成/校验凭据 + `scripts/start.sh` 改为启动产品形态 + `docker-compose.yml` 发布端口改为 `127.0.0.1:8000:8000`（容器内仍监听 `0.0.0.0`，否则发布端口不可达）。验证：9.1 绿
- [x] 9.3 真实启动验证：`lsof` 只显示回环；无 token 请求 401；用生成的凭据登录后能聊天；`ls -l` 凭据文件权限 600。验证：四条命令输出贴进测试报告
- [x] 9.4 从局域网另一台设备（或对本机非回环地址）访问。验证：连接被拒
- [x] 9.5 脚本形态：用 `scripts/start.sh` 启动一次。**观察方式**：通过网页通道发 `/tools`（`core/commands/readonly.py:cmd_tools`，`channels=ALL_CHANNELS`，不依赖 agent 空闲），读取返回的工具清单。验证：清单含 `memorize`/`forget`，且**至少含一个只有产品注入才会出现的工具**（P0 内用 4.5 注册的探针工具；10.5 之后改用 `memory_search`）——只断言 `memorize`/`forget` 不足以证明注入生效，它们是引擎自带工具，不注入也在清单里；监听行为与直跑一致
- [x] 9.6 改 `scripts/install.sh`（E9）：现状是 `pip install --upgrade zeyi`（**从 PyPI 装未合并的上游包**）+ venv 落在 `$HOME/.zeyi/venv` + 包装器叫 `zeyi` + 结尾提示 `zeyi webui`，四处都越过本 change 划的边界。改为：从**当前源码树**安装（`pip install .`，因此先要求 `web/dist` 已构建，缺失时给出明确报错并指向构建命令）、venv 与包装器位置由数据根派生（`${OPENSTEWARD_HOME:-$HOME/.opensteward}`）、包装器名 `opensteward`、结尾提示改为 `opensteward serve`。验证：在隔离 HOME 下跑一遍脚本，`opensteward --version` 可用、`$HOME/.zeyi` 未被创建、`$HOME/.local/bin/zeyi` 未被创建；`grep -n "pip install.*zeyi" scripts/install.sh` 为空

## 10. 记忆工具（产品层）

- [x] 10.1 RED：`memory_search` / `memory_get` / `memory_explain`——`personal` 会话可用；检索命中并标注层；按 id 取到；不存在时明确"未找到"；`explain` 返回来源字段且不含替代链；**`guest` 会话返回"不可用"而不是空结果**；**`legacy` 会话（`feishu:cli:user`）也返回"不可用"，且不得退化为以该会话自己的键去检索**（这三个工具是新增能力，不是既有功能的延续）。验证：红
- [x] 10.2 GREEN：实现三个工具，`personal` 按所有者键读写，`guest` 与 `legacy` 返回明确不可用原因，并从 `deps` 取 `memory_store` 与作用域判定。验证：10.1 绿
- [x] 10.3 工具描述首行可独立读。验证：断言每条描述 `split("\n")[0]` 非空、含动作词、不含"见下文"类指代
- [x] 10.4 4.7 的工具面一致性测试自动覆盖这三个新工具。验证：该测试仍绿
- [x] 10.5 容器与脚本形态复验（含记忆工具）：`scripts/start.sh` 起的服务里，按 9.5 的方式发 `/tools` 读清单。验证：清单里有 `memory_search`/`memory_get`/`memory_explain` 三个记忆工具——这三个只可能来自产品注入，是注入生效的确证；容器形态的完整验收在 P4，此处只验证脚本形态

## 11. 前端

- [x] 11.1 RED：品牌断言——应用名/代理标签只来自一处；`web/package.json` 的 name 不再是旧名；localStorage 键保留且有明确记录。验证：红
- [x] 11.2 GREEN：新增 `web/src/lib/brand.ts` 并替换 `MessageBubble.tsx`、`Chat.tsx`、`Login.tsx`、`index.html`、`EmptyStateSuggestions.tsx`；localStorage 键集中定义（含 `stores/ui.ts`、`stores/permission.ts` 与 `index.html` 内联读取处）并注明保留理由；改 `package.json` 的 name。验证：大小写不敏感检索 `zeyi` 于 `web/`，命中只剩允许清单里的 localStorage 键
- [x] 11.3 GREEN：删 `Chat.tsx:100` 的 `conv_${Date.now()}` 兜底，改为重试建立真实会话，仍失败则报错。验证：`grep -rn "conv_\${Date.now()}" web/src` 为空；手工制造"建立会话失败"时界面显示明确错误
- [x] 11.4 构建：`cd web && npm run build`。验证：退出码 0 且 `web/dist` 更新

## 12. 集成验证

- [x] 12.1 全量回归（合并后的树）：`.venv/bin/python -m pytest tests/unit tests/integration -m "not e2e" -q` + `.venv/bin/ruff check src tests` + `.venv/bin/mypy src`。验证：失败集合与 1.1 基线完全一致；ruff/mypy 退出码 0 或逐条说明
- [x] 12.2 RED 铁证汇总：每个新增回归测试在无实现状态下真红过的证据（`git stash push -- <单个源文件>` 前后输出）整理进测试报告。验证：每个新测试都有一次红色记录，且红色原因是断言失败而非导入错误
- [x] 12.3 CDP 真实环境验证（网页 + 真模型）：首次启动、跨会话召回、中文人格呈现、工具调用、错误与断网、刷新重连、桌面视口与移动视口、键盘可达性；截图存 `/tmp/opensteward-cdp/`。验证：每维有截图 + 断言输出
- [x] 12.4 非所有者隔离（服务端路径）：构造两个网页账号（一个为所有者）的会话，驱动同一数据根。验证：所有者能看到自己的记忆；非所有者看不到、且记忆命令被拒绝；个人作用域下无第二个账号写入的记录
- [x] 12.5 视觉双审：两路只读 pass（设计系统/功能完整性；视觉保真/CJK 精度）。验证：两路都有结论，截图为空则判 FAIL
- [x] 12.6 仓库级品牌与路径残留审计：大小写不敏感检索 `zeyi` **与 `pyclaw`** 于全仓（排除 `.git`、`web/dist`、`docs/superpowers`、`openspec/`）。`pyclaw` 必须单独检索：它是独立旧名，`zeyi` 检索命中不到；当前 27 个已入文件含它（`README_EN.md` 标题、`CHANGELOG.md`、`deploy/.env.example`、`docker-compose.yml` 的服务名与 `PYCLAW_*` 变量、`.omo/plans/*`、`reports/*`）。验证：每条有判定"保留（历史文档/报告存档/包名/CLI）"或"待改"或"删除"，无未定项；`docker-compose.yml` 的 `PYCLAW_*` 变量判为"待改或删除"（引擎读的是 `ZEYI_*` 前缀，这些变量在 dfa88fc 下不生效）
- [x] 12.7 设计文档回填：在 `docs/superpowers/specs/2026-12-04-opensteward-design.md` 加取代说明——旧 E1–E7 → 新 E1–E9；P0 新增 data-root、记忆作用域、首次启动安全、前端品牌四项及理由；**§8 的"explain 返回被替代链"被本 change 取代**；飞书记忆语义与容器形态明确划到后续阶段。验证：新增一节且与新 E 表一致
- [x] 12.8 提交：按逻辑拆分（合并提交、引擎地基、产品层、前端、文档），中文 message 用 `-F` 文件。验证：`git log --format='%an <%ae>'` 全为 Timeflys2018，钩子未报错
- [x] 12.9 测试报告归档 `docs/reports/2026-12-04-p0.md`：基线对比、RED 证据、CDP 维度矩阵、PEF 清单、被取代的原设计条目。验证：文件存在且矩阵无 ✗✗✗ 行

## Workflow follow-up

- 执行 `openspec archive p0-merge-zeyi-and-skeleton`，把 8 个 spec 合并进 `openspec/specs/`
- P1 另开 change：技能镜像与语义分级、`connector_search`/`skill_search`、feishu/mico 连接器（含飞书记忆作用域）、PWA

# P0 Artifacts 4-slot 审查（第四轮）

日期：2026-12-04
对象：`openspec/changes/p0-merge-zeyi-and-skeleton/` v4（P0 scope cut 之后：飞书 / 场所 / 群 / 非所有者反应 移出 P0；E 表收敛为 E1–E9）
方法：`reviews/review-methodology.md` Phase 3 并行 4-slot，锚点基准 `zeyi@dfa88fc`（只读 `git show`，未触碰工作树）。

## 0. 结果

| Slot | 工位 | 结果 |
|---|---|---|
| 1 | Oracle（逻辑/架构） | 8 🔴 / 9 🟡 |
| 2 | ground-truth（事实核实，覆盖 89%） | 4 🔴 / 4 🟡 |
| 3 | cross-consistency | 4 🔴 / 11 🟡 |
| 4 | adversarial（每不变量 ≥5 组构造输入） | 4 🔴 / 8 🟡 |

去重后 🔴 **9 条**（R1 21 → R2 20 → R3 17 → R4 9）。R3 的 17 条中 **14 条被四轮一致确认关闭**，3 条以"被 cut 取代"结案（R/S/AB）。

**收敛没有到 0。** 9 条红色里 3 条（R4-1/R4-2/R4-5）是 R2/R3 同一批问题的**复发**，复发原因是第三轮的修法是"从正文删掉"而不是"写成规则"。

## 1. 去重后的 9 条 🔴

| # | 发现 | S1 | S2 | S3 | S4 | 命中 |
|---|---|---|---|---|---|---|
| 1 | **`feishu:*` 落进 D5 兜底 `其它前缀 → 个人`**，E6 收敛的 6 处调用点是渠道无关的 → 所有飞书私聊者共用 `owner:me`；群里**任何人按一个表情**（`handler.py:92`）也能写进它。而四处文本声称"P0 不改飞书 / 保持原状" | ✔ | — | ✔ | ✔ | **3/4** |
| 2 | **`memory_scope_of` 的匹配语义未固定**：`web:{uid}` 的 uid 如何切出未定义；按 `startswith`（引擎现成写法，`routes.py:145` 就是它）`alice2` 会捕获 `alice`；含 `:` 的 uid（`a` 与 `a:b`）产生**完全相同**的键 `web:a:b:x`，"确定作用域"与"两账号互不可见"不可能同时成立 | — | — | — | ✔ | 1/4 |
| 3 | **6.7 的修法会 403 掉所有根键会话**：`POST /api/sessions` 建出的会话其 `header.session_key` 就是 `web:{uid}`（`storage/session/base.py:85-92` 原样存传入键），只加尾随冒号后 `"web:alice".startswith("web:alice:")` 为 False | — | — | — | ✔ | 1/4 |
| 4 | **E8 的"4 处硬编码"里有两个 `channels/feishu/*`**，与 proposal/design/tasks 四处"不含 `channels/feishu/*`"直接矛盾；E 表又被声明为"唯一权威清单"，1.8 的登记表比对必然暴露 | — | ✔ | ✔ | ✔ | **3/4** |
| 5 | **"不新增失败"的清单有三个洞**：6.6 写的 `tests/unit/core/commands/test_command_integration.py` **不存在**（真实路径是 `tests/integration/commands/`）；`tests/unit/core/commands/test_memory.py`（`session_key="web:user_x"`，E7 直接目标）与 `tests/integration/test_self_evolution_e2e.py` 未列 | — | ✔ | ✔ | — | 2/4 |
| 6 | **`scripts/install.sh` 只有验证、没有任务**：12.6 要求"已改为安装 opensteward"，全表无任何任务做它 | — | — | ✔ | — | 1/4 |
| 7 | **`{file:}` 的空白剥离 spec 与 design 矛盾**：spec 两处写"去掉**尾部**"，D7/8.1 写"**首尾**"。按 spec 字面实现，UTF-8 BOM 或前导空格会变成密钥的一部分，直到首轮 401 | — | — | ✔ | ✔ | 2/4 |
| 8 | **1.4 的前提是假的**："保留 opensteward 原有的 `.omo/` 忽略规则"——opensteward 现在的 `.gitignore`（13 行）没有 `.omo` 规则，`git check-ignore .omo/` 退 1 | — | ✔ | — | — | 1/4 |
| 9 | **`design.md:7` 引用的 `...-review-r3.md` 不存在**——一个以可验证为核心要求的 change，自身处置链缺一环 | ✔ | ✔ | — | ✔ | **3/4** |

GATE#5（🔴 需 ≥2 种方法独立命中）：1、4、5、7、9 达标。2、3、6、8 为单源命中，但均为**可在 30 秒内复核的硬事实**（构造字符串、`git cat-file -e`、`grep` 任务表、`git check-ignore`），按方法论"硬事实单源即可定级"处理。

## 2. 处置（自主模式：按论证定，不逐条问 owner）

| # | 处置 | 落点 |
|---|---|---|
| 1 | **把"不改飞书"从承诺改成规则**：D5 删掉冲突检查"其它前缀 → 个人"兜底，改为第三种 `kind="legacy"`——未知前缀（当前就是 `feishu:` 的全部形状）**按既有 `_derive_session_key` 结果原样透传**，既不是 `owner:me` 也不是 `guest:*`。新增 spec Requirement"未纳入作用域的渠道保持既有键"（3 个 Scenario：私聊、群反应、键逐字不变）。Non-Goals/proposal 两处改为引用该规则 | `design.md` D5 + Risks 表；`proposal.md`:18；`memory-scope/spec.md`；`tasks.md` 6.1/6.3(e)/6.4 |
| 2 | **固定解析规则**：取前缀后第一个 `:` 之前的整段为 uid；所有者匹配 MUST 整段相等；**网页账号标识含 `:` 或首尾空白 → 启动失败**（把不可判定挡在启动时）。spec 新增 2 个 Scenario（`alice`/`alice2`、不可判定账号拒绝启动） | `design.md` D5；`memory-scope/spec.md`；`tasks.md` 6.1 |
| 3 | 6.7 改为**根键相等或带分隔符前缀**：`key == f"web:{uid}" or key.startswith(f"web:{uid}:")`；RED 必须用**真实 `POST /api/sessions` 建出的会话**，并同时断言 `GET /api/sessions/{id}` 与带该 id 的 `get_models` | `tasks.md` 6.7 |
| 4 | **E8 改成 2 处**，并给出覆盖链路证明 feishu 两个默认值在装配后不可达：`app.py:166` 派生 → `:264` 传给 `FeishuChannelPlugin` → `webhook.py:164` 构造 `FeishuContext` 时显式传 `workspace_base=self._workspace_base`。data-root spec 同步加一条判定标准（**看可观察行为，不看文件里有没有 `~`**）+ 一个新 Scenario | `design.md` E8 行 + D6；`proposal.md`:10；`tasks.md` 7.2；`data-root/spec.md` |
| 5 | 修正路径；按 **"需要改 / 预期仍然绿 / 核对后改"三类**重写 6.6，并加一条"预期仍然绿若变红说明 legacy 实现错了，MUST NOT 改断言绕过"；新增 6.9 做旧键断言全仓清点（`_derive_session_key`、`:s:`、四类前缀字面量、`archive_calls`），每条必须落到三种判定之一 | `tasks.md` 6.6 + 6.9 |
| 6 | 新增 **9.6**：`install.sh` 从 PyPI 装 `zeyi` → 改为从当前源码树装、venv/包装器由数据根派生、包装器名 `opensteward`、结尾提示 `opensteward serve`；E9 行补 `scripts/install.sh` | `tasks.md` 9.6；`design.md` E9 行 |
| 7 | spec 两处改为**首尾**，并写明为什么（BOM/前导空格 → 首轮 401） | `model-providers/spec.md`:39/46 |
| 8 | 1.4 改为**如实说明**：opensteward 没有 `.omo` 规则，本地只有 `.omo/run-continuation/`，zeyi 并集带来的两条子目录规则正好覆盖它；**且不加整目录规则**——zeyi 自己入库了 5 个 `.omo/plans/*`，整目录忽略会与入库文件冲突（这是对 R4-S2 建议"新增 `.omo/` 规则"的**驳回**，理由是构造事实：`git ls-tree dfa88fc | grep '^\.omo/'` = 5 个文件） | `tasks.md` 1.4 |
| 9 | 补写 `...-review-r3.md`（在文中**明确标注是 R4 之后回溯重建，不是当时原始记录**）；`design.md:7` 引用补齐为 R1–R4 并写清 R4 的落点 | `docs/superpowers/reviews/…-r3.md`；`design.md`:7 |

## 3. 吸收的 🟡

| 发现 | 处置 |
|---|---|
| proposal 仍写"场所会话如何隔离"（venue 已 cut） | 改为"非所有者账号如何与个人记忆隔离" |
| `design.md:47` 把 354+16 也标成"合规" | 改为"354+16 为不合规 gmail 身份，仅 1 个 noreply 合规" |
| `subagents.managed_subagents_dir` 字段名错（实际是 `subagent`） | 改正并注明 |
| agent-runtime-extensions spec 把 dev 形态标成"生产形态（导入字符串工厂 + 自动重载）" | 拆成两个 Scenario：生产（应用实例 + 关 reload）/ 开发（字符串工厂 + reload） |
| `dev()` 崩溃留僵尸父进程占端口未登记 | 写进 D3 已知行为 + 1.9 |
| `load()` 的"写默认配置失败"分支未定义；`$OPENSTEWARD_CONFIG=""` 未定义 | D3 补两条规则（空串视同未设置；写失败即启动失败并指出路径）；3.1 同步 |
| 凭据重生成"**可能**以临时文件替换"（may → 符号链接攻击） | 改为 **MUST** temp+rename，并写明为什么（原地写会穿过符号链接） |
| 安全文本可能被写进附录（预算紧时优先被裁） | 5.1 断言核心段五个小节逐一在场；5.3 加 grep 断言"安全"小节在 core 段 |
| 3.1 的"空 HOME"含义不明（真实 HOME 无 `~/.opensteward` 仍会落 `~/.zeyi`） | 明确 `HOME=$(mktemp -d)` |
| 9.5 用引擎自带的 `memorize`/`forget` 证明注入生效（不成立） | 改为"至少含一个只有注入才会出现的工具"，并把观察方式固定为网页通道发 `/tools`（`cmd_tools`，ALL_CHANNELS，不依赖空闲）；10.5 同步 |
| 12.6 只点名 docker-compose 的 `pyclaw`，而 `zeyi` 检索命中不到它 | 12.6 改为同时检索 `zeyi` 与 `pyclaw`；给出实测面（27 个文件）与 `PYCLAW_*` 在 `dfa88fc` 下无效的判定 |
| README 冲突取哪侧、安装步骤无人写 | 1.4 明确取 opensteward 侧 + 补构建步骤 + 验证项 |
| SDK `sdk:` 归个人未登记 | 1.9 |
| 非所有者作用域无保留期（只增不减） | 1.9 |
| 会话级模型覆盖不受"默认模型必须已声明"约束 | 1.9 |
| 已签发凭据在账号被移出后仍有效至过期 | 1.9 |
| E6/6.4 的 `context_engine` 锚点与 GT/SEAM 不一致 | **不是缺陷**：`_derive_session_key` 定义在 `:103`、调用在 `:127` 与 `:151`，两组锚点各指其一是对。无需改 |
| 命令行 `cli:` 作用域 | **证伪**：引擎不产生 `cli:` 前缀（全仓只有 `web:`/`openai:`/`sdk:`/`feishu:`），`zeyi-skill` 用原生 SQL 直读记忆表、不建会话。spec 改为如实描述，MUST NOT 为它发明规则；`cli:...` 只作为解析器的未知前缀用例保留 |

## 4. 结论

**9 🔴 → 全部有落点，`openspec validate --strict` 通过。** 但这一轮的教训比结论重要：三轮里同样三条问题反复复发（飞书边界、清单完整性、引用/口径漂移），共同根因是**用"删除文本"代替"写成可执行规则"**。第五轮的判定标准应当据此调整：不只看红色数量，还要看**每条红色是否落成了可被构造输入证伪的规则**（而非又一句声明）。

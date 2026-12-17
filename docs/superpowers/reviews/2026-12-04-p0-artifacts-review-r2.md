# P0 Artifacts 4-slot 审查（第二轮）

日期：2026-12-04
对象：`openspec/changes/p0-merge-zeyi-and-skeleton/` v2
方法：同第一轮，锚点 `zeyi@dfa88fc`。

## 0. 结果

| Slot | 工位 | 结果 | 第一轮 |
|---|---|---|---|
| 1 | Oracle（逻辑/架构） | **9 🔴 / 7 🟡** | 10 🔴 / 7 🟡 |
| 2 | ground-truth（事实核实） | **3 🔴 / 3 🟡**，覆盖 88% | 0 🔴 / 5 🟡，74% |
| 3 | cross-consistency | **5 🔴 / 8 🟡** | 6 🔴 / 6 🟡 |
| 4 | adversarial | **3 🔴 / 11 🟡** | 5 🔴 / 10 🟡 |

第一轮 21 个 🔴 中，**15 个被确认真正关闭**（Slot2 逐条复核：两处错误计数已改正且重新独立推导、7 项锚点/遗漏修复全部落地；Slot3 复核 6 个红色中 5 个关闭）。仍开 1 个（既有测试同步清单不完整），新增 20 个。

## 1. 第二轮 🔴 与对齐度

| # | 发现 | S1 | S2 | S3 | S4 | 命中 |
|---|---|---|---|---|---|---|
| P | **记忆工具与记忆命令击穿场所隔离**（D5 表 + tasks 10.1 + memory-tools spec vs memory-scope「场所 MUST NOT 读个人记忆」） | R1 | — | — | R2-1 | 2/4 |
| Q | **所有者没有绑定任何人类**：第二个飞书私聊者、第二个网页账号都映射到 `owner` | R2 | — | — | R2-2 | 2/4 |
| R | 反应（reaction）路径用群事件造出私聊形状键（`handler.py:92`），群内容进个人作用域；对应测试未列 | R3 | — | — | — | 1/4 |
| S | SDK 的 `session_id` 传参把记忆写进场所作用域（显式传 `oc_` 形状时） | R4 | — | — | R2-3 | 2/4 |
| T | 任务 3.5 在数据根落地前跑真实启动 → 写进 `~/.zeyi` | R5 | F2 | — | — | 2/4 |
| U | **`file` 不是合法会话后端**（只有 memory/sqlite/redis）；`/health` 的 storage 是类名不是后端名 | — | F1/F2 | — | — | 1/4（硬事实） |
| V | E 表不完整：`planning.py` 不在任何清单、`hardening.py` 不在 E 表；E1 位置有歧义 | R6 | — | Y1 | — | 2/4 |
| W | `hardening.py:78` 的修法在 D4 下无目标（没有 token→char 函数），spec 还保留"反推字符阈值" | R7 | — | — | Y2-8 | 2/4 |
| X | 任务 6.7 的 grep 在组 6 必然非空（删除在 11.3） | R8 | — | F5 | — | 2/4 |
| Y | `opensteward.json` 位置未定义；D6 否掉唯一安全的装载函数；保留的 CLI/SDK 读 `zeyi.json` 而非它 | R9 | — | — | — | 1/4 |
| Z | 三个未列出的会红测试（`test_memory_archive`、`test_memory_e2e`、`test_context_engine_bootstrap`） | — | — | F1 | — | 1/4 |
| AA | `.gitignore` 取并集会忽略 `openspec/`（zeyi 的 `.gitignore:20`），本 change 的产物无法提交 | — | — | F2 | — | 1/4 |
| AB | Dockerfile:34 / start.sh:30 仍启动引擎工厂 → 发布形态绕过产品层 | — | — | F3 | — | 1/4 |
| AC | 合并后的树装不上：`pyproject` force-include `web/dist`，而 `web/dist` 未跟踪；1.6 的重跑是空转 | — | — | F4 | — | 1/4 |

主 🔴 命中 2–3/4 的五条（P/Q/S/T/W/X）与第一轮同源：**跨层一致性是这套 artifacts 的主要盲区**。

## 2. 处置决定（自主模式）

| # | 处置 |
|---|---|
| P | 记忆工具与记忆命令改为**仅个人会话可用**；场所会话调用返回明确的"场所作用域无个人记忆"。D5 表 venue 列由"只读 owner_key"改为"不可用"。spec 与 tasks 同步 |
| Q | 所有者改为**带绑定的配置**：`owner.web_user_ids`（默认取唯一管理员）、`owner.feishu_open_ids`（默认空）；未列出的私聊者落 `guest:{channel}:{id}` 独立作用域，且不能使用记忆工具/命令。新增 spec Requirement 与场景 |
| R | 反应路径改用 `build_session_key` 的 chat_type/chat_id/thread 逻辑；`test_feishu_reaction.py` 加入同步清单 |
| S | SDK 语义改为"**标识即真相**"：`sdk:` 前缀 → 个人；显式传入场所形状标识 → 按场所处理（显式意图）。spec 场景改写，`_resources.py` 加入 E 表与任务 |
| T | 3.5 移到 7.2 之后，并改 `HOME=$(mktemp -d)` 的隔离启动；后端名改 `sqlite` |
| U | 全文把 `file` 改为 `sqlite`；`/health` 断言改为 `SqliteSessionStore` |
| V | E 表补 `compaction/planning.py`、`compaction/hardening.py`；E1 位置写明 `src/zeyi/app.py` 与 `src/opensteward/app.py` 的分工；任务 1.7 比对**文件清单**而非仅 E 号 |
| W | `hardening.py:78` 改为语义变更：比较 `estimate_tokens(text) > context_window * oversized_fraction`；删除 spec 里"反推字符阈值"从句；新增中文超长消息测试 |
| X | 6.7 只保留后端断言；grep 移到 11.3 |
| Y | 配置位置固定为 `$OPENSTEWARD_CONFIG` else `~/.opensteward/opensteward.json`；产品层用 `load_settings(<显式路径>)`（该函数不搜索不写示例）；`CONFIG_SEARCH_PATHS` 的两条 `~/.zeyi` 换成 `~/.opensteward/opensteward.json`，供保留的 CLI/SDK 使用 |
| Z | 三个测试加入 6.6；D5 写明 workspace 派生（`context_engine.py:28-31`）**不在**作用域收敛范围（它派生 workspace 桶，不是记忆键） |
| AA | 1.4 的并集规则明确"排除 `openspec/`"，验证 `git check-ignore openspec/` 非零 |
| AB | 9.2 把 Dockerfile 与 start.sh 的命令换成 `opensteward.app:create_app`，并验证注入生效（工具清单含记忆工具） |
| AC | 新增任务 1.4b：在合并后的树里先 `bun run build` 产出 `web/dist`，再建 venv 装一次；1.1/1.6/12.1 的命令全部绑定合并后的树 |

**新增决定（由 Slot4 的 Y2-4/Y2-5 与 Slot3 的 Y6 共同推出）**：把启动形态拆成两个命令，解决"一次加载"与"僵尸 supervisor 持端口"两个问题：

- `opensteward serve`（默认）：**不用字符串工厂、不用 reload**，`uvicorn.run(create_app_ext(build_extensions(settings)), …)` —— 全进程只加载一次配置、只有一个对象，生产形态。
- `opensteward dev`：字符串工厂 + reload，仅供开发；文档写明此形态会有两次装载（同一来源）。

## 3. 吸收的 🟡（要点）

锚点：`:363-367`→`:357-361`、`:329`→`:330`；反向换算枚举补 `system_prompt.py:223`；`cron` 不是真实入口（引擎 0 命中）→ 从 D5 与 spec 场景移除。
语义：`progressive_disclosure=false` 时也要做 `get_skill_detail` 校验（校验放工厂而非该开关内）；空白人格核心视为空；`{env:}` 空白与 `{file:}` 的 CRLF 要处理；`default_model` 必须显式声明在某供应商的 models 里（否则前缀路由会放行）；场所里的显式"记住"也只进场所键（删掉 spec 的 WHEN 豁免）；D5 补 `web:{user_id}:<任意尾段>` → 个人。
凭据：复用既有文件时也要 chmod 0600；凭据文件里是公开字面量时要重新生成。
流程：1.5 先落 `src/opensteward/__init__.py` 存根并在 3.1 复验安装；2.5 的"确定默认值"移到 5.3 之后；proposal 的同步清单指向第 3、6、7 组；pre-push 两个 range 分支都要排除 upstream；品牌任务补 `stores/ui.ts`、`stores/permission.ts`；仓库级品牌残留（`scripts/install.sh`、`Makefile`、`README_EN.md`、`deploy/nginx*`、`docs/zh`）加一条允许清单式 grep 任务；设计文档 §5.3 加取代说明（E1–E7 → 新 E1–E10）。

## 4. READY GATE（第二轮）

| # | 项 | 结果 |
|---|---|---|
| 1 | ≥3 种正交方法最后一轮 0 🔴 | ❌ 四路均报 🔴 |
| 2 | Ground-truth 覆盖 ≥80% | ✅ 88%（严格） |
| 3 | 用户域签核 | ✅ |
| 4 | 无未核验假设 | ⚠️ 仍有（`file` 后端、`cron` 入口两处前提不成立，已处置） |
| 5 | Finding 对齐度 | ✅ 主 🔴 命中 2–3/4 |
| 6 | 真机 e2e | 未开始 |
| 7 | 覆盖矩阵无 ✗✗✗ | ✅ 见 §5 |

**结论：NOT READY。** 按 §2 修订后第三轮。

## 5. 覆盖矩阵（第二轮）

| 风险类 | S1 | S2 | S3 | S4 |
|---|---|---|---|---|
| 数据完整性/误归属 | ✅ P、Q、R | — | ✅ Z | ✅ P、Q、S |
| 安全/隐私 | ✅ Q | ✅ U（凭据） | ✅ AA | ✅ P、Q |
| 性能/资源 | △ | — | ✅ AC（构建/安装） | △ |
| 正确性/逻辑 | ✅ V、W | ✅ U | ✅ X | ✅ W |
| 组织结构/抽象 | ✅ V | — | ✅ Y1 | — |
| 并发/多窗口 | △ | — | △ | ✅ Y2-5（reload 僵尸端口） |
| 迁移/schema | ✅ | ✅ | ✅ AA | ✅ Y2-6（凭据迁移） |
| 可验证性 | ✅ X | ✅ | ✅ X、AC | ✅ Y2-8 |
| **发布形态**（本轮新出现） | — | — | ✅ AB | ✅ Y2-5 |

✗✗✗ 行：无。新出现的"发布形态"类由 S3/S4 覆盖，已并入处置 AB 与新的 serve/dev 拆分。

## 6. 下一步

按 §2 修订 → 第三轮 4-slot。门禁不变。

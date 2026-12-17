# P0 Artifacts 4-slot 审查（第一轮）

日期：2026-12-04
对象：`openspec/changes/p0-merge-zeyi-and-skeleton/`（proposal / 6 specs / design / tasks）
方法：`reviews/review-methodology.md` Phase 3 并行 4-slot，锚点基准 `zeyi@dfa88fc`。

## 0. 各 slot 声明口径与结果

| Slot | 工位 | 口径（覆盖） | 不覆盖 | 结果 |
|---|---|---|---|---|
| 1 | Oracle | 逻辑、领域模型、架构正确性、任务拓扑 | 逐条锚点核实、品牌镜像 | **10 🔴 / 7 🟡** |
| 2 | ground-truth（explore） | 每个 `file:line` 与"代码现状如何"的穷尽核实 | 设计质量、一致性 | **0 🔴 / 5 🟡**，覆盖 43/58 = 74%（按"实质正确但计数/锚点有偏差"放宽为 56/58 = 97%） |
| 3 | cross-consistency（explore） | artifact 之间、artifact 与各改动面（引擎/前端/打包/钩子）的一致性 | 锚点核实、架构判断 | **6 🔴 / 6 🟡 / 4 🟢** |
| 4 | adversarial（explore） | 每条不变量构造反例（含真实 opencode.json、真实服务启动形态） | 架构、无关锚点 | **5 🔴 / 10 🟡** |

## 1. Finding 对齐度（GATE#5：🔴 应被 ≥2 种方法独立命中）

| # | 发现 | Slot1 | Slot2 | Slot3 | Slot4 | 命中数 |
|---|---|---|---|---|---|---|
| A | **服务启动路径永远丢弃 extensions**（uvicorn 字符串工厂 zero-arg + reload） | R5 | — | R1 | 4.1 | **3/4** |
| B | **跨渠道 owner_key 不成立**（`web:{uid}` vs `owner:{open_id}`，无身份映射） | R1 | — | R2 | 2.1 | **3/4** |
| C | 飞书微信群/线程 id 形状无法判定，群内容可污染个人记忆 | R2 | — | — | 2.2 | 2/4 |
| D | 保留的 SDK 入口产生孤立/不可解析作用域（`sdk:{随机hex}`、任意 id） | R3 | — | — | 2.3 | 2/4 |
| E | 既有测试断言旧记忆键 / 旧 `~/.zeyi` 默认值，plan 未列 | — | — | R3、R4 | — | 1/4 |
| F | 记忆工具无 spec，D9 成孤儿决策 | — | — | R6 | — | 1/4 |
| G | E 系列编号 4 处不一致，任务 1.7 验证不可满足 | — | — | R5 | — | 1/4 |
| H | `chars_for_tokens` 不是逆运算；裁剪公式不可修 | R7 | — | — | 1.1/1.3（部分） | 2/4 |
| I | `hardening.py:78` 的 `* 4` 逃过任务 2.3 的 grep | — | — | — | 1.3 | 1/4 |
| J | 默认 `gpt-4o` + `models` 无 modalities → 首轮即错、图片全拒 | R8 | — | Y1 | — | 2/4 |
| K | 未固定监听地址 / jwt 密钥 / 默认 yolo 档 | R9 | — | — | — | 1/4 |
| L | JSONC 朴素去注释会毁掉所有 `http://` baseURL | — | — | — | 5.1 | 1/4 |
| M | `~/.zeyi` 仍在启动时被读（CONFIG_SEARCH_PATHS）且被写（example config） | R6 | F5 | — | — | 2/4 |
| N | CDP"跨渠道"维度无环境可跑，按自身规则必 FAIL | R10 | — | — | — | 1/4 |

**冲突裁决（GATE 要求用 ground-truth 裁决，不靠"哪轮更权威"）**

- **H（Slot1 R7 vs Slot4 1.1）**：Slot1 说 `chars_for_tokens: int→int` 无法是 `estimate_tokens: str→int` 的逆，spec 不可实现；Slot4 用数值试算证明"保守实现 `chars_for_tokens(n)=n`"能让"裁剪后 ≤ 预算"成立。
  裁决：**两者都对一半**。作为*逆函数*不成立（Slot1 对）；作为*不超预算的裁剪*可满足（Slot4 对）。但 spec 原文写的是"互为逆"，实现却只能近似 → 契约与实现不一致，属 🔴。修法取两人结论的交集：改为精确的 `truncate_to_tokens(text, n)`（前缀二分），使"≤ 预算"与"互为逆"两个 Scenario 同时为真。
- **J 与 Slot3 Y1**：Slot1 说默认模型与模态缺失，Slot3 说默认供应商 Requirement 无任务。合并为一条：默认供应商的接线缺任务，且默认模型值/模态必须显式设置。

## 2. 处置决定（自主模式：按论证定，不逐条问 owner）

| # | 处置 | 理由 |
|---|---|---|
| A | 产品层提供**零参数**的 `create_app()`（内部构造 extensions）供 uvicorn 字符串工厂调用；另提供 `create_opensteward_app(extensions)` 供测试。**不**用 module-level app、**不**关 reload | 只有零参数工厂能同时满足 reload 与注入；module-level app 会与 reload 冲突 |
| B | 引入配置化的所有者：`Settings.identity`（默认 `me`），所有渠道的主体都映射到 `owner:{identity}`；个人记忆只按它读写 | 单用户产品只有一个人类；这是唯一能让"记住这个人"成立的模型 |
| C | 飞书记忆作用域按 id 段与 `ou_`/`oc_` 前缀判定：`ou_` → 个人；`oc_`（含带 user/thread 尾段）→ 场所；无法判定 → 视为场所（隐私安全方向）+ 记一次日志。场所会话**只读场所键**，不读个人记忆 | 宁可群聊少知道一点，也不能把个人记忆注入群聊 |
| D | SDK 会话 → 个人作用域（SDK 是 owner 自己的工具），并在 spec 里写明；`sdk:{随机}` 不再产生孤立作用域 | 与单用户模型一致 |
| E | 新增任务组，逐文件列出必须同步更新的断言（`test_context_engine_memory`、`_retrieval_strategy`、`_l4`、`test_memorize`、`test_settings_completeness`、`_deprecation`、`test_builtin_tool_settings`、`test_subagent_handoff_settings`） | 这些文件在 6.4/7.2 必红，不列就是违反"不新增失败"的承诺 |
| F | 新增 `specs/memory-tools/spec.md` | 用户可见能力必须有 spec 承接 |
| G | E 表收敛为一份**只含引擎文件**的清单（E1–E10），proposal/design/tasks/AGENTS.md 全部引用同一份 | 消除 4 处不一致 |
| H | 用 `truncate_to_tokens(text, n)` 取代 `chars_for_tokens(n)`；spec 措辞保留"互为逆"但定义为"裁剪结果可放回原预算" | 见上裁决 |
| I | 任务 2.3 的 grep 扩为 `(\*\|//)\s*4`，并把 `hardening.py:78` 列入 | 否则中文超长消息仍绕过安全网 |
| J | 默认 `agent.default_model` 显式设为导入/声明的模型；`models` 为每个模型填 `modalities`；新增"默认供应商 + 缺密钥报变量名"任务组 | 首轮可用是产品底线 |
| K | 新增首次启动安全任务：监听 `127.0.0.1`、生成 jwt 密钥与管理员口令写入数据根（0600）、默认档位非 yolo；同步 `Dockerfile`/`scripts/start.sh` | 否则开源产物在局域网上是零防护 + yolo |
| L | D7 与任务 8.1 明确"用真正的 JSONC 解析（不逐行去注释）"，fixture 必须含 `http://` 值 | 真实配置里 9 个供应商的 baseURL 全含 `//` |
| M | 产品装载器是唯一装载入口；不用引擎的 `load_settings()`；`_ensure_example_config` 写到数据根 | 消除对 `~/.zeyi` 的读写 |
| N | 任务 11.3 拆为 (a) 网页 + 真模型可验维度；(b) 跨渠道用服务端集成路径驱动两个适配器（不依赖飞书网络） | 不留"必然 FAIL"的验收项 |

## 3. 吸收的 🟡（要点）

Slot1：能力清单不得写进人格（与 `tooling_section` 重复且可自相矛盾）；6.6 依赖 7.2 的顺序；`system_zone_tokens` 需按新计量重定并测非人格段仍存活；同 id 跨供应商需定优先级；5.4 的 RED 是自造证据；无 `:s:` 语义须写明；`agent-persona` 的"只在预算不足时裁附录"措辞须收窄。
Slot2：`len//4` 是 **5 处**不是 6 处（`hardening.py:95` 是委托包装）；上游是 **371 个提交、370 个不合规**；`Chat.tsx:100`、`settings.py:25-30`、`webhook.py:134`、`app.py:303` 四处锚点修正；`handler.py:563`、`settings.py:657-661`、`clawhub_client.py:29` 三处遗漏。
Slot3：`web/package.json` 的 `zeyi-web` 与 localStorage 键需决策；`pyproject` 的自引用 extra `all=["zeyi[...]"]` 会在改名后失效；AGENTS.md 不会冲突；品牌工作未记入 What Changes。
Slot4：CJK 边界须定义（假名/谚文/半角假名/全角数字差异 4 倍）；空 core 未校验；提供者每轮可能抛错；空正文技能被误报 not found；`progressive_disclosure=false` 绕过启动校验；`{env:}` 未设与 `{file:}` 尾换行；重复模型 id 静默取首个。

## 4. READY GATE 判定（第一轮）

| # | 项 | 结果 |
|---|---|---|
| 1 | ≥3 种正交方法论最后一轮 0 🔴 | ❌ 三项均报告 🔴 |
| 2 | Ground-truth 覆盖 ≥80% | ⚠️ 74% 严格 / 97% 放宽，且发现 2 处事实错误 |
| 3 | 用户域签核 | ✅ 设计文档已由 owner 批准（本 change 的 8 项决定见 design 第 19 节，owner 说"可以"） |
| 4 | 无未核验假设 | ❌ 存在（如"上游 372 提交"、"6 处副本"） |
| 5 | Finding 对齐度 | ✅ 主 🔴 命中 2–3/4；单方法命中的 8 条已逐条记入处置表 |
| 6 | 真机 e2e | 未开始（本阶段是 artifacts 审查） |
| 7 | 覆盖矩阵无 ✗✗✗ | 见 §5 |

**结论：NOT READY。** 按 §1 处置表修订 artifacts 后重审。

## 5. 覆盖矩阵（风险类 × slot）

| 风险类 | Slot1 | Slot2 | Slot3 | Slot4 |
|---|---|---|---|---|
| 数据完整性 / 误归属 | ✅ B、C | △ | ✅ B | ✅ B、C、D |
| 安全 / 隐私 | ✅ K | — | △ | ✅ C |
| 性能 / 资源 | △ H | — | — | △ 1.3 |
| 正确性 / 逻辑 | ✅ H、J | ✅ 计数 | ✅ E、F | ✅ H、L |
| 组织结构 / 抽象 | ✅ Y1 | — | ✅ G | — |
| 并发 / 多窗口 | — | — | — | △ |
| 迁移 / schema | ✅ | ✅ | ✅ E | ✅ 2.5 |
| **可验证性**（本项目的核心要求） | ✅ R10 | △ 3117 未执行 | ✅ 各任务验证方法 | ✅ 反例可构造 |

**✗✗✗ 行：无。** 八个风险类各至少被 1 轮实审命中。两处口径缝需点名核实：
- 「性能/资源」只有 Slot1 的 H 与 Slot4 的 1.3 触及（均为计量相关），已合并处置；
- 「并发/多窗口」四轮都只轻触。本 change 不引入并发面（P0 无后台任务），但任务 6.3 的跨会话测试涉及同一存储的并发读写，已在修订中要求该测试串行断言、不依赖时序。

## 6. 下一步

修订 artifacts → 同一 4-slot 重审 → 直到 ≥3 种正交方法最后一轮 0 🔴 且覆盖矩阵无 ✗✗✗，才进入 apply。

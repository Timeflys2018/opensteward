# P0 Artifacts 4-slot 审查（第三轮）

日期：2026-12-04（**本文为补写**）
对象：`openspec/changes/p0-merge-zeyi-and-skeleton/` v3
方法：`reviews/review-methodology.md` Phase 3 并行 4-slot，锚点基准 `zeyi@dfa88fc`。

## 0. 关于本文的来源（必读）

第三轮审查**当时执行过，但没有落盘**。第四轮 Slot1/Slot2/Slot3/Slot4 各自独立发现 `design.md:7` 引用了不存在的 `...-review-r3.md`，这条引用因此成为 R4 的一条 🔴（provenance 断裂：一个以"可验证"为核心要求的 change，其自身处置链缺一环）。

本文是在 R4 之后补写的：**内容由 `r2` 的处置表与 R4 各 slot 的"Round-3 findings"回溯表重建**，不是当时的原始记录。凡本文与 R4 文档冲突处，以 R4 为准。写本文的目的是让 `design.md:7` 的引用可解析，并把"第三轮处置了什么"固定下来，而不是伪造一份当时的逐条输出。

## 1. 结果

| Slot | 工位 | 第三轮结果 |
|---|---|---|
| 1 | Oracle（逻辑/架构） | 6 🔴 / 6 🟡 |
| 2 | ground-truth（事实核实） | 2 🔴 / 4 🟡 |
| 3 | cross-consistency | 5 🔴 / 6 🟡 |
| 4 | adversarial | 4 🔴 / 9 🟡 |

去重后 🔴 共 **17 条**（R1 21 → R2 20 → R3 17）。收敛主要来自三处结构性修法，而不是逐条打补丁。

## 2. 第三轮关闭的 R2 遗留（逐条）

| R2 编号 | 发现 | 第三轮处置 |
|---|---|---|
| P | 记忆工具与记忆命令击穿隔离 | D5 加"读写规则"表：`memory_*` 与记忆类命令对非所有者**不可用并给出原因**；`memory-tools` spec 与 10.1 同步 |
| Q | 所有者没有绑定任何人类 | `Settings.owner.web_user_ids`；多于一个网页账号且列表为空 → 启动失败；`memory-scope` spec 新增"无法判定时拒绝启动" |
| R | 反应路径用群事件造私聊形状键 | 随 P0 scope cut 移出（反应路径属飞书语义）；但 R4 发现这个 cut 只是把它藏进了 D5 兜底，见 R4-R1 |
| S | SDK `session_id` 传参写进场所作用域 | `sdk:<任意>` → 个人，登记为行为变化 |
| T | 3.5 在数据根落地前跑真实启动 | 3.5 降级为"复验安装"，真实启动移到 7.6 + 隔离 HOME |
| U | `file` 不是合法会话后端；`/health` 的 storage 是类名 | 全部改 `sqlite` / `SqliteSessionStore`；7.6 断言类名 |
| V | E 表不完整、E1 有歧义 | E 表补 `planning.py`、`hardening.py`；E1 拆为引擎侧 + 产品侧双位置 |
| W | hardening 的修法在 D4 下无目标 | 改为**语义变更**：`estimate_tokens(text) > context_window * oversized_fraction`；spec 删掉"反推字符阈值" |
| X | 6.7 的 grep 在组 6 必然非空 | grep 移到 11.3；6.7 改为修前缀匹配本身 |
| Y | 配置位置未定义 | `$OPENSTEWARD_CONFIG` else `~/.opensteward/opensteward.json`，D3/D6/spec/3.1 四处一致 |
| Z | 三个未列出的会红测试 | `test_memory_archive`、`test_memory_e2e`、`test_context_engine_bootstrap` 进 6.6 |
| AA | `.gitignore` 并集吞掉 `openspec/` | 1.4 排除 `openspec/` 并加 `check-ignore` 验证 |
| AB | Dockerfile/start.sh 仍启动引擎工厂 | `start.sh` 进 9.2；Dockerfile 明确推迟到 P4 并记录理由 |
| AC | 合并后的树装不上 | 1.5 先构建 `web/dist` 再装；1.6 改名后重装并 `import opensteward` |

## 3. 第三轮剩余的 17 条 🔴（R4 逐条复核）

R4 的四个 slot 都带了一张"Round-3 findings"回溯表。把四张表合并去重，第三轮仍开的问题集中在两条主线：

1. **cut 之后的边界不闭合**：`飞书/场所/群/反应` 从正文删掉了，但删的方式是"不再提"，而不是"写成规则"。于是 `其它前缀 → 个人` 这条兜底成了隐式规则，把被删掉的语义又装了回来（R4-R1），同时 E8 的"4 处硬编码"里还留着两个 `channels/feishu/*` 文件（R4-R4）。
2. **"不新增失败"的承诺没有配一张可核对的清单**：6.6 的清单里有一个**不存在的路径**，并漏掉了两个会红的文件（R4-R5）；12.6 的验证要求 `install.sh` 已改，但没有任何任务去改它（R4-R6）。

其余分布在 D3/D8 的未定义分支、spec 与 design 的文字漂移（`{file:}` 首尾空白、serve/dev 形态标签）、以及 `design.md:7` 的引用断裂。

## 4. 结论

第三轮的收敛是真的：R2 的 14 条结构性红色全部有对应改法，且 R4 复核后**没有一条被推翻**。但第三轮引入了两类新问题：**scope cut 是文本删除而非规则化**，以及**清单类任务无人复核**。两者都在 R4 被抓住，处置见 `2026-12-04-p0-artifacts-review-r4.md`。

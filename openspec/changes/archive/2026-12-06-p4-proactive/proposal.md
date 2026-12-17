# Proposal

## Why

P0–P3 之后产品能对话、能记（**当模型主动调 `memorize` 时**）、能定时盯事、能上网页办事。但它还不"主动"：如果模型没想起来调 `memorize`，用户说过的偏好就只留在那一段对话里。

实测过这个差别：会话说"记住：我喝美式，不加糖"，模型调了 `memorize`，第二个会话能答上来；但普通聊天里顺口提到的"我住杭州""周三固定开会""别给我推辣的"，**没有任何东西把它留下**。这正是"会长期记住你"和"一个会话内记住你"的区别。

三个具体缺口：

1. **抽取依赖模型自觉**。`memorize` 要模型判断"这句值得记"并主动调用；真实对话里它经常不调（尤其在一心办别的事时）。
2. **没有增量水位**。引擎有 `archive_session_background` 与 `sop_extraction`，但它们是"整段会话归档/流程抽取"，不是"这段对话里关于用户的新事实"。重复跑会重复写。
3. **没有可解释与可关闭**。自动记忆最怕"偷偷记了我不想被记的东西"。必须有开关、有来源、能删。

## What Changes

- **新增自动事实抽取**（`src/opensteward/memory/extractor.py`）：用一次严格的 JSON 提示，从最近若干轮**用户消息**里抽取"关于用户的稳定事实"（身份、长期偏好、固定安排、明确边界），跳过一次性指令与寒暄。写入走与 `memorize` **完全相同**的路径（`MemoryEntry` + `owner.personal_key`），不新建第二套记忆存储。
- **新增增量水位与去重**：`opensteward.db` 加 `proactive_state` 表记录每个会话抽到哪里；新事实与既有记忆做近似去重（避免"我喝美式"记十遍）。
- **新增后台循环**：经 `AppExtensions.on_startup`（P2 的 E12）交给 `TaskManager`，定期扫描"有新用户消息的会话"并抽取；关停随 drain 取消。
- **可解释可关闭**：抽取出的记忆带 `source_session_id`；配置 `proactive_memory.enabled`（默认开）与 `proactive_memory.min_messages`（默认 3）。用户说"别记这个"时，模型调 `forget` 删除——自动记忆必须能被显式撤销。

## Impact

- 受影响规格：新增 `proactive-memory`。
- 受影响代码：`src/opensteward/memory/`（新增：`extractor.py`、`proactive.py`）、`src/opensteward/scheduling/store.py`（加 `proactive_state` 表）、`src/opensteward/app.py`（装配）。

## 非目标（本 change 不做）

- **不做目标追踪的独立工具集**（`goal_create` 等）。用户的长期目标先作为"事实"记下来（category=`goal`），能被检索到、能被 `forget` 删掉；独立的目标生命周期（进度、子任务、完成判定）留到 P4.1——把它硬塞进抽取器会让两者都做不实。
- **不给记忆加向量检索**。当前记忆量级（几十到几百条）用现有检索够用，加向量库是成本而不是收益。

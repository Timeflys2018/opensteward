# OpenSteward P4 报告：主动记忆

- 变更：`openspec/changes/archive/2026-12-06-p4-proactive/`（已归档；生效规格见 `openspec/specs/proactive-memory/`）
- 日期：2026-12-06
- 环境：macOS arm64 / Python 3.12.9 / 真实模型 `deepseek/deepseek-v4-pro`

## 1. 结论

产品第一次**不问也会记**。真机验收走完整条链路，全程没有说"记住"：

| 步骤 | 结果 |
|---|---|
| 普通聊天说"我住杭州，周三下午固定开会，我不吃辣" | 20 秒后后台抽出 3 条事实，`source_session_id` 指向该会话 |
| 新会话问"我住哪/周三有什么安排/我吃辣吗" | 三问全中，且该会话里没有任何记忆工具的调用记录 |
| 说"别记我住哪，把这条记忆删掉" | `memory_forget` 删除成功，`facts` 表里再无"杭州" |
| 再开新会话问"我住哪个城市" | 答"没有找到你住哪个城市的记录"，并主动提出"你愿意再说一次吗" |

关键差别就在"没被要求也记"：交付前，只有模型主动调 `memorize` 才会留下东西，
而普通聊天里它经常不调。

## 2. 两个真缺陷（都是真机才现形）

| # | 缺陷 | 影响 |
|---|---|---|
| **D1** | 引擎的 `forget` **只查 `procedures` 表**，而自动抽取的用户事实在 `facts` 表——产品里唯一的删除工具够不到用户事实 | "可撤销"只是文案：用户说"别记这个"，系统只能回答"我找不到删除入口" |
| **D2** | 即使补了工具，`index_get` 也看不到 facts 表里的条目；且按内容删除时 `search` 是模糊的（一次命中 6 条） | 拿着 `memory_search` 给出的**正确 ID** 依然删不掉 |

修法：新增产品层 `memory_forget`（按 ID 或按内容删）；按 ID 直查 `facts`/`procedures`
（与引擎 `ForgetTool` 同款做法）；按内容先收敛成**强匹配**（包含或 Jaccard ≥ 0.6），
唯一才删、多条列候选——**猜错就是删错**。

## 3. 设计要点

- **只喂用户消息**：助手输出是我们的推测，写进长期记忆会自我强化——下次检索到它又被当成用户事实。
- **宁少勿滥**：解析失败、空数组、字段不全一律零写入。
- **复用 memorize 的写入路径**：同一个 `MemoryEntry`、同一把 `owner.personal_key`。另建存储会让检索"一半看不见"。
- **水位只前进不后退**：倒退会让同一段对话被反复抽取，既重复记忆又白烧 token。
- **关闭后连会话都不读**：用户关掉主动记忆，就不能还在偷偷看对话。

## 4. 证据

### 4.1 单测/集成（27 条新增）

| 文件 | 条数 | 覆盖 |
|---|---|---|
| `test_opensteward_fact_extractor.py` | 7 | 只喂用户消息、空数组零写入、非法 JSON 零写入、字段不全丢弃、owner 键写入、去重 |
| `test_opensteward_proactive_state.py` | 7 | 水位往返/按会话隔离/只前进、增量只取新用户消息、辅助消息排除 |
| `test_opensteward_proactive_loop.py` | 5 | 关闭零调用、逐会话处理、单个失败不连带、可取消、可唤醒 |
| `test_opensteward_memory_forget.py` | 8 | 按内容删/多命中不猜/没命中明说/短 ID/索引为空但表里有 |

全量：**3631 passed / 10 failed（既有）/ 34 skipped**，与基线双向差集为空；
`mypy src/opensteward` 37 文件 0 error；`ruff` 干净。

### 4.2 真机留证

`/tmp/opensteward-cdp-p1/p4_{tell,recall,forget,after}.txt`。抽取结果（`facts` 表）：

```
用户不吃辣。                                    ← web:admin:cdp-p4_tell
用户每周三下午有固定会议，该时段不便打扰。        ← web:admin:cdp-p4_tell
用户住在杭州。                                  ← web:admin:cdp-p4_tell
```

删除后：`含杭州: （无）`，总数从 8 → 7。

## 5. 已知问题（PEF）

| # | 问题 | 影响 | 计划 |
|---|---|---|---|
| P1 | **目标追踪不做独立工具集** | 用户长期目标只作为 `goal` 类事实存在，没有进度/子任务/完成判定 | P4.1（见 proposal 非目标）：硬塞进抽取器会让两者都做不实 |
| P2 | 抽取只看最近 20 条用户消息 | 很长的会话早期内容可能被略过 | 水位 + 分批可解，暂够用 |
| P3 | 去重阈值 0.8 偏保守 | 同一事实的不同说法可能各存一条 | 有意为之：宁可多一条，也不要误删/误合并 |
| P4 | 巡检默认 5 分钟一轮 | 刚说完的事实不是"立即"可召回 | 可在配置里调 `interval_seconds`；实测 20 秒一轮可用于验证 |
| P5 | 抽取结果没有"低置信度"标记 | 极少数弱事实也会入库 | 已记录 `confidence` 但未用于过滤 |

## 6. 复现命令

```bash
.venv/bin/python -m pytest tests/unit/test_opensteward_fact_extractor.py \
  tests/unit/test_opensteward_proactive_state.py tests/unit/test_opensteward_proactive_loop.py \
  tests/unit/test_opensteward_memory_forget.py -q

# 配置里把间隔调短便于观察
# ~/.opensteward/opensteward.json → "proactive_memory": {"interval_seconds": 20, "min_messages": 1}
```

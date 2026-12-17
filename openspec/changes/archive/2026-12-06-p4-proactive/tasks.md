# Tasks

全部落在 `src/opensteward/`；`src/zeyi/` 零改动（复用 memorize 的写入路径与既有记忆存储）。

## 1. 抽取器

- [x] 1.1 先写失败测试 `tests/unit/test_opensteward_fact_extractor.py`：①只把 **user 角色**消息喂给模型（断言提示里不含助手文本）；②模型返回 `[]` → 零写入；③返回非法 JSON → 零写入且记警告；④成功时用 `owner.personal_key` 写入、`source_session_id` 正确；⑤与既有条目 Jaccard ≥ 0.8 时跳过；⑥缺少必填字段的条目被丢弃而不是半写。验证：六条先红
- [x] 1.2 实现 `src/opensteward/memory/extractor.py`：`FactExtractor.extract(session_id, messages) -> list[Fact]`，提示词按 design D3 的四类 + 排除项；写入走 `MemoryEntry` + `memory_store.store`。验证：1.1 转绿

## 2. 水位与去重

- [x] 2.1 先写失败测试 `tests/unit/test_opensteward_proactive_state.py`：①`proactive_state` 表随 `init()` 建好；②记录水位后只返回新条目；③同一会话跑两轮且无新消息 → 第二轮不调用模型；④水位按 entry id 单调推进。验证：四条先红
- [x] 2.2 实现：`scheduling/store.py` 增 `proactive_state` 表与读写方法；`memory/proactive.py` 的增量判断。验证：2.1 转绿

## 3. 后台循环与开关

- [x] 3.1 先写失败测试 `tests/unit/test_opensteward_proactive_loop.py`：①关闭开关时**一次模型调用都没有**；②有新区块才调；③可被唤醒、可被取消、取消后无残留任务；④一轮失败不退出循环。验证：四条先红
- [x] 3.2 实现 `src/opensteward/memory/proactive.py` 的循环，并在 `app.py` 经 `on_startup` 交给 `TaskManager`。验证：3.1 转绿

## 4. 配置

- [x] 4.1 先写失败测试：`proactive_memory.enabled=false` / `min_messages=5` 能生效且不污染引擎 `Settings`（`extra=forbid`，需要在 `model_validate` 之前剥离，同 `skills_dirs`/`browser`）。验证：两条先红
- [x] 4.2 实现 `settings.py` 的剥离与默认值。验证：4.1 转绿

## 5. 真机

- [x] 5.1 普通聊天里说"我住杭州，周三下午固定开会"（**不说"记住"**）→ 等抽取完成 → 新会话问"我住哪/周三有什么安排"—表现一致
- [x] 5.2 "别记我住哪" → `forget` 删除 → 新会话答不上来
- [x] 5.3 关闭开关后跑同样对话 → 记忆库零新增
- [x] 5.4 证据落 `/tmp/opensteward-p4/`

## 6. 文档与归档

- [x] 6.1 `docs/reports/2026-12-07-p4-proactive.md`：只抽用户陈述的理由、去重与水位、证据分层
- [x] 6.2 `AGENTS.md` 补主动记忆小节（开关、来源、可撤销、为什么不做目标工具集）
- [x] 6.3 全量回归 + ruff + mypy → `openspec validate p4-proactive --strict` → 归档

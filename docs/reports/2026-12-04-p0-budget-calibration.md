# P0 预算核定：system_zone_tokens

日期：2026-12-04
测量对象：`agent.prompt_budget.system_zone_tokens` 的产品默认值
人格版本：`src/opensteward/persona/__init__.py` 的 v1（真实人格，非占位文本）

## 结论

**选定值：4096（维持引擎既有默认值）。**

测量表明 4096 对典型与较重载荷都留有充分余量，且极端载荷下被裁的正是设计允许的那几段
（附录 → 技能 → bootstrap → l1_snapshot），核心段在任何预算下都完整。因此不改默认值——
改变它没有测量依据支持，反而会挤占本可用于记忆与会话历史的上下文。

## 人格自身占用

| 段 | 字符数 | 估算 token |
|---|---|---|
| `core`（身份/价值观/尽职调查/谨慎与一致性/安全） | 452 | **401** |
| `appendix`（写作细则） | 141 | **121** |
| 合计 | 593 | 522 |

核心段占 4096 的 9.8%，附录占 3.0%。两段合计 12.7%。

## 六段全存活所需预算

载荷由「11 个工具 + 8 个技能 + 12 条记忆 + 6 行 bootstrap + 人格两段」构成，
工具描述与技能描述用中文，与产品实际形态一致。

| 载荷 | 六段全存活的实测总量 |
|---|---|
| light（8 工具 / 5 技能 / 8 记忆 / 4 行 bootstrap） | 1073 |
| typical（11 / 8 / 12 / 6） | **1339** |
| heavy（18 / 20 / 30 / 15） | 2398 |
| max（30 / 40 / 60 / 30） | 4170 |

默认值 4096 相对 typical 有 **3.06 倍**余量，相对 heavy 有 1.71 倍，只在 max 载荷下不足
（缺口 74 token，被裁的是 `persona_appendix`）。

## 裁剪顺序的实测行为

在 400–1267 区间逐档下调预算，观察各段命运：

| 预算 | 仍存活的段 | 核心段完整 |
|---|---|---|
| 1200 | 六段全在 | 是 |
| 1100 | 附录被裁（121 → 55） | 是 |
| 1000 | 附录被移除，技能段被裁（282 → 238） | 是 |
| 900 | 附录移除，技能段裁到 138 | 是 |
| 800 | 附录移除，技能段裁到 38 | 是 |
| 700 | 附录 + 技能移除，bootstrap 裁到 52 | 是 |
| 600 | 附录 + 技能 + bootstrap 移除，l1_snapshot 裁到 149 | 是 |
| 500 | 只剩 identity + tools，l1_snapshot 裁到 49 | 是 |
| 400 | 只剩 identity + tools（总量 552，超出部分如实告警） | 是 |

要点：
- **附录永远第一个被裁**，与 `_TRUNCATION_PRIORITY` 首位一致。
- **核心段在任何预算下都逐字完整**，包括预算远小于核心段本身的情况（400 时如实记录
  "still over budget" 告警，而不是截断安全条款）。
- `tools` 段不可裁剪，因此预算低于「核心段 + 工具段」时无法满足，系统选择告警而非破坏它。

## 复现方式

```sh
.venv/bin/python -m pytest tests/unit/test_persona_budget.py -q
```

对应断言：`TestBudgetCalibration::test_real_persona_leaves_room_for_tools_and_memory`
（用 `Settings()` 的默认预算 + 真实人格 + 11 个工具 + 20 条中文记忆，断言 identity /
tools / l1_snapshot 三段都在场且总量不超预算）。

## spec Scenario 与测试的对应表

| `agent-persona` Scenario | 对应测试 |
|---|---|
| 预算充足 | `TestBudgetWithRealPersona::test_ample_budget_keeps_both` |
| 预算不足先裁附录 | `test_tight_budget_cuts_appendix_first_and_keeps_core_verbatim` |
| 核心段超出预算 | `test_core_over_budget_stays_whole_and_warns`、`test_all_five_sections_survive_a_tight_budget` |
| 空人格与仅空白人格被拒绝 | `TestPersonaPartsShape::test_blank_core_is_rejected`、`test_empty_core_is_rejected` |
| 清单与实现一致 | `tests/unit/test_opensteward_injection.py::TestToolSurfaceConsistency::test_every_registered_tool_reaches_the_prompt` |
| 人格不重复列能力 | `test_core_and_appendix_have_no_capability_inventory` |
| 未实现的能力不出现 | `test_persona_names_no_unimplemented_capability` |
| 无第三方归属声明 | `TestPersonaAttributionAndHonesty::test_final_prompt_has_no_third_party_attribution` |
| 归属可追溯 | `test_persona_supports_self_description` |
| 中文核心段的占用被正确评估 | `TestPersonaPartsShape::test_chinese_core_is_measured_per_char` |
| 中文不被过度裁剪 | `TestBudgetWithRealPersona::test_chinese_core_not_over_truncated` |

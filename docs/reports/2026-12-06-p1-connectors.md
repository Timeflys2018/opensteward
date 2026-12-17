# OpenSteward P1 连接器报告：飞书 CLI、mico 文档与审批链路

- 变更：`openspec/changes/archive/2026-12-06-p1-connectors/`（已归档；生效规格见 `openspec/specs/connector-registry/`）
- 日期：2026-12-06
- 环境：macOS arm64 / Python 3.12.9（仓库内 `.venv`）
- 真实模型：`deepseek/deepseek-v4-pro`，经 Mify 网关
- 本机连接器现状：`mico` 在 PATH（`/Users/timeriver/bin/mico`）且已登录；**飞书凭据不存在**；`gmail` 仅登记

## 1. 结论

连接器这一层的判据不是"登记了几个"，而是**模型读完 `connector_search` 就能拼出可执行调用**。
按这条判据，交付前三个真缺口：

| # | 缺陷 | 严重度 | 状态 |
|---|---|---|---|
| D1 | 飞书承诺"主动发消息"却**没有任何模型可调的入口**（引擎的飞书是入站通道，只有 `reply_text`/`send_card`/`read`） | should-fix | 已修：`opensteward feishu probe\|send\|read` |
| D2 | `mico` 的 `CONNECTOR.md` 只写 6 个子命令，实测 **26** 个；漏掉的正是"任务与工作项""自动巡览"这类技能要用的 | should-fix | 已修：按真实分组写全，并由测试双向锁 |
| D3 | `connector_search` 不告诉模型"该敲什么命令"，模型只能猜前缀 | should-fix | 已修：`connector.yaml` 增 `cli` 字段并在结果中返回 |
| D4 | 声明与文档没有任何机械校验 | should-fix | 已修：三条断言（前缀可解析、mico 文档双向一致、planned 明说未实现） |

验证过程中还抓到一个**引擎侧 blocker**，不在本 change 计划内但必须当场修：

| # | 缺陷 | 严重度 | 状态 |
|---|---|---|---|
| **D5** | Web 通道的审批**永远无法通过**：登记 pending 用 `web:{user}:{conv}`，回传却用裸 `conversation_id`，两把键永不相等 → 任何需审批的工具都等 60 秒超时被拒 | **blocker** | 已修（引擎改动 **E11**），真机复验通过 |

D5 的影响面远超本 change：Web 界面里 `write`/`edit`/`bash`（非只读命令）全是"点了同意也算拒绝"，
P2 的定时任务审批与 P3 的浏览器动作审批都压在这条链路上。**不修就无法推进后续阶段。**

## 2. 基线对比

```
.venv/bin/python -m pytest tests/unit tests/integration -m "not e2e" -q
→ 10 failed, 3496 passed, 34 skipped
```

失败集合与 `/tmp/baseline.txt` **双向差集为空**。10 条均为环境性既有失败
（`test_office_read.py` 6 条缺 `python-docx`，`test_integration.py` 4 条读宿主 `~/.agents/skills`）。

本 change 新增测试 **17 条**：

| 文件 | 条数 | 覆盖 |
|---|---|---|
| `tests/unit/test_opensteward_feishu_cli.py` | 9 | 三个子命令、互斥参数、缺凭据退出码、`--json` 结构 |
| `tests/unit/test_opensteward_connector_search.py` | 4 | `cli` 字段、planned 不可用、字段集合稳定 |
| `tests/integration/test_connector_docs.py` | 3 | 前缀可解析、mico 文档双向一致、planned 明说未实现 |
| `tests/unit/channels/web/test_chat.py::TestApprovalRoundTrip` | 1 | 审批回传命中派生键（E11 回归） |

`mypy src/opensteward` 20 个文件 0 error；`ruff` 在本 change 文件集干净。
`src/zeyi/channels/web/chat.py` 仍报 2 条（`:92` SIM103、`:537` SIM105）——**纯净检出 `dfa88fc`
同样报这两条**，本次改动只落在 249/445/691 行。

## 3. 缺陷详情

### D5（E11）：审批键不匹配

| 环节 | 用的键 | 位置 |
|---|---|---|
| `chat.send` 派生 session id | `web:{user}:{conv}` | `chat.py:434` |
| 通道侧登记 pending | 同一把 `session_id` | `tool_approval_hook.py:88` |
| `handle_tool_approve` 回传 | **裸** `msg.conversation_id` | `chat.py:680` |

前端发的是裸 uuid，于是决定被写进一个没有 pending 的键，真正的 pending 只能等超时。

**修复前（审计日志原文）**：

```
{"tool_name":"bash","decision":"deny","decided_by":"auto:timeout","elapsed_ms":60000}
```

**修复后（同一条指令，同一台机器）**：

```
{"tool_name":"bash","decision":"approve","decided_by":"user","elapsed_ms":0}
```

模型回复也变了：修复前是"命令被拒绝了，没有执行"；修复后是"这次执行了，退出码 0"，
并贴出真实的 `mico auth status` 输出（token 打码为 `mul_a3bc2d6b...`）。

修法是抽出 `web_session_id(user_id, conversation_id)`，`chat.send` 与 `handle_tool_approve`
共用。原 `test_stores_decision` 断言的**正是错误行为**（裸键能查到），已改为断言派生键，
并补一句"裸键必须查不到"。

### D1：飞书没有 CLI

引擎 `FeishuClient` 的方法清单里没有"向会话主动发纯文本"（只有 `reply_text` 回复某条消息）。
设计 §11 要求连接器是"CLI + `CONNECTOR.md`"，于是补在本产品侧：

- `probe`/`read`/卡片发送 → 复用引擎客户端；
- 纯文本发送 → 直接构造 `CreateMessageRequest`，**照抄引擎 `reply_text` 的写法**，
  注释标注"引擎一旦提供 `send_text` 就改调"。

不选"给引擎加方法"的理由：要改 `src/zeyi/`、更新 E 表、并承担上游合并冲突，而这里只需 20 行。
代价是协议代码两侧各一份，用注释标注替换点。

### D3：`cli` 字段

```yaml
id: feishu
cli: opensteward feishu     # 模型据此拼出 opensteward feishu send --to …
```

`planned` 的 gmail 显式写 `cli: ""`（不是省略字段），`connector_search` 返回空串，模型据此不试。
非字符串（数字/列表）登记直接判 `invalid-cli:<type>`，避免 `str(123)` 变成模型会照着敲的命令。

## 4. 真实环境证据

留证目录：`/tmp/opensteward-connectors/`

| 场景 | 命令 | 结果 |
|---|---|---|
| 飞书缺凭据 · probe | `opensteward feishu probe` | **退出码 2**，stderr 同时点名 `channels.feishu.appId` 与 `channels.feishu.appSecret`，未构造传输层、未发请求 |
| 飞书缺凭据 · send | `opensteward feishu send --to oc_test --text hi` | 同上（`feishu-send-no-creds.txt`） |
| mico 真实调用 | `mico auth status`、`mico wiki --help` | 真实返回：server 打码地址 + token 前 8 位；wiki 子命令表完整（`mico-real.txt`） |
| 对话 · 飞书怎么发 | "飞书能发消息吗？告诉我具体该怎么发" | 模型给出三条 `opensteward feishu` 用法，并明确"缺 appId/appSecret，配好才能 probe" |
| 对话 · mico 能做什么 | "mico 能做什么？用 connector_search 看一下" | 按文档列出 26 个子命令；`bash` 被审批拦下时**如实说"被拦了"**，没有编造结果 |
| 对话 · 审批链路（E11） | "跑一下 mico auth status" | 修复后：审批送达 → 命令真实执行 → 贴出真实输出与退出码 |

**飞书真机收发未验证**（本机无凭据）。给 owner 的复验命令，按顺序执行即可：

```bash
# 1) 在 ~/.opensteward/opensteward.json 的 channels.feishu 里填入 appId/appSecret，然后：
opensteward feishu probe                                   # 期望：打印机器人 open_id
opensteward feishu send --to <你的 chat_id> --text "验证一次主动推送"
opensteward feishu read --chat <你的 chat_id> --limit 5     # 期望：能读回上面那条
```

这一步不做假客户端冒充通过：假客户端只能证明"调用了我自己写的假对象"，真正会出错的是
凭据、权限范围（`im:message:send_as_bot`）与 `receive_id_type` 选错——只有真凭据能暴露。

## 5. 已知问题（PEF）

| # | 问题 | 影响 | 计划 |
|---|---|---|---|
| P1 | 飞书真机收发未验证 | 飞书"主动推送"这一半没有真机证据 | owner 提供 appId/appSecret 后按 §4 复验 |
| P2 | 纯文本发送的协议代码与引擎各一份 | 上游改了发送协议要改两处 | 引擎若提供 `send_text` 则改调，代码里已标注 |
| P3 | `mico-drive-cli` 未单独探测 | 资产读取能力不完整时不报 | 与 `mico` 一起在 P1-connectors 后续补，或在 P2 顺带 |
| P4 | `bash` 的 "smart read" 自动放行会绕过人工审批 | 只读命令体验好，但边界靠规则判断 | 有意为之；`tools_requiring_approval` 可配 |

## 6. 复现命令

```bash
# 回归 + 静态检查
.venv/bin/python -m pytest tests/unit tests/integration -m "not e2e" -q
.venv/bin/python -m ruff check src/opensteward/ tests/integration/test_connector_docs.py
.venv/bin/python -m mypy src/opensteward

# 连接器真实状态
.venv/bin/python -c "
from opensteward.connectors.registry import load_connectors, describe
from pathlib import Path
specs, _ = load_connectors(bundled_root=Path('src/opensteward/connectors'), user_root=None)
for s in specs: print(describe(s, {}))"

# 飞书 CLI（缺凭据路径）
.venv/bin/opensteward feishu probe; echo "exit=$?"

# 文档与声明一致性
.venv/bin/python -m pytest tests/integration/test_connector_docs.py -q
```

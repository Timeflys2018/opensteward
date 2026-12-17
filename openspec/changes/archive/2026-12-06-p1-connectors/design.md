# Design

## 0. 事实基线（本机实测，2026-12-06）

| # | 事实 | 证据 |
|---|---|---|
| G1 | 飞书凭据在本机**不存在** | `env \| grep -i feishu\|lark` 无输出；`~/.opensteward/opensteward.json` 的 `channels` 只有 `web` |
| G2 | 引擎飞书通道是**入站**的 | `src/zeyi/channels/feishu/` 13 个文件，入口是 `webhook.py`；`handler.py` 处理收到的消息 |
| G3 | `FeishuClient` 现有方法：`probe_bot_identity`、`reply_text`、`reply_interactive_card`、`send_interactive_card(receive_id, receive_id_type, card_json)`、`patch_interactive_card`、`create_reaction`、`get_recent_messages(chat_id, limit)`、`download_image` | `client.py:39–195` |
| G4 | **没有"向会话主动发纯文本"的方法** | 全文只有 `reply_text`（回复某条消息）与 `send_interactive_card`（发卡片） |
| G5 | `mico` 在 PATH 上且已登录 | `/Users/timeriver/bin/mico`；`mico auth status` 返回 server 与 token 前 8 位 |
| G6 | `mico` 实际 26 个子命令，现有 `CONNECTOR.md` 只写了 6 个 | `mico --help`：agent、autopilot、conversation、im、issue、label、market、project、repo、skill、squad、wiki、workbench、workflow、workspace、connector、daemon、runtime、attachment、auth |
| G7 | `connector_search` 不返回"怎么调用" | `tools/connector_search.py` 的 `execute` 结果里只有 id/title/status/doc_path/capabilities |
| G8 | `opensteward` 入口是 argparse 子命令结构，只有 `serve`/`dev` | `app.py:172–191` |
| G9 | 引擎发纯文本的实现可在本产品侧照抄：`CreateMessageRequest` + `msg_type("text")` 已在引擎里用过 | `client.py:54–70`（`reply_text`） |

## 1. 决策

### D1 飞书补一个 CLI，而不是给引擎加方法

形态按设计 §11 的"一个 CLI + 一份 `CONNECTOR.md`"。引擎 `FeishuClient` 不改（AGENTS.md E 表不动），
缺的那一个"主动发纯文本"在**本产品侧**实现：

- `probe` / `read` / 卡片发送 → 复用 `FeishuClient`（已有方法，行为与通道内一致）。
- 纯文本发送 → `cli.py` 里直接构造 `CreateMessageRequest`（`msg_type("text")`），
  参数与鉴权取自 `FeishuSettings`。**这是照抄引擎 `reply_text` 的写法，不是第二套协议实现**；
  一旦引擎将来提供 `send_text`，这里改调引擎方法即可。

理由：给引擎加方法就要改 `src/zeyi/`、更新 E 表、并承担上游合并冲突，而这里只需要 20 行。
**代价**：同一段协议代码在两侧各有一份。用一条注释标注"引擎一旦提供 send_text 就替换"。

### D2 命令面：三个子命令，参数按 Lark 的真实枚举

```
opensteward feishu probe
opensteward feishu send --to <id> [--to-type chat_id|open_id|user_id|email] (--text T | --card-file F)
opensteward feishu read --chat <chat_id> [--limit N] [--json]
```

- `--to-type` 默认 `chat_id`：技能里最常见的场景是"发到某个群"。
- `send --text` 与 `--card-file` **互斥**，两个都给或都不给都是用法错误（退出码 2）。
- `read` 默认输出人能读的一行一条；`--json` 给出原文（含 `message_id`、`sender`、`create_time`），
  供模型解析。**默认不输出整段 JSON**，因为模型容易把大段 JSON 当答案直接抄给用户。
- 缺凭据：**任何**子命令都在参数解析后立刻失败，退出码 2，文案点名
  `channels.feishu.appId` 与 `channels.feishu.appSecret`，并说明"飞书是唯一能在关掉网页后
  推送的通道，配好它才有离线通知"。不尝试发请求、不打印假成功。

### D3 副作用与审批：靠 `bash` 现有的审批层，不另造一层

`send` 是副作用动作。本产品的 `tools_requiring_approval` 默认含 `bash`（`FeishuSettings` 同款配置在
`WebSettings` 里），所以模型经 `bash` 调 `opensteward feishu send` 时**已经**会被审批拦一道。
CLI 内部不再叠一层确认——两层确认会让用户点两次，实际是把注意力训练成无条件点"同意"。

`CONNECTOR.md` 里写清这一点，并要求模型在发之前把"发给谁、发什么、是不是群发"讲清楚。

### D4 `connector.yaml` 增加 `cli` 字段，`connector_search` 原样返回

```yaml
id: feishu
cli: opensteward feishu
```

- `connector_search` 结果里多一个 `cli` 字段；为空表示"没有可调用入口"，模型据此判断不要试着调。
- gmail 的 `cli` 留空且 `status: planned`——两者一致地告诉模型"别调"。
- 这个字段是**声明**不是探测：真正的可用性仍由 `status`/`bins`/`env`/`required_config` 四项判定。
  声明与实际不符时，模型会拿到一个能调用但会失败的命令——所以 `CONNECTOR.md` 必须与 `cli` 一致，
  由测试锁住（`cli` 指向的命令在本进程里必须可解析到子命令）。

### D5 三份 `CONNECTOR.md` 以实测命令为准

- mico：按 `mico --help` 的**真实分组**（CORE / RUNTIME / ADDITIONAL）写全 26 个，并强调
  "具体参数以 `mico <子命令> --help` 为准，不要凭记忆拼参数"；写入类子命令标副作用。
- feishu：写 `opensteward feishu` 的三条用法与四条注意事项（不可撤回、审批、群发要说明、缺凭据怎么办）。
- gmail：保持"未实现"，补一条"如何确认它没实现"（`opensteward feishu probe` 不适用；用
  `connector_search` 看 `status: planned`、`cli` 为空）。

## 2. 验证策略：分三层，飞书那层诚实降级

| 层 | 飞书 | mico | 判据 |
|---|---|---|---|
| 单测（CI） | `cli.py` 注入假 `FeishuClient`：三个子命令的参数解析、互斥校验、缺凭据退出码 2、`--json` 输出结构 | `connector_search` 返回 `cli`；`connector.yaml` 的 `cli` 与 `CONNECTOR.md` 一致 | 断言具体值，不跑网络 |
| 真机（本机） | **缺凭据路径**必须真跑：`opensteward feishu probe` → 退出码 2 + 点名两个配置键 | `mico auth status`、`mico wiki --help` 真实调用留证 | 贴真实终端输出 |
| 真机（需 owner） | 配好 appId/appSecret 后：`probe` 拿到 bot 身份、`send` 发到自己、`read` 读回 | — | 报告里给逐条命令，标注"待 owner 提供凭据" |

**为什么飞书不做假客户端当验收**：假客户端只能证明"我调用了我自己写的假对象"。
真正会出错的是凭据、权限范围（`im:message:send_as_bot`）、`receive_id_type` 选错——
这些只有真凭据能暴露。所以真机那层明确写成"待 owner 提供凭据"，而不是用 mock 冒充通过。

## 3. 风险

| 风险 | 处置 |
|---|---|
| 应用没开 `im:message:send_as_bot` 权限，`send` 返回 99991672 类错误 | CLI 把飞书返回的 `code`/`msg` 原样带出来，不翻译成"网络错误" |
| `receive_id_type` 传错（把 `open_id` 当 `chat_id`） | 默认 `chat_id`，并在报错时提示"群聊 ID 形如 `oc_…`，用户 ID 形如 `ou_…`" |
| 模型把 `read` 的整段 JSON 抄给用户 | 默认人类可读格式，`--json` 需显式请求 |
| 文本发送的协议代码与引擎重复 | 注释标注替换点；引擎若加 `send_text` 则改调 |
| mico 命令因版本升级而变化 | `CONNECTOR.md` 明确"以 `--help` 为准"，测试只锁"文档里提到的子命令在 `mico --help` 中真实存在"（门控：mico 不存在时跳过） |

## 4. 真机验证发现并修掉的引擎缺陷（E11）

验证审批链路时发现：Web 通道的审批**永远无法通过**。

| 环节 | 用的键 |
|---|---|
| `chat.send` 派生 session id | `web:{user}:{conversation_id}`（`chat.py:434`） |
| 通道侧登记 pending | 同一个 `session_id`（`tool_approval_hook.py:88`） |
| `handle_tool_approve` 回传 | **裸** `msg.conversation_id`（`chat.py:680`） |

前端发的是裸 uuid，于是回传键与登记键永不相等，`set_approval_decision` 写进一个没有
pending 的键，真正的 pending 只能等超时。审计日志给出了铁证：
`decision=deny, decided_by=auto:timeout, elapsed_ms=60000`。

**影响**：Web 界面里任何需要审批的工具（`write`/`edit`/`bash` 的非只读命令）都是
"点了同意也算拒绝"。P2 的定时任务审批、P3 的浏览器动作审批全都依赖这条链路，不修就无法推进。

**修法**：抽出 `web_session_id(user_id, conversation_id)`，`chat.send` 与
`handle_tool_approve` 共用。这是引擎改动，已登记为 **E11**（AGENTS.md E 表）。
原有 `test_stores_decision` 断言的正是错误行为（裸键能查到），已改为断言派生键，
并新增一条真实回归：pending 建在派生键上、回传裸 uuid 也必须能送达。

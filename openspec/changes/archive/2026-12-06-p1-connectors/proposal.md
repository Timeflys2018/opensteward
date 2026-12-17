# Proposal

## Why

P1 技能目录交付后，模型能读到 67 个技能、能搜索它们、能如实报告级别，但**没有一个连接器是模型真能调用的**。三份 `CONNECTOR.md` 承诺的能力与实际情况不符：

1. **飞书承诺了"主动发消息、读群消息、离线推送"，但没有任何模型可调的入口**。引擎里的飞书是**入站通道**（`src/zeyi/channels/feishu/client.py` 有 `reply_text`、`send_interactive_card`、`get_recent_messages`、`probe_bot_identity`），只在"用户先在飞书里说话"之后才会被触发。设计 §11 规定连接器形态是"一个 CLI + 一份 `CONNECTOR.md`，模型读说明后经 `bash` 调用"——飞书这一半**没有 CLI**，所以模型读完说明也调不动。技能里凡是"发到飞书通知我"的步骤全都走不通。
2. **`mico` 的 `CONNECTOR.md` 只写了六个子命令，实际有 26 个**。实测 `mico --help` 共 26 个：核心 15 个（`agent`、`autopilot`、`conversation`、`im`、`issue`、`label`、`market`、`project`、`repo`、`skill`、`squad`、`wiki`、`workbench`、`workflow`、`workspace`）、运行期 3 个（`connector`、`daemon`、`runtime`）、账号与本机 8 个（`attachment`、`auth`、`config`、`login`、`setup`、`update`、`user`、`version`）。文档漏掉的那几个恰好是"任务与工作项""自动巡览"这类技能真正要用的。
3. **`connector_search` 不告诉模型该怎么调用**。它返回 `id`/`title`/`status`/`doc_path`，但没有"调什么命令"。模型只能自己去猜前缀，猜错就报 command not found——技能里的第一步又断在这里。
4. **飞书不可用时没有可行动的报错**。现在只能靠 `connector_search` 说"缺 `channels.feishu.appId`"，用户配好之后仍然没有东西可调。

## What Changes

- **新增 `opensteward feishu` 子命令**（`send` / `read` / `probe`），复用引擎的 `FeishuClient`，让模型经 `bash` 就能主动发消息、读群最近消息、探测机器人身份。缺凭据时以明确文案与退出码 2 失败，并点名 `channels.feishu.appId`/`appSecret`，不假装成功。
- **`connector.yaml` 增加 `cli` 字段**（要调用的命令前缀），`connector_search` 把它返回给模型，并在报告里带上。三份登记目录分别填 `opensteward feishu`、`mico`、`gmail`（未实现则留空）。
- **重写三份 `CONNECTOR.md`，以实测命令为准**：mico 补齐 26 个子命令并按真实分组组织；飞书写清 `opensteward feishu` 的每条用法与"发出不可撤回"的注意事项；gmail 保持"未实现"，但补上"如何确认它没实现"。
- **本机不具备飞书凭据**，因此飞书的"真机收发"无法在本轮验证。交付的标准改为：CLI 行为有单测（假客户端）+ **缺凭据路径真机可复现**（贴真实输出）+ mico 走一次**真实调用**（`mico auth status`、`mico wiki` 只读查询）。等 owner 配上 appId/appSecret 后按报告里的命令复验一次即可。

## Impact

- 受影响规格：`connector-registry`（新增 `cli` 字段与"模型如何知道怎么调用"的要求）、`skill-catalog`（连接器文档与判级的联动说明）。
- 受影响代码：`src/opensteward/connectors/feishu/cli.py`（新增）、`src/opensteward/connectors/registry.py`（`cli` 字段）、`src/opensteward/tools/connector_search.py`（返回 `cli`）、`src/opensteward/app.py`（子命令挂载）、三份 `CONNECTOR.md` 与 `connector.yaml`。
- 不受影响：`src/zeyi/` 零改动（AGENTS.md E 表不动）；gmail 实现推迟到 P4（设计 §20 第 4 问）。

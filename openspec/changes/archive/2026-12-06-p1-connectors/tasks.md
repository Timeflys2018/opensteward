# Tasks

依赖顺序：1（`cli` 字段与检索返回）→ 2（飞书 CLI，可独立并行）→ 3（文档一致性断言）→ 4（三份文档重写）→ 5（真机与报告）。

引擎改动 E 表**不动**（零引擎改动），全部落在 `src/opensteward/`。

## 1. `cli` 字段：从登记目录到模型可见

- [x] 1.1 先写失败测试 `tests/unit/test_opensteward_connector_registry.py`：①`connector.yaml` 含 `cli: opensteward feishu` → `ConnectorSpec.cli == "opensteward feishu"`；②缺省时 `cli == ""`（不是 `None`，避免调用方两套判空）；③`cli` 为非字符串（数字/列表）→ 记为 `ConnectorProblem`，不让它变成 `str(123)` 混进结果。验证：三条先红
- [x] 1.2 改 `src/opensteward/connectors/registry.py`：`ConnectorSpec` 加 `cli: str = ""`，解析时按 1.1 的规则取值。验证：1.1 转绿
- [x] 1.3 先写失败测试 `tests/unit/test_opensteward_skill_search.py` 同目录的 `test_opensteward_connector_search.py`：①可用连接器结果含 `cli`；②`status: planned` 的连接器 `available` 为假且 `cli` 为空；③结果字段集合稳定（不多不少），防止以后加字段悄悄改变模型看到的结构。验证：三条先红
- [x] 1.4 改 `src/opensteward/tools/connector_search.py` 返回 `cli`。验证：1.3 转绿 + 手工核对一次真机输出
- [x] 1.5 三份 `connector.yaml` 填 `cli`：feishu=`opensteward feishu`、mico=`mico`、gmail 留空。验证：真机 `connector_search` 输出与文件一致

## 2. 飞书 CLI

- [x] 2.1 先写失败测试 `tests/unit/test_opensteward_feishu_cli.py`：①`probe` 用假客户端返回 bot 身份并按人类可读格式打印；②`send --to oc_x --text hi` 调到假客户端的发送路径且传对 `receive_id_type`；③`send --to ou_x --text hi --to-type open_id` 传 `open_id`；④`send --text hi` 缺 `--to` → 退出码 2 且提示用法；⑤`send --to oc_x` 同时给 `--text` 与 `--card-file` → 退出码 2；⑥两个都没给 → 退出码 2；⑦**缺凭据**（appId/appSecret 空）→ 退出码 2，文案同时含 `channels.feishu.appId` 与 `channels.feishu.appSecret`，且**没有**调用客户端；⑧`read --chat oc_x --limit 3` 传对参数，默认输出不含裸 JSON；⑨`read --json` 输出可被 `json.loads` 解析且含 `message_id`。验证：九条先红
- [x] 2.2 实现 `src/opensteward/connectors/feishu/cli.py`：argparse 子命令 `probe`/`send`/`read`；凭据检查在解析后立刻执行；纯文本发送直接构造 `CreateMessageRequest`（照抄引擎 `reply_text` 的写法，注释标注"引擎一旦提供 send_text 就改调"）。验证：2.1 转绿
- [x] 2.3 挂到 `opensteward` 入口：`app.py` 的 argparse 增加 `feishu` 子命令并转发剩余参数。验证：`opensteward feishu --help` 列出三个子命令；`opensteward --help` 里能看到 `feishu`

## 3. 声明与文档的一致性断言

- [x] 3.1 先写失败测试 `tests/integration/test_connector_docs.py`：①每个非空 `cli` 的首个词在本进程可解析（`opensteward` → 子命令 `feishu` 存在；`mico` → 该二进制存在或在文档里被标为可选）；②`mico` 的 `CONNECTOR.md` 提到的每个子命令都在 `mico --help` 输出里（`mico` 不在 PATH 时 skip）；③`gmail` 的文档含"未实现"且 `cli` 为空。验证：三条先红
- [x] 3.2 按 3.1 修正三份 `CONNECTOR.md` 与 `connector.yaml` 直到转绿（预期需重写 mico 文档、补 feishu 用法、gmail 补"如何确认未实现"）。验证：3.1 转绿

## 4. 真机验证

- [x] 4.1 飞书**缺凭据路径**真跑：`opensteward feishu probe` 与 `opensteward feishu send --to oc_x --text hi`，贴退出码与完整输出到 `/tmp/opensteward-connectors/`。验证：退出码 2、文案点名两个配置键、没有任何网络请求
- [x] 4.2 mico 真实调用：`mico auth status`、`mico wiki --help`、一次只读查询（如 `mico wiki` 列表），贴真实输出。验证：能拿到真实返回而不是"命令不存在"
- [x] 4.3 真服务里问"飞书能发消息吗""mico 能做什么"，核对回答与 `connector_search` 的 `cli`/`status` 一致。验证：贴对话留证
- [x] 4.4 **飞书真机收发待 owner 提供 appId/appSecret**：报告里给出逐条命令（`probe` → `send` 到自己 → `read` 读回），明确标注"未验证"而不是含糊带过

## 5. 报告与归档

- [x] 5.1 `docs/reports/2026-12-06-p1-connectors.md`：事实基线 G1–G9、证据分层（单测/真机/待 owner）、缺陷清单、复现命令
- [x] 5.2 `AGENTS.md` 补连接器小节：新增连接器只需加目录 + `cli` 字段，可用性四判据不变；飞书 CLI 与引擎通道的分工
- [x] 5.3 全量回归（与 `/tmp/baseline.txt` 双向差集为空）+ ruff + mypy → `openspec validate p1-connectors --strict` → 归档

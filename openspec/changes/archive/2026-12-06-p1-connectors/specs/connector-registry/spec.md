# Spec Delta

## Purpose

定义模型如何发现"本机有哪个连接器、能不能用、该敲什么命令"。判据是模型读完 `connector_search` 的结果就能拼出**可执行**的调用，而不是只知道一个名字。

## ADDED Requirements

### Requirement: 连接器必须声明可调用入口

每个连接器登记目录 MUST 在 `connector.yaml` 里用 `cli` 字段声明模型应调用的命令前缀；没有可调用入口时 MUST 显式留空，而不是省略字段。

#### Scenario: 有 CLI 的连接器
- **WHEN** `connector.yaml` 声明 `cli: opensteward feishu`
- **THEN** `connector_search` 的结果里该连接器带 `cli: "opensteward feishu"`，模型据此拼出 `opensteward feishu send --to …`

#### Scenario: 没有可调用入口
- **WHEN** `connector.yaml` 的 `cli` 为空（如 `status: planned` 的 gmail）
- **THEN** `connector_search` 返回 `cli: ""`，且 `available` 为假；MUST NOT 给出任何看起来能执行的命令

#### Scenario: 声明与文档不一致
- **WHEN** `cli` 声明的前缀在本进程里解析不到对应子命令（例如文档写 `opensteward lark` 而入口只有 `feishu`）
- **THEN** 存在一条自动化断言使交付被拒；MUST NOT 依赖人工核对

### Requirement: mico 文档必须与真实子命令一致

`src/opensteward/connectors/mico/CONNECTOR.md` 里列出的每个子命令 MUST 在该机 `mico --help` 的真实输出中存在。

#### Scenario: 文档漏了真实子命令
- **WHEN** `mico --help` 列出 26 个命令而文档只写 6 个
- **THEN** 视为文档缺陷：模型会以为"任务与工作项""自动巡览"这些能力不存在

#### Scenario: 本机没有 mico
- **WHEN** `mico` 不在 PATH
- **THEN** 该一致性断言跳过（不得因缺少可选二进制导致交付失败），由 `connector_search` 报告不可用

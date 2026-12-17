# connector-registry Specification

## Purpose

定义连接器如何被登记、如何判定可用、以及模型如何发现它们。连接器是"替用户办事"的入口：一个 CLI 加一份操作说明，模型读完说明后经 `bash` 调用。判据是模型能不能查到某个连接器现在到底能不能用、不能用是为什么——而不是列表里有一行名字。

## Requirements

### Requirement: 连接器以目录登记，且用户可自行新增

系统 MUST 以目录形式登记连接器：产品自带的在包内 `connectors/<id>/`，用户自建的放在数据根下 `connectors/<id>/`。每个目录 MUST 含 `CONNECTOR.md`（中文操作说明）与 `connector.yaml`（`id`、`title`、`description`、`status`、`bins`、`env`、能力清单）。登记 MUST 只依赖文件系统。同名时用户目录覆盖包内目录。

#### Scenario: 新增连接器只需要加目录

- **WHEN** 在数据根下的 `connectors/` 新增一个目录并写好两份文件
- **THEN** 下一次调用即可查到它，无需改代码、无需改包内文件

#### Scenario: 用户目录覆盖包内同名

- **WHEN** 数据根与包内存在同一个 `id`
- **THEN** 结果取用户目录那份，并在结果里标明来源；MUST NOT 出现两条同 id 结果

#### Scenario: 登记格式不完整时明确失败

- **WHEN** `connector.yaml` 缺少 `id`，或 `id` 与目录名不一致
- **THEN** 该连接器不出现在结果里，日志指出具体目录与原因；MUST NOT 静默跳过

#### Scenario: 状态值非法

- **WHEN** `status` 缺失，或取值不在 `active` / `planned` 之内（例如拼成 `activee`）
- **THEN** 该连接器不出现在结果里，日志指出目录与非法值；MUST NOT 静默当成"未实现"或"可用"

### Requirement: 可用性由状态、可执行文件、必填环境变量与必填配置项共同判定

系统 MUST 依据 `connector.yaml` 的 `status`、`bins`、`env`、`required_config` 判定可用性：`status` 不是 `active`、任一 `bin` 不可执行、任一 `env` 未设置（空字符串视为未设置）、或任一 `required_config` 指向的配置项为空，即为不可用。判定 MUST 在每次调用时基于当时的真实环境与配置，不使用启动时的缓存结论。

`required_config` 是为"没有独立可执行文件、靠产品内置通道工作"的连接器准备的（飞书即此类）：它的可用性取决于有没有配 appId，而不是有没有装某个二进制。缺配置就 MUST 判不可用，MUST NOT 因为没有 `bins` 而假装可用。

#### Scenario: 可执行文件缺失

- **WHEN** 连接器声明的 `bin` 不可执行
- **THEN** 该连接器可用性为否，原因写明缺哪个可执行文件

#### Scenario: 可执行文件写成绝对路径

- **WHEN** `bins` 里某一项是绝对路径
- **THEN** 判定为"该文件存在且可执行"，不要求它在 PATH 目录里

#### Scenario: 环境变量缺失或为空

- **WHEN** 连接器声明的 `env` 未设置，或设置了但值为空字符串
- **THEN** 该连接器可用性为否，原因写明缺哪个变量

#### Scenario: 靠产品配置工作的连接器

- **WHEN** 连接器声明了 `required_config` 而对应配置项为空
- **THEN** 可用性为否，原因写明 `missing-config:<配置路径>`

#### Scenario: 尚未实现的连接器不被描述成可用

- **WHEN** 连接器的 `status` 为 `planned`（例如尚未接入的服务）
- **THEN** 可用性为否，原因写明"尚未实现"；MUST NOT 因为它的 `bins`/`env` 为空而判为可用

#### Scenario: 环境变化后结论跟着变

- **WHEN** 上次查询时某个 `bin` 不可执行，本次查询前它已被安装到 PATH
- **THEN** 本次查询报告它可用

### Requirement: connector_search 返回可用性与下一步

系统 MUST 提供 `connector_search(query?)` 工具：无参数时列出全部已登记连接器，有参数时按 `id` / 标题 / 描述 / 能力关键词过滤。每条结果 MUST 含 id、标题、一句话说明、状态、来源（包内/用户）、是否可用、不可用原因、操作说明的绝对路径。

#### Scenario: 列出全部

- **WHEN** 不带参数调用
- **THEN** 返回全部已登记连接器，可用与不可用都在，不可用的带原因

#### Scenario: 按关键词过滤

- **WHEN** 用某个连接器标题里的词调用
- **THEN** 结果含该连接器

#### Scenario: 来源可审计

- **WHEN** 结果里给出某连接器
- **THEN** 结果标明它来自包内还是用户目录

#### Scenario: 文档路径可直接读

- **WHEN** 结果里给出某连接器的文档路径
- **THEN** 该路径指向真实存在的文件，模型可以直接读取

#### Scenario: 没有任何连接器

- **WHEN** 登记目录为空
- **THEN** 返回明确的空结果并说明如何新增，MUST NOT 伪造条目

### Requirement: 不可用的连接器不被描述成可用

系统 MUST 在结果中把不可用状态与原因写在同一层，MUST NOT 只在说明文字深处提及，也 MUST NOT 用"可能可用"这类含糊措辞。

#### Scenario: 声明与判定冲突

- **WHEN** 连接器文档自称支持某能力，但其可执行文件不存在
- **THEN** 结果同时给出"登记的能力"与"当前不可用 + 缺什么"，由模型自己决定怎么办

### Requirement: 能力清单供模型判断是否够用

系统 MUST 在 `connector.yaml` 里记录能力清单，并在 `connector_search` 结果中带出，使模型在调用前能判断该连接器是否覆盖用户的需求。

能力项 MUST 能标明它依赖哪一层可用性——整机可用（装了 CLI、有凭据），还是需要产品通道开启（入站接收这类）。
只有整机可用、但通道未开的连接器，MUST 把相关能力标为**当前不可用并说明原因**，MUST NOT 让整条连接器看起来可用而相关能力实际收不到东西。

#### Scenario: 能力不足以完成请求

- **WHEN** 用户请求超出某连接器登记的能力
- **THEN** 模型能从未匹配的能力项看出来，而不是调用后才发现

#### Scenario: 凭据齐但通道没开

- **WHEN** 连接器填了凭据，但产品侧的入站开关是关的
- **THEN** 主动调用类能力报告可用，入站接收类能力报告不可用并写明是哪个开关没开；
  MUST NOT 让这两种能力都显示成可用

#### Scenario: 能力与配置缺口的对应

- **WHEN** 某条能力依赖的必填配置缺失
- **THEN** 结果里该能力的不可用原因 MUST 指向缺的那个配置项，而不是一句笼统的"不可用"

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

### Requirement: 配置项必须可自描述

`connector.yaml` MUST 能用 `config:` 段声明可配置项的形状（路径、类型、标签、说明、
是否属于密钥），使界面能据此渲染表单，MUST NOT 需要在代码里为每个连接器写死字段。

声明 MUST NOT 承诺界面没有实现的能力（例如类型取值超出已知集合时 MUST 被拒绝，而不是当成文本框兜底）。

#### Scenario: 新连接器自带表单

- **WHEN** 用户目录里新增一个带 `config:` 段声明的连接器
- **THEN** 设置界面能渲染出它的表单，无需改前端代码

#### Scenario: 类型非法

- **WHEN** `config:` 里某一项的 `kind` 不在支持集合内
- **THEN** 该连接器登记被判为有问题并给出原因；MUST NOT 静默退化成文本框

#### Scenario: 密钥项

- **WHEN** 某一项声明为密钥
- **THEN** 界面以掩码呈现，接口只回答"是否已设置"；MUST NOT 回显内容

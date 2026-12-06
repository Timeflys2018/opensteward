# proactive-memory Specification

## Purpose

定义产品如何在不被要求的情况下积累"关于用户的事实"，以及这种主动行为必须守住的边界：只从用户说过的话里取、宁少勿滥、可追溯到来源、可被一键关掉与撤销。

## Requirements

### Requirement: 只从用户陈述中抽取事实

系统 MUST 只依据会话中**用户角色**的消息文本抽取关于用户的稳定事实，MUST NOT 依据助手输出、工具结果或自身推测形成记忆。

#### Scenario: 用户随口提到的事实
- **WHEN** 用户在某次对话里说"我住杭州，周三下午固定开会"，且从未要求"记住"
- **THEN** 系统在后台把这些记为事实，并标明来源会话

#### Scenario: 助手说的话不进记忆
- **WHEN** 助理解释或推测了用户的情况，用户没有确认
- **THEN** 该内容 MUST NOT 成为记忆条目

### Requirement: 抽取必须可增量且不重复

系统 MUST 记录每个会话的抽取水位，只处理新消息；MUST 对近似重复的事实跳过。

#### Scenario: 同一会话跑两轮
- **WHEN** 同一会话连续抽取两轮且中间没有新消息
- **THEN** 记忆条目数 MUST 不增加

#### Scenario: 近似重复表述
- **WHEN** 新抽取出的事实与既有条目高度相似
- **THEN** 系统 MUST 跳过而不是新增一条同义记忆

### Requirement: 主动记忆必须可关闭

系统 MUST 提供开关；关闭后 MUST NOT 调用任何模型做抽取。

#### Scenario: 关闭后零调用
- **WHEN** 配置把主动记忆关闭
- **THEN** 系统 MUST NOT 发起抽取请求，记忆库 MUST 零新增；日志 MUST NOT 出现抽取调用

### Requirement: 记忆必须可追溯与可撤销

每条自动形成的记忆 MUST 记录来源会话；用户要求删除时 MUST 能被删除。

#### Scenario: 说出来源
- **WHEN** 用户问"你为什么记得我住杭州"
- **THEN** 系统能指出来源会话

#### Scenario: 用户要求别记
- **WHEN** 用户说"别记我住哪"
- **THEN** 该事实 MUST 被删除，之后的对话 MUST NOT 再据此作答

### Requirement: 没有新事实时不得虚构

系统 MUST 在抽取不到新事实时写入空集，MUST NOT 为凑数编造条目。

#### Scenario: 寒暄式对话
- **WHEN** 一段对话只有寒暄或一次性指令
- **THEN** 抽取结果为空，记忆库 MUST 零新增

### Requirement: 抽取不得阻塞对话

系统 MUST 在后台完成抽取，MUST NOT 让主对话等待抽取结果。

#### Scenario: 抽取期间用户继续提问
- **WHEN** 后台正在抽取而上一个会话的用户继续发消息
- **THEN** 对话 MUST 正常响应，不因抽取而延迟或失败

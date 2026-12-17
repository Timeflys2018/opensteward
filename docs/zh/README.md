# Zeyi 文档（中文）

> 产品是 OpenSteward；仓库里的引擎包名 `zeyi` 保持不变（上游历史合并而来）。本目录是引擎文档。

## 上手与运维

- [configuration.md](./configuration.md) — 配置参考（按场景组织 + 完整字段表）
- [deployment.md](./deployment.md) — 部署指南（本地 dev / 单实例 / 多实例 / Docker Compose）
- [permissions.md](./permissions.md) — 权限分级（read-only / approval / yolo）+ 工具审批流程
- [mcp.md](./mcp.md) — MCP 服务器（Anthropic Model Context Protocol 集成）

## 架构与设计

- [architecture-decisions.md](./architecture-decisions.md) — 关键架构决策（D1-D26）
- [session-design.md](./session-design.md) — 会话系统设计：SessionKey/SessionId 分离、命令系统、空闲重置
- [context-engine.md](./context-engine.md) — Context Engine 设计
- [builtin-tools.md](./builtin-tools.md) — 11 个内置工具(Tier 2 web_fetch / grep / glob)、tool_class 分类、进程内沙箱旁路约定
- [skill-hub-compatibility.md](./skill-hub-compatibility.md) — ClawHub 集成 + 7 层跨生态发现(含 `.claude/skills/`)
- [gpt-image-2-infographic-guide.md](./gpt-image-2-infographic-guide.md) — 用 gpt-image-2 一次画 infographic 的实战指南(5 段式 prompt + 文字渲染纪律 + Zeyi 主图 prompt 解剖)

## 参考与对比

- [openclaw-analysis.md](./openclaw-analysis.md) — OpenClaw 内部分析
- [typescript-vs-python.md](./typescript-vs-python.md) — 语言权衡

## 路线图

- [roadmap.md](./roadmap.md) — 开发路线图、分阶段计划、风险登记

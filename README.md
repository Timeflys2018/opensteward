# OpenSteward

Muse 的开源复刻版，面向中国用户使用：一个会长期记住你、能定时替你盯事、能替你上网办事的个人助理。

项目处于初始阶段。开发约定见 [AGENTS.md](AGENTS.md)。

## 当前状态

P0 阶段：合并引擎、打通产品层注入、统一 token 计量、建立记忆作用域与数据根、首次启动安全。
变更的完整规格见 [`openspec/specs/`](openspec/specs/)，P0 的提案、设计与任务见 [`openspec/changes/archive/`](openspec/changes/archive/)，设计决策见 [`docs/superpowers/specs/`](docs/superpowers/specs/)。

## 安装

**前端必须先构建，再安装 Python 包。** `pyproject.toml` 用 force-include 把 `web/dist` 打进包里，而 `web/dist` 是构建产物、不入库——跳过这一步安装会直接失败。

```bash
# 1. 构建前端（需要 Node/npm；产出 web/dist）
cd web && npm ci && npm run build && cd ..

# 2. 安装（含 dev 依赖：pytest / ruff / mypy 都在 dev extra 里）
python -m venv .venv
.venv/bin/pip install -e ".[all,dev]"

# 3. 启动
.venv/bin/opensteward serve      # 生产形态：装载一次配置、不开自动重载
.venv/bin/opensteward dev        # 开发形态：导入字符串工厂 + 自动重载
```

首次启动会在数据根（默认 `~/.opensteward`）创建最小配置、生成 JWT 密钥与一个临时管理员口令（权限 0600），并把账号口令在终端打印一次；服务只监听 `127.0.0.1`。打开页面后会直接进入「创建管理员账号」，自己设用户名和密码。也可以不用浏览器：

```bash
.venv/bin/opensteward credentials set --user alice   # 交互输入密码（至少 8 位）
.venv/bin/opensteward credentials show                # 查看当前账号与来源（不显示密码）
```

无人值守（如容器）可在**首次启动前**用环境变量 `OPENSTEWARD_ADMIN_USER` / `OPENSTEWARD_ADMIN_PASSWORD` 指定账号；凭据文件已存在时这两个变量不生效。用 `$OPENSTEWARD_CONFIG` 可指定配置文件路径。

完成首次设置之前不要把服务暴露到公网：账号尚未由人设置时，设置接口对任何能访问到页面的人开放（默认只监听 `127.0.0.1` 就是为此）。

## 仓库结构

```
src/zeyi/        引擎（带完整上游历史合并而来，包名保持不变）
src/opensteward/    产品层：配置装载、注入面、人格、记忆工具
web/             前端（React SPA）
openspec/        变更提案与规格
docs/            设计文档、事实审计、审查记录
```

上游引擎的详细架构文档在 [`docs/zh/`](docs/zh/) 与 [`docs/en/`](docs/en/)（随合并带入）。

## 与上游的关系

引擎来自 [zeyi](https://github.com/Timeflys2018/zeyi)，以 `upstream` remote 跟踪，带完整 git 历史并入本仓。同步方式见 `AGENTS.md`。

## 许可证

[MIT](./LICENSE)

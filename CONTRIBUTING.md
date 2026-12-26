# 贡献指南

欢迎提 issue 与 PR。仓库以 [AGENTS.md](AGENTS.md) 为工程约定的唯一出处——里面的
「引擎改动登记表」「技能导出」「定时任务」「设置与连接器配置」「模型密钥」等小节
说明了很多**踩过的坑**，改对应模块前请先读。

## 本地开发

```bash
# 1. 前端先构建（web/dist 不入库，但 pyproject 安装时要打进包里）
cd web && npm ci && npm run build && cd ..

# 2. Python 侧（含 dev 依赖：pytest / ruff / mypy）
python -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 3. 测试（不含需要真实 LLM 的 e2e）
.venv/bin/python -m pytest tests/unit tests/integration -m "not e2e" -q

# 4. 检查
.venv/bin/ruff check src/opensteward
.venv/bin/mypy src/opensteward
```

## 提交前自查

- 改动产品层（`src/opensteward`、`web/`）的，`pytest`、`ruff check src/opensteward`、
  `mypy src/opensteward`、`npm run build` 都要通过。
- 测试不能依赖本机状态（`~/.agents/skills`、`~/.opensteward`、网络）。发现了顺代修。
- 改了引擎（`src/zeyi`）的，在 `AGENTS.md` 的引擎改动登记表补一行 E 编号。
- 密钥一律不进版本库、不进日志、不进接口响应；测试用假字符串。

## Git 身份

本仓库只接受 `Timeflys2018` 账号的提交（`.githooks/` 的 pre-commit / pre-push 会校验）。
新克隆后执行：

```sh
git config user.name "Timeflys2018"
git config user.email "42441638+Timeflys2018@users.noreply.github.com"
git config user.useConfigOnly true
git config core.hooksPath .githooks
```

## 开源协议

贡献的代码按 [MIT](LICENSE) 授权。

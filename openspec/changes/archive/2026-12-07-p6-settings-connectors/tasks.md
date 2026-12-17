# Tasks

## 1. 配置读写

- [ ] 1.1 `src/opensteward/config_write.py`：`read_raw()` / `write_config(patch)`，
      原子写（同目录 tmp + `os.replace`）、保留未知键、写前 `Settings.model_validate`。
- [ ] 1.2 `write_secret(name, value)` / `secret_path(name)` / `secret_is_set(ref)`：
      落 `~/.opensteward/secrets/`，权限 0600；`secret_is_set` 按 `{file:}` / `{env:}` 引用解析判定。
- [ ] 1.3 单测：保留未知键、非法值被拒且文件不变、0600、`{file:}` 引用能解回原值。

## 2. 连接器声明

- [ ] 2.1 `registry.py`：解析 `config:` 段（`path`/`kind`/`label`/`help`）；
      `kind` 不在支持集合内 → 记 `ConnectorProblem`，MUST NOT 退化。
- [ ] 2.2 `registry.py`：`capabilities` 支持 `{name, requires}` 结构；`describe()` 逐条判定并给出原因。
- [ ] 2.3 `feishu/connector.yaml`：拆能力（发送 / 入站接收），入站声明 `requires: [channels.feishu.enabled]`；
      补 `config:` 段。
- [ ] 2.4 `connector_search.py`：配置来源改为可调用对象，每次取当前值（不持有启动快照）。
- [ ] 2.5 单测：凭据齐+开关关 → 发送可用/接收不可用；非法 `kind` 被记为问题；工具看到新值。

## 3. 接口

- [ ] 3.1 `src/opensteward/status/settings_routes.py`：`GET /api/settings/connectors`（含每项配置与"是否已设置"）、
      `POST /api/settings/connectors/{id}`（写回 + 重探测 + 返回真实结论）。
- [ ] 3.2 挂到 `_assemble()` 的路由表（必须在 SPA 挂载之前，复用 P5 的重排逻辑）。
- [ ] 3.3 单测：401、未知连接器 404、写后返回与 `probe()` 一致、响应不含密钥内容。

## 4. 前端

- [ ] 4.1 `web/src/hooks/useSettings.ts`：拉取、保存、错误态。
- [ ] 4.2 `web/src/components/SettingsDialog.tsx`：四个分栏（连接器 / 外观 / 权限档 / 关于）。
- [ ] 4.3 连接器分栏：列表带可用性与原因；展开表单由 `config:` 驱动；密钥掩码；
      保存后展示探测结论（不是"保存成功"）。
- [ ] 4.4 左栏底部菜单入口；`Esc` 关闭、焦点归还（与 P5 面板同一套纪律）。
- [ ] 4.5 外观复用既有主题 store；权限档复用既有 permission store。

## 5. 验证

- [ ] 5.1 `pytest tests/unit tests/integration -m "not e2e"` 与基线双向差集为空。
- [ ] 5.2 `mypy src/opensteward` 干净、`ruff check` 逐文件干净、`npx tsc --noEmit` 与 `npm run build` 通过。
- [ ] 5.3 真机 CDP：界面填 appId/appSecret → 显示可用；删密钥 → 显示缺什么；
      `secrets/<id>-<字段>` 权限 0600；`connector_search` 结果跟着变。
- [ ] 5.4 4-slot 审查最后一轮 0 🔴；archive + 报告。

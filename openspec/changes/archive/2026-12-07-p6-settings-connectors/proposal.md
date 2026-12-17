# Proposal

## Why

P1 把连接器登记做成了"一个 CLI + 一份 CONNECTOR.md"，但**用户没有任何办法去配置它**。
今天要接飞书，只能用编辑器改 `~/.opensteward/opensteward.json` 里的三行 JSON。

三个具体缺口：

1. **没有设置界面。** 前端只有 Login 与 Chat 两个页面。`/api/settings` 只读，且只回三个字段
   （默认权限档、审批超时、需审批工具），没有任何写接口。
2. **密钥只能明文躺进配置文件。** `opensteward.json` 是一份会被复制的文件：贴进 issue、
   发给同事、丢进备份。把 `appSecret` 写在里面，泄露是时间问题不是概率问题。
   而我们在 `credentials/web.json` 上已经做对了（0600 + `repr=False`），连接器凭据却还没跟进。
3. **飞书的能力声明与判定不一致。** `connector.yaml` 声称"读群消息""审批卡片"——这两件都是
   **入站**能力，需要 `channels.feishu.enabled: true` 才会启动通道。但 `required_config`
   只列了 `appId` 与 `appSecret`，`probe()` 也只按这两项判定。结果是：填了凭据、没开开关，
   连接器显示**可用**，而飞书实际收不到任何消息。

## What Changes

- **新增 Settings 对话框**：入口在左栏底部菜单。首版只做四件事——连接器、外观（复用已有主题）、
  权限档（复用已有 store）、关于。不做我们没有对应能力的那些分栏。
- **配置写回**：新增 `~/.opensteward/opensteward.json` 的原子写回。写回必须保留未知键
  （用户手写的其他配置不能被吞掉）、写前用现有 `Settings.model_validate` 校验、
  写后**重跑探测**并把真实结果告诉用户——不是"保存成功"，而是"现在可用"或"还缺什么"。
- **密钥独立存放**：新增 `~/.opensteward/secrets/<连接器id>-<字段>`（0600），连接器密钥只写这里；
  配置文件里只留 `{file:...}` 引用。接口永不回显密钥，只回"是否已设置"。
- **连接器声明可自描述**：`connector.yaml` 增加 `config:` 段（`path` / `kind` / `label` /
  `help`），前端据此渲染表单，而不是把字段写死在代码里。
  加一个新连接器只需要写一个目录。
- **修掉飞书的能力分级**：把"主动发送"与"入站接收"拆成两条能力，分别判可用——
  凭据齐但开关没开时，主动发送可用、入站接收不可用，界面如实说明。
- **让写回真正生效**：`connector_search` 目前持有注册时的静态配置快照，改完配置它看不到。
  改成取当前值，否则"保存后立刻可用"是假的。

## Impact

- 受影响规格：新增 `settings`；修改 `connector-registry`（能力分级、可自描述声明）。
- 新增代码：`src/opensteward/config_write.py`（原子写回 + 密钥存储）、
  `src/opensteward/status/settings_routes.py`（读写接口）、`web/src/components/SettingsDialog.tsx`。
- 改动代码：`src/opensteward/connectors/registry.py`（`config:` 解析、能力分级）、
  `src/opensteward/tools/connector_search.py`（取实时配置）、
  `src/opensteward/connectors/feishu/connector.yaml`（拆分能力 + `config:` 段）、
  `web/src/pages/Chat.tsx`（菜单入口）。
- **引擎改动：无。**
- 不做的：账号体系、多用户、订阅与用量、机密 VM、设备配对——我们没有对应能力，
  照抄 Muse 的十个分栏只会得到九个空壳。

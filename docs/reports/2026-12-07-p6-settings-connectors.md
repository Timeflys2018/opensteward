# P6：设置与连接器配置

**日期**：2026-12-07　**提交**：`15f895c`　**变更**：`openspec/changes/p6-settings-connectors/`

## 一句话

P1 交付的连接器只能手改 `~/.opensteward/opensteward.json` 才能用——那是运维形态。P6 把它变成
能填的表单，并且**保存后告诉你"现在能不能用"，而不是"保存成功"**。

## 为什么"保存成功"是个陷阱

配置保存成功、连接器仍然不可用，是这个功能最容易给出的假成功。三种情形都会：

1. 凭据填了，但密钥引用指向的文件不存在（用户删了或权限变了）。
2. 凭据齐了，但产品侧的入站开关没开——**这时候飞书收不到任何消息，审批卡片也等不到回应**。
3. 改了配置，但工具还抱着启动时的旧快照。

前两条靠"按引用真实解析 + 逐条能力判定"解决；第三条是本次修的一个真缺陷。

## 修掉的三个真实缺陷

### D1　`connector_search` 抱着启动快照（真机可复现）

`app.py` 原本在注册工具时算好一份扁平配置传给 `ConnectorSearchTool.__init__`，而后者
`dict()` 复制成 `self._config`。于是界面里改完、保存、显示"可用"，模型调工具时仍报
`missing-config`。这是最坏的一种不一致：**用户以为接上了，实际没接上**。

改为传可调用对象，每次取当前值。RED 证据：把实现退回快照语义后
`TestRealtimeConfig::test_callable_config_is_resolved_per_call` 报
`assert False is True`。

### D2　飞书的能力分级自相矛盾

`connector.yaml` 的 `capabilities` 声称能"收发飞书消息"，但 `required_config` 只列
`appId`/`appSecret`，而 `FeishuSettings.enabled` 默认 `false`。填了凭据没开开关时，
连接器显示可用，入站一条消息也收不到。

改法不是把 `enabled` 塞进 `required_config`（那会把**确实可用**的主动发送一起判死），
而是让能力项自己声明依赖：

```yaml
capabilities:
  - name: 发送消息（单聊与群聊）
  - name: 接收用户消息（入站）
    requires:
      - channels.feishu.enabled
```

真机结果：填凭据后连接器 `available=true`，而「审批卡片」「接收用户消息（入站）」
两条如实报告 `missing-config:channels.feishu.enabled`；开开关后五条能力全部可用。

### D3　`{file:}` 引用只有"判定层"解析，引擎拿到的是引用串（复验抓到的）

这是本次最坏的一个假绿，也是复验第二轮才发现的：保存密钥后配置里是
`{file:...}`，而**只有连接器判定那一层**（`connector_config.flat_config`）会解析它。
引擎与 `opensteward feishu` 直接把字面引用串当 app secret 去换令牌。

后果正是本变更立项要消灭的那一类：界面与 `connector_search` 都说"可用"，实际一条
消息也发不出去。修法给装载路径补一层解析（`_resolve_channel_secrets`），**解析失败
置空而不是抛**——抛就复活了 E14 那个"填错凭据连设置界面都打不开"。

真机验证：配置里写 `{file:/…/feishu-appSecret}`，
`load_with_skills(...).channels.feishu.app_secret` 拿到 `'REAL-SECRET-ABC'`；
文件不存在时得到 `''` 且有 warning，不抛。

### D4　填错凭据会让整个应用起不来（引擎 E14）

真机踩到的：在界面里填了假 appId/appSecret 并开启入站，重启后引擎向飞书换令牌失败
`ObtainAccessTokenException`，**整个应用启动失败**。用户于是打不开设置界面，也就无法
把凭据改回去——只能手改配置文件才能救回来。这个缺陷把 P6 的意义整个废掉。

引擎改动（登记为 **E14**）：`start()` 里 `probe_bot_identity()` 失败时记 `disconnected`
并 return，不再向上抛。同时修了日志：原先无条件打印 `Feishu channel started`，与
`disconnected` 自相矛盾。现在按真实状态写：

```
WARNING:zeyi.app:Feishu channel 未能连接（状态：disconnected），应用继续启动
INFO:     Application startup complete.
```

## 密钥与主配置分家

`opensteward.json` 是会被复制、会被贴进 issue 的文件。`appSecret` 落
`~/.opensteward/secrets/<连接器id>-<字段名>`（0600），主配置只留 `{file:...}` 引用。

两条实施细节：

- **一个密钥一个文件**。共用一份 JSON 的话，任一密钥写回都要重写全部，中途失败就把
  别人的密钥一起带走了。
- **接口只回 `is_set`，不回内容**。判定必须按引用解出来看，不能看那串 `{file:...}` 是否
  非空——那串永远非空，会给出假阳性（用户删了密钥文件仍显示"已设置"）。

原子写从 `credentials.py` 里那份已验证的实现抽成 `atomicfile.py` 共用：同目录 tmp →
fsync → chmod → `os.replace`。三处各自实现的话，迟早有一份漏掉 fsync 或漏掉清理。

## 4-slot 对抗审查抓到的

审查（架构/对抗一轮）报了 1 个 🔴、2 个 🟡，全部修掉并有测试锁定：

| 级别 | 问题 | 影响 |
|---|---|---|
| 🔴 | `execute()` 仍按字符串拼接结构化 `capabilities` | **这个工具每次调用必抛 TypeError**，模型拿不到任何连接器信息 |
| 🟡 | 密钥名未校验 `/`、`..` | 一份自定义 `connector.yaml` 能往数据根外写文件 |
| 🟡 | `validate_engine` 剥掉 `providers_from_opencode` 就丢 | 校验通过、下次启动必炸的配置能被保存 |
| 🟡（复验中追加） | `validate_engine` 浅拷贝会改掉调用方的 dict | 校验函数有副作用，"先校验再写"变成"校验时就丢了配置" |

🔴 那条尤其值得记：`list_connectors()` 的测试全绿，因为泄漏出在**格式化代码**里，
而既有测试只断言字段名集合（`set(row) == FIELDS`），不看值的类型，也没有任何测试
走真实 `execute()`。补的测试断言输出里出现能力名、**不出现 `{`**（结构化能力不能被
原样序列化给模型）、以及入站能力缺开关时原因里带配置路径。

## 真机证据

隔离数据根（`/tmp/p6-verify`，端口 8010），真实登录、真实接口、真实 CDP：

- 读：3 个连接器；飞书 `available=false` / `missing-config:channels.feishu.appId`；
  字段按 `connector.yaml` 的 `config:` 段渲染（text / secret / bool）。
- 写：填凭据 → 连接器 `available=true`；`appSecret` 字段 `value=null, is_set=true`
  （不回显）；主配置里 `grep` 搜不到密钥明文；`secrets/feishu-appSecret` 权限 `0600`。
- 分级：开关关 → 「审批卡片」「接收用户消息（入站）」不可用并指出缺哪个开关；
  开 → 五条全部可用。
- 守门：未声明路径 `400`（且被拒的写入不半落地）、未知连接器 `404`、无令牌 `401`。
- 坏凭据：应用仍启动、首页 `200`、设置接口 `200`（能改回来）。
- 界面：四栏（连接器/外观/权限档/关于）、卡片展开箭头、状态徽标用「实心点 vs 空心圈」
  区分而不是只靠颜色、Gmail 显示中文「原因：尚未实现」而不是内部字段 `status:planned`；
  深色与 390px 均无横向溢出；焦点环经**真实 Tab 键**验证 `:focus-visible` 生效
  （`outline: solid 2px`）——全站此前没有任何 focus-visible 规则，Tab 走一圈看不出停在哪。

## 视觉缺陷处置

首轮截图审查报 10 项，逐条处置：

| 问题 | 处置 |
|---|---|
| 状态只靠颜色区分 | 徽标加边框 + 实心点/空心圈 |
| 禁用按钮白字压浅蓝 ≈1.9:1 | 改描边按钮（前景/背景都走 token） |
| 内部字段 `status:planned` 泄漏进文案 | `describeReason()` 映射成中文；未映射的 `missing-config:x` → `缺少配置：x` |
| 密钥说明重复三遍 | 只保留占位符「已设置（留空不改）」+ 一行说明 |
| 卡片无展开指示 | 加 chevron，展开时旋转 90° |
| 分栏选中态弱 | 加底部指示条 + `aria-selected` |
| 移动端描述截断 | 展开后不截断（`truncate` 仅在折叠时） |
| 原因与描述挤一行、`\|` 是拼接残留 | 原因独立成行 |
| `同上。` 指代断裂 | 改成「与应用 ID 在同一页面」 |
| 无焦点环（全站） | `index.css` 加全局 `:focus-visible` |

## 验证

```
pytest tests/unit tests/integration -m "not e2e"
  → 10 failed / 3779 passed / 34 skipped
  → 与基线双向差集为空（10 条既有失败：6 条缺 python-docx、4 条读宿主 ~/.agents/skills）

mypy src/opensteward          → 45 文件 0 error
ruff check <改动文件>       → 干净（src/zeyi/app.py 余下的 E402/I001 纯净检出同样存在，属既有）
openspec validate --all --strict → 17 passed / 0 failed
npx tsc --noEmit && npm run build → 通过
```

## 不做的事

| 不做 | 理由 |
|---|---|
| 热重载整个 `Settings` | 引擎启动时读一次；重建会连带重新校验模型密钥，改飞书配置却因为没 export 模型密钥而失败是荒谬的。界面上说清"重启后对引擎整体生效，连接器判定已更新" |
| 配置历史/回滚 | 一份几行的文件，用户手改比我们做 UI 快 |
| 密钥加密存储 | 本机单用户；0600 是这一层的正确强度，加密只会带来"密钥放哪"的递归问题 |
| 订阅/设备配对/机密 VM/钱包分栏 | 没有对应能力。放一个点进去什么也不能做的控件，比没有入口更糟 |
| 连接器 OAuth 流程 | 飞书用 appId/appSecret；OAuth 是另一件事 |

## 已知边界

- **飞书真机收发未验证**（本机无真实 appId/appSecret）。可用性判定与能力分级已用真实
  接口验证到"缺什么"，但"填对之后真能收发"需要真实凭据。复验命令：
  ```bash
  opensteward feishu probe      # 应输出 bot 身份
  opensteward feishu send --to <open_id> --text hello
  ```
- ~~`opensteward feishu probe` 在无模型密钥的 shell 里会崩~~ **已修**：`feishu` 子命令改用
  新增的 `load_channels()`，跳过供应商密钥解析。它本来就不需要模型，之前却因为配置里
  写着 `{env:MIFY_GATEWAY_KEY}` 而该变量没 export，直接抛 `ConfigError`。
  现在同样的环境给出的是可操作的提示：

  ```
  飞书未配置：请在配置文件的 channels.feishu.appId 与 channels.feishu.appSecret
  填入飞书开放平台的应用凭据（缺一不可）。
  ```

  普通装载仍会在这种配置上报错——放松的只能是"不需要模型"的那条路径。
- 连接器配置写回后，引擎整体仍要重启才生效（`Settings` 启动时读一次）。当前只在界面上
  说清这一点，没做热重载。

# 飞书

## 先确认连接

飞书没有第三方 CLI，用的是本产品自带的命令：

```bash
opensteward feishu probe     # 打印机器人身份（open_id）；失败会说明原因
```

可用性取决于配置里有没有 `channels.feishu.appId` 与 `channels.feishu.appSecret`。
缺任何一个，`probe`/`send`/`read` 都会以退出码 2 失败并点名缺哪个键——**此时不要假装
能发消息**，把缺的配置告诉用户即可。

## 能做什么

### 主动发消息（这是技能里最常用的一步）

```bash
opensteward feishu send --to oc_xxxxxxxx --text "今晚 8 点开会"
opensteward feishu send --to ou_xxxxxxxx --to-type open_id --text "已办完"
opensteward feishu send --to oc_xxxxxxxx --card-file /tmp/card.json
```

- `--to-type` 默认 `chat_id`（群聊，形如 `oc_…`）；发给个人用 `open_id`（形如 `ou_…`）。
- `--text` 与 `--card-file` 互斥，必须给一个。
- 成功会打印 `message_id`，失败会把飞书返回的 `code`/`msg` 原样带出来（比如权限不足）。

### 读群最近消息

```bash
opensteward feishu read --chat oc_xxxxxxxx --limit 10
opensteward feishu read --chat oc_xxxxxxxx --json    # 要 message_id 等字段时
```

默认是"一行一条"的人话格式。**不要把 `--json` 的整段输出抄给用户**，挑关键内容说。

### 离线推送与审批卡片

这是本产品唯一"关掉网页也能收到"的通道：后台任务的结果与需要授权的动作，都能经这里
推到手机上。审批卡片的交互由飞书通道自身处理，不需要你手动拼。

## 不能做什么

- 不代用户登录飞书开放平台，不管理应用凭据（缺凭据就如实说明）。
- 不解析飞书文档正文（那是另一类连接器的事）。

## 注意

- **消息发出不可撤回**。发之前把"发给谁、发什么、是不是群发"讲清楚。
- 副作用动作会经过 `bash` 的审批层：不要为了绕过审批去拆成多步无关命令。
- 群发前确认收件范围。发错群无法撤回，只能再发一条更正。

# MiCo

## 先确认连接

```bash
mico --help
```

命令不存在即为不可用。资产读取另有 `mico-drive-cli`，两者都在 PATH 才算完整可用。

## 常用子命令

```bash
mico agent      # 与工作台的 agent 交互
mico autopilot  # 自动巡览
mico im         # 即时消息
mico wiki       # 知识库
mico repo       # 仓库
mico issue      # 工单
```

具体参数以 `mico <子命令> --help` 为准——不要凭记忆拼参数。

## 边界

- 写入类子命令（发消息、改工单、写 wiki）属副作用，需要审批。
- 不代用户改凭据。

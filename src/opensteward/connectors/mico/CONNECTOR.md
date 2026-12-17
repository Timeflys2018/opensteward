# MiCo

## 先确认连接

```bash
mico auth status     # 看 server 与 token（打码）；没登录先 mico login
mico --help          # 子命令会随版本变化，永远以这里为准
```

`mico` 不在 PATH 即为不可用（`connector_search` 会这么报）。资产读取另有
`mico-drive-cli`，两者都在才算"完整可用"。

## 能做什么

按 `mico --help` 的真实分组列全，共 26 个子命令。**不要凭记忆拼参数**，每个都用
`mico <子命令> --help` 查。

### 核心：干活的地方

```bash
mico agent          # 与工作台的 agent 交互
mico autopilot      # 自动巡览：定时/触发式自动化
mico conversation   # 建单聊、发 Agent 消息
mico im             # 即时消息（含发送前的 readiness 检查）
mico issue          # 工单：读、建、改
mico label          # 工单标签
mico project        # 项目
mico repo           # 仓库
mico skill          # 技能
mico squad          # 小组
mico wiki           # 知识库读写
mico workbench      # 读/操作本次 Agent 执行的共享工作台
mico workflow       # 工作流
mico workspace      # 工作区
mico market         # 浏览与发布市场资源
```

### 运行期：本机进程与连接

```bash
mico connector      # 本地 CLI 连接器配置
mico daemon         # 本机 agent 运行期守护进程（start/stop/status）
mico runtime        # agent 运行时
```

### 账号与本机

```bash
mico auth           # 认证状态
mico login          # 登录并选择工作区
mico setup          # 一次配好 CLI + 认证 + 守护进程
mico config         # 本机配置
mico user           # 当前账号
mico update         # 升级 mico
mico version        # 版本
mico attachment     # 附件
```

## 常见用法

```bash
mico issue list --output json                 # 拿结构化数据，便于解析
mico daemon status                            # 后台能力要 daemon 在跑
mico wiki <子命令> --help                     # 先看参数再动手
```

`--output json` 是给程序看的；给用户看时挑关键字段，不要把整段 JSON 抄出去。

## 边界

- **写入类子命令**（`im` 发消息、`issue` 改工单、`wiki` 写页面、`autopilot` 建自动化）
  属副作用：先向用户说清"要改什么、影响谁"，再执行。
- 不代用户改凭据，不要用任何方式把完整 token 读出来（`auth status` 里它是打码的）。
- 失败时把 `mico` 的原始报错带出来（加 `--debug` 拿完整细节），不要臆测"服务挂了"。

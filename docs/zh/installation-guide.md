# Zeyi 安装使用指南

> Zeyi 是一个生产级 Python AI Agent 框架，支持飞书 + Web 双渠道、4 层记忆系统、工具审批、沙箱隔离。
> 本指南覆盖从安装到运行的完整流程。

---

## 1. 环境要求

- **Python ≥ 3.12**
- **LLM API Key**（OpenAI / Anthropic / 其他 litellm 支持的供应商）
- （可选）**Redis** — 多 worker 水平扩展时需要，单机模式不需要
- （可选）**Node.js ≥ 18** — 仅从源码构建前端时需要；`pip install` 已自带编译好的前端

---

## 2. 安装

### 方式一：pip 安装（推荐，自带 Web UI）

```bash
# 阿里云镜像可能未同步，建议用官方源
pip install zeyi -i https://pypi.org/simple/
```

装完后自带完整 Web UI（React SPA 打包在 wheel 里）。

**可选 extras：**

| 命令 | 额外能力 |
|------|---------|
| `pip install zeyi` | 后端 + Web UI + SDK（默认） |
| `pip install "zeyi[all]"` | + Redis（多 worker）+ 飞书 SDK |
| `pip install "zeyi[redis]"` | + Redis |
| `pip install "zeyi[feishu]"` | + 飞书渠道 |

### 方式二：curl | bash 一键安装（自动建隔离 venv）

```bash
curl -fsSL https://raw.githubusercontent.com/Timeflys2018/zeyi/main/scripts/install.sh | bash
```

自动检测 Python 3.12+ → 创建 `~/.zeyi/venv` → pip install → 写 `~/.local/bin/zeyi` wrapper。

### 方式三：从源码安装（开发 / 自定义前端）

```bash
git clone https://github.com/Timeflys2018/zeyi.git && cd zeyi
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
./scripts/start.sh    # 自动 npm build + 启动
```

---

## 3. 配置

### 配置文件查找顺序

Zeyi 按以下顺序查找 `zeyi.json`（找到第一个即用）：

```
1. ./zeyi.json                    # 当前工作目录
2. ./configs/zeyi.json            # 当前目录的 configs/
3. ~/.zeyi/configs/zeyi.json      # 用户配置目录（推荐）
4. ~/.zeyi/zeyi.json              # 用户根
```

**不配配置文件也能启动** — 全部使用默认值，但 LLM API Key 必须通过环境变量提供。

### 最小配置

创建 `~/.zeyi/configs/zeyi.json`：

```json
{
  "agent": {
    "defaultModel": "gpt-4o",
    "providers": {
      "openai": {
        "apiKey": "sk-你的OpenAI-API-Key"
      }
    }
  }
}
```

用 Claude 的话：

```json
{
  "agent": {
    "defaultModel": "anthropic/claude-sonnet-4-5",
    "providers": {
      "anthropic": {
        "apiKey": "sk-ant-你的Anthropic-API-Key"
      }
    }
  }
}
```

### 不写文件，直接用环境变量

```bash
export OPENAI_API_KEY=sk-xxx
# 或
export ANTHROPIC_API_KEY=sk-ant-xxx
```

litellm 自动读标准环境变量，不需要 `zeyi.json`。

### 完整配置示例

```bash
# 首次运行 zeyi 会自动把模板拷到 ~/.zeyi/configs/zeyi.example.json
cp ~/.zeyi/configs/zeyi.example.json ~/.zeyi/configs/zeyi.json
```

模板包含所有可用字段和注释，按需修改。

---

## 4. 启动

### Web UI 模式

```bash
# 默认 8000 端口
zeyi

# 或显式指定
zeyi webui

# 指定端口（8000 被占用时）
zeyi --port 8001
zeyi webui --port 9000

# 指定绑定地址
zeyi --host 127.0.0.1

# 随机可用端口
zeyi --port 0
```

**端口优先级**：`--port` CLI > `PORT` 环境变量 > `zeyi.json server.port` > 默认 8000

打开浏览器访问 `http://localhost:8000`，登录：

| 字段 | 默认值 |
|------|--------|
| 账号 | `admin` |
| 密码 | `changeme` |

> ⚠️ **生产环境务必修改默认密码**。在 `zeyi.json` 的 `channels.web.users` 里配置。

### 作为 SDK 使用（不起 server）

```python
import zeyi

# 同步版（适合脚本）
client = zeyi.Zeyi(api_key="sk-xxx", model="gpt-4o")
response = client.run("帮我写个快排")
print(response.text)
client.close()

# 异步版
import asyncio
import zeyi

async def main():
    client = zeyi.AsyncZeyi(api_key="sk-xxx", model="gpt-4o")
    async for event in client.stream("解释一下你的记忆系统"):
        if hasattr(event, 'text'):
            print(event.text, end="", flush=True)
    await client.close()

asyncio.run(main())
```

### OpenAI 兼容 API

Zeyi 后端提供 `/v1/chat/completions` 端点，可对接 OpenWebUI / Lobe / NextChat 等第三方客户端：

```bash
# 拿 JWT token
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"admin","password":"changeme"}' | jq -r .token)

# 调用（流式）
curl -N http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"zeyi","messages":[{"role":"user","content":"你好"}],"stream":true}'
```

---

## 5. 飞书机器人配置

### 前置条件

`pip install "zeyi[feishu]"`（或 `zeyi[all]`），安装 `lark-oapi` SDK。

### 配置 zeyi.json

```json
{
  "agent": {
    "defaultModel": "gpt-4o",
    "providers": {
      "openai": { "apiKey": "sk-xxx" }
    }
  },
  "channels": {
    "feishu": {
      "enabled": true,
      "appId": "cli_你的飞书App-ID",
      "appSecret": "你的飞书App-Secret",
      "sessionScope": "chat",
      "defaultPermissionTier": "approval"
    }
  }
}
```

### 飞书开放平台配置

1. 在[飞书开放平台](https://open.feishu.cn/)创建企业自建应用
2. 添加「机器人」能力
3. 权限管理 → 开通：`im:message`、`im:message.group_at_msg`、`im:chat`
4. 事件订阅 → WebSocket 模式（Zeyi 用 WebSocket 接收消息，不需要公网回调 URL）
5. 复制 `App ID` 和 `App Secret` 填入 `zeyi.json`
6. 在群里 @机器人 即可对话

### 群聊 Session 隔离

通过 `sessionScope` 控制群聊中 session 的粒度：

| 值 | 行为 | 适合场景 |
|----|------|---------|
| `"chat"`（默认） | 群内所有人共享一个 session | 团队协作，共享上下文 |
| `"user"` | 群内每人独立 session | 个人隔离使用 |
| `"thread"` | 每个话题帖独立 session | 按讨论主题隔离 |

私聊（p2p）始终按用户隔离，不受此配置影响。

---

## 6. 权限与安全

### 三档权限模型

| Tier | 行为 |
|------|------|
| `read-only` | 只能调只读工具（`read`/`grep`/`glob`/`web_fetch`），写操作被拒 |
| `approval`（默认） | 读操作自动放行，写操作（`bash`/`write`/`edit`）弹审批 |
| `yolo` | 全部自动放行，不弹审批 |

Web 端在输入框旁的 dropdown 切换；飞书端用 `/tier` 命令切换。

### 用户配置

```json
{
  "channels": {
    "web": {
      "users": [
        {
          "id": "alice",
          "password": "alice的密码",
          "role": "admin",
          "tierDefault": "approval"
        },
        {
          "id": "bob",
          "password": "bob的密码",
          "role": "member",
          "tierDefault": "read-only"
        }
      ]
    }
  }
}
```

### 智能审批（减少审批疲劳）

```json
{
  "agent": {
    "bashApprovalMode": "smart"
  }
}
```

`smart` 模式自动放行 ~50 个 read 命令（`cat`/`ls`/`git status`/`python -c` 等），写命令仍走审批。

---

## 7. 常用命令

在 Web 输入框或飞书对话中输入 `/` 开头的斜杠命令：

| 命令 | 说明 |
|------|------|
| `/help` | 显示命令帮助 |
| `/status` | 查看当前会话状态 |
| `/new [消息]` | 开启新会话 |
| `/model [名称]` | 查看/切换 LLM 模型 |
| `/memory list` | 查看记忆（L1-L4 分层） |
| `/compact` | 手动压缩上下文 |
| `/tier [read-only\|approval\|yolo]` | 查看/切换权限 |
| `/tools` | 列出可用工具 |
| `/skills list` | 管理 Skills |
| `/agents list` | 管理 Sub-Agent |
| `/stop` | 停止当前生成（运行时控制，不进队列） |

---

## 8. 多 Worker 水平扩展（生产部署）

### 前置条件

- Redis（共享 session + 亲和路由）
- `pip install "zeyi[all]"`

### 配置

```json
{
  "redis": {
    "enabled": true,
    "host": "127.0.0.1",
    "port": 6379
  },
  "affinity": {
    "enabled": true
  },
  "storage": {
    "sessionBackend": "redis"
  }
}
```

### 启动多实例

```bash
# Worker 1
zeyi --port 8000

# Worker 2
zeyi --port 8001

# Worker 3
zeyi --port 8002
```

前面挂 Nginx `ip_hash` 反向代理：

```nginx
upstream zeyi {
    ip_hash;
    server 127.0.0.1:8000;
    server 127.0.0.1:8001;
    server 127.0.0.1:8002;
}
```

Session Affinity Gateway 保证同一会话始终落同一 worker，worker 死亡时自动 failover。

---

## 9. Docker 部署

```bash
# 使用项目自带的 Dockerfile
docker build -t zeyi .

docker run -d \
  -p 8000:8000 \
  -v ~/.zeyi:/root/.zeyi \
  -e OPENAI_API_KEY=sk-xxx \
  zeyi
```

---

## 10. 常见问题

### Q: `pip install zeyi` 报 `No matching distribution found`

阿里云镜像可能未同步。用官方源：`pip install zeyi -i https://pypi.org/simple/`

### Q: 安装时卡在 `litellm` 的 `Preparing metadata`

litellm 最新版只发了 sdist 没发 wheel，源码构建慢。加 `--prefer-binary`：

```bash
pip install zeyi --prefer-binary -i https://pypi.org/simple/
```

或分两步装：

```bash
pip install litellm -i https://pypi.org/simple/
pip install zeyi -i https://pypi.org/simple/
```

### Q: `zeyi` 命令启动后 `ModuleNotFoundError: No module named 'redis'`

如果只装了 `zeyi`（不带 extras），redis 不是必需的（会自动 fallback 到 InMemory）。如果还报错，确认版本 ≥ 0.2.2（0.2.2 修了 redis 延迟导入）。

### Q: 端口 8000 被占用

```bash
zeyi --port 8001
# 或
PORT=8001 zeyi
```

### Q: Web UI 打不开 / 返回 404

确认版本 ≥ 0.2.1（0.2.1 起 wheel 自带前端）。检查：

```bash
zeyi --version
# 应 ≥ 0.2.1
```

### Q: 登录提示 `Invalid credentials`

默认账号 `admin` / 密码 `changeme`（≥ 0.2.11）。如果配了 `zeyi.json` 的 `channels.web.users`，用你配的账号密码。

### Q: 飞书机器人不回消息

1. 确认 `pip install "zeyi[feishu]"` 装了 `lark-oapi`
2. 确认 `zeyi.json` 里 `channels.feishu.enabled: true`
3. 确认飞书开放平台开了 WebSocket 事件订阅
4. 确认在群里 @了机器人（群聊必须 @，私聊直接发即可）
5. 看日志：`zeyi` 启动时应该输出飞书 WebSocket 连接成功的日志

### Q: 如何查看版本

```bash
zeyi --version
# 或
zeyi -V
```

### Q: 如何升级

```bash
pip install --upgrade zeyi -i https://pypi.org/simple/
```

---

## 11. CLI 命令速查

```bash
zeyi                          # 启动 Web UI（默认行为）
zeyi webui                    # 同上（显式子命令）
zeyi --port 9000              # 指定端口
zeyi --host 127.0.0.1         # 指定绑定地址
zeyi -V / --version           # 查看版本

zeyi-skill list               # 列出已发现的 Skills
zeyi-skill search github      # 搜索 ClawHub 市场
zeyi-skill install github     # 安装 Skill
zeyi-skill check              # 资格检查
zeyi-skill curator list --auto    # 查看自动提取的 SOP
zeyi-skill curator graduate       # 高频 SOP 毕业为 SKILL.md
```

---

## 12. 相关链接

- **PyPI**: https://pypi.org/project/zeyi/
- **GitHub**: https://github.com/Timeflys2018/zeyi
- **公众号 Time留痕**: 开发历程与架构设计文章合集
- **配置参考**: `configs/zeyi.example.json`（完整可执行模板）

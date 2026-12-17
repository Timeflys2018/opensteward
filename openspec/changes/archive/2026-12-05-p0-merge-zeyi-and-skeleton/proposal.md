# Proposal

## Why

OpenSteward 要把 Muse 的个人助理能力（长期记忆、定时盯事、替用户浏览网页）做成面向中国用户的开源产品，引擎用已有的 zeyi。当前有五个具体障碍使这件事无法开始：

1. **产品层根本无法注入配置**。`create_app()` 不收参数（`app.py:535`），lifespan 内再调一次 `load_settings()`（`app.py:37`）；而唯一的生产启动形态是 `uvicorn.run("zeyi.app:create_app", factory=True, reload=True)`（`app.py:661`）——字符串工厂以**零参数**调用，reload 又要求它是导入字符串。所以"注入"不是被丢弃一次，是在服务进程里**从未发生**。
2. **人格写死在引擎里**。身份是英文默认值 `"You are Zeyi…"`（`system_prompt.py:32`），且不可裁剪；中文按 `len(text)//4` 计量（src 内 5 处副本，另有 `hardening.py:78` 的 `* 4` 反向换算），中文被低估约 4 倍，预算形同虚设。
3. **记忆按渠道分裂**。记忆键由渠道前缀决定（`web:{user_id}` / `feishu:{app_id}:{open_id}` / `sdk:{workspace_id}`），同一个人在网页和飞书私聊是两份记忆；前端在拿不到会话时本地编 id，让该会话的记忆静默隔离。产品用途是"记住这个人"，这与实现直接矛盾。
4. **共用 `~/.zeyi`，且启动时会读也会写**。除 2 处硬编码路径与 `factory.py:59` 外，`CONFIG_SEARCH_PATHS` 含两条 `~/.zeyi` 配置路径，且无配置时会**写入** `~/.zeyi/configs/zeyi.example.json`（`settings.py:657-661`）。这是对 owner 真实数据的读写。
5. **默认交付形态不安全**。默认监听 `0.0.0.0`、JWT 密钥是公开字面量 `change-me-in-production`、默认管理员口令 `changeme` 且权限档为 `yolo`（`settings.py:250`、`:330`、`:357-361`、`Dockerfile:34`、`scripts/start.sh:30`）。开源产物照此发布就是在局域网上无防护。

## What Changes

- **合并引擎**：zeyi 带完整 git 历史并入本仓库（包名 `zeyi` 不变），加 `upstream` remote；`pyproject.toml` 改名 `opensteward`、许可证统一 MIT（与 `LICENSE` 文件一致）、`all` extra 改指自身、保留 `zeyi` 与 `zeyi-skill` 两个入口；`.githooks/pre-push` 只校验本仓库新增提交（上游 371 个提交中 370 个不是本仓要求的身份）。
- **开放注入口**：产品层提供 `opensteward serve`（生产形态：装载一次配置、传应用实例、不开 reload）与 `opensteward dev`（开发形态：字符串工厂 + reload）；零参数 `create_app()` 供外部工具与 dev 使用。工厂接受 `persona` / `skill_provider` / `tool_registrar` 三项注入；`SkillProvider` 协议补上实现已在调的 `get_skill_detail`，该校验不受渐进披露开关影响。
- **人格与预算**：人格拆为不可裁剪的 core 与可裁剪的 appendix；token 计量收敛为一个纯函数，并新增精确裁剪 `truncate_to_tokens`（取代无法成立的"字符数反推"）；新增中文人格 v1，能力清单不写进人格而由运行时注入的工具/技能段承担。
- **记忆作用域（仅网页通道）**：引入带账号绑定的配置化所有者，个人记忆只按所有者读写、跨会话共享；未列入的账号落独立作用域，且记忆工具与记忆命令对它不可用（**BREAKING**：网页通道的记忆键语义变化）。飞书、群聊、定时任务的记忆语义**不在 P0**——连接器排在 P1，本 change 不改 `channels/feishu/*` 的任何文件，且未知前缀（含 `feishu:*`）的会话标识按既有键原样透传、MUST NOT 归入所有者作用域（见 `design.md` D5）。
- **数据根**：`Settings.data_root` 默认 `~/.opensteward`，全部路径由它派生；产品层是唯一配置装载入口，不再调用引擎的配置搜索；旧目录只提示不迁移。
- **模型配置**：默认 DeepSeek 官方端点且**默认模型显式设置**、模态显式声明；支持从本机 `opencode.json` 按供应商名导入（真 JSONC 解析、`{env:}` / `{file:}` / 明文三种 key、仅 OpenAI 兼容、重复模型定优先级），密钥不落盘不外泄。
- **记忆工具**：新增 `memory_search` / `memory_get` / `memory_explain` 三个工具，包装既有 L1–L4 存储。
- **首次启动安全**：默认只监听 `127.0.0.1`；JWT 密钥与管理员口令首次启动时随机生成并写入数据根（0600），复用既有文件时先校验内容再收紧权限、失败则退出进程；默认权限档不得为 `yolo`；`scripts/start.sh` 改为启动产品形态；`docker-compose.yml` 的发布端口绑回环（容器内仍监听全部地址，否则发布端口不可达）。容器形态的完整验收在 P4。
- **前端**：品牌串收敛到一处（含 `web/package.json` 名称），localStorage 键显式决定保留并记录理由；会话兜底改为向服务端要真实会话。

## Capabilities

### New Capabilities

- `agent-runtime-extensions`: 引擎接受产品层注入（配置装载、身份、技能提供者、工具注册），且注入结果在真实服务进程里生效。
- `agent-persona`: 人格文本的装配与分段规则——哪些段不可裁剪、如何证明归属真实。
- `token-budget`: token 计量与预算裁剪的单一实现，含中英文混排的正确计量与精确裁剪。
- `memory-scope`: 记忆的作用域规则——谁是所有者、什么算同一份个人记忆、非所有者账号如何与个人记忆隔离。
- `data-root`: 运行时数据的根目录与配置装载来源，保证两个产品不共享可变状态。
- `model-providers`: 模型供应商的配置形态、默认值、外部配置导入与密钥边界。
- `memory-tools`: 模型可见的三个记忆工具的行为与诚实边界。
- `local-deployment-safety`: 默认监听地址、凭据生成与默认权限档的安全底线。

### Modified Capabilities

无。本仓库此前没有 specs（`openspec list --specs` 为空）。

## Impact

**引擎改动（E 表，唯一权威清单见 `design.md` E1–E9；`AGENTS.md` 的登记表逐条引用它）**

`src/zeyi/`：`app.py`、`core/agent/factory.py`、`core/hooks.py`、`core/agent/tools/skill_view.py`、`core/agent/system_prompt.py`、`core/agent/runner.py`、`core/agent/compaction/hardening.py`、`core/agent/compaction/planning.py`、`core/agent/tools/memorize.py`、`core/agent/tools/forget.py`、`core/memory_archive.py`、`core/sop_extraction.py`、`core/context_engine.py`、`_resources.py`、`core/commands/memory.py`、`core/commands/curator.py`、`infra/settings.py`、`storage/session/factory.py`、`storage/workspace/file.py`；新增 `core/tokens.py`、`memory_scope.py`。**不含 `channels/feishu/*`**（P1）。

**新增 `src/opensteward/`**：`app.py`（`build_extensions` / `create_app` / `create_app_ext` / `serve` / `dev` / `main`）、`settings.py`（唯一配置装载入口，固定配置位置）、`config.py`（模型导入）、`persona/`、`tools/memory.py`。

**前端**：`web/src/lib/brand.ts`（新）、`MessageBubble.tsx`、`Chat.tsx`、`Login.tsx`、`EmptyStateSuggestions.tsx`、`index.html`、`package.json`、`stores/ui.ts`、`stores/permission.ts`。

**打包与运维**：`pyproject.toml`（名称/许可/extra/入口）、`scripts/start.sh`、`docker-compose.yml`（发布端口绑回环）、`.gitignore`（取并集时排除 `openspec/`）、合并后先构建 `web/dist` 再安装（force-include 依赖它，新克隆同样如此）。`Dockerfile` 的完整调整在 P4。

**测试**：合并后先复现 `dfa88fc` 的既有失败作为基线（6 项缺 `python-docx`、4 项技能测试读宿主 home），本 change 不得新增失败；此外必须同步更新既有的旧键/旧默认值断言，清单按文件列出，见 `tasks.md` 的 2.6、3.4、6.6、7.3。

**兼容性**：网页通道的记忆键语义变化是 **BREAKING**；`~/.zeyi` 旧数据不迁移，只提示；`zeyi` CLI 与 SDK 入口保留、数据根随之变化，配置来源与产品存在差异（登记为已知限制）；`dev` 形态会装载两次配置（同一来源），仅开发用。

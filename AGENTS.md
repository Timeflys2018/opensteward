# AGENTS.md

## 提交账号（强制）

本仓库只允许 GitHub 账号 `Timeflys2018` 开发、提交和推送。

- 提交身份：`Timeflys2018 <42441638+Timeflys2018@users.noreply.github.com>`
- 不得使用全局 git 身份（如公司邮箱）提交，不得修改上述本地配置。
- `.githooks/` 中的 pre-commit / pre-push 钩子会拒绝其他身份的提交和推送。

新克隆后执行一次：

```sh
git config user.name "Timeflys2018"
git config user.email "42441638+Timeflys2018@users.noreply.github.com"
git config user.useConfigOnly true
git config credential.https://github.com.username Timeflys2018
git config core.hooksPath .githooks
```

## 与上游引擎同步

引擎 `zeyi` 从 <https://github.com/Timeflys2018/zeyi.git> 以 `upstream` remote 跟踪，带完整 git 历史合并进来，包名保持不变。

```sh
git fetch upstream
git log --oneline upstream/main -5          # 看有什么新提交
git merge upstream/main                     # 同步（通常只有 .gitignore/README 之外的冲突）
.venv/bin/python -m pytest tests/unit tests/integration -m "not e2e" -q
```

注意：上游 371 个提交里 370 个的作者不是本仓要求的身份，因此 `.githooks/pre-push` 用 `git log <sha> --not <refs/remotes/*>` 只校验**本仓新增**的提交。不要把它改回 `$remote_sha..$local_sha`——那样会把上游历史当成违规提交，任何推送都过不去。

## 引擎改动登记表

改引擎前先读这张表，改完必须同步更新。**这张表的文件清单以 `openspec/changes/archive/2026-12-05-p0-merge-zeyi-and-skeleton/design.md` 的 E 表为唯一权威**；两者不一致时以 E 表为准并修正此表。（新的引擎改动另开 change，届时以该 change 的 `design.md` E 表为准。）

| # | 文件 | 改动内容 |
|---|---|---|
| E1 | `src/zeyi/app.py` | `create_app(extensions=None)` 用注入的 `Settings` 注册路由并存入 `app.state`；运行路径不再隐式调用 `load_settings()`；**会话存储是否落盘改读真实 `settings.storage`（原处新建只带 backend 的 `StorageSettings`，丢掉其余存储配置）并把目录钉在 `settings.data_root/sessions`** |
| E1 | `src/openmuse/app.py`（新增） | `build_extensions` / `create_app_ext` / `create_app`（零参数）/ `serve` / `dev` / `main` |
| E2 | `src/zeyi/core/agent/factory.py` | 接受 `persona` / `skill_provider` / `tool_registrar(tools, deps)`；`SkillViewTool` 绑定注入后的提供者；**无条件**校验 `get_skill_detail` |
| E3 | `src/zeyi/core/hooks.py` | `SkillProvider` 协议补 `get_skill_detail` |
| E3 | `src/zeyi/core/agent/tools/skill_view.py` | 区分"正文为空"与"技能不存在" |
| E4 | `src/zeyi/core/agent/system_prompt.py` | 人格拆 core/appendix；身份由注入提供；估算与裁剪改调 `tokens.py` |
| E4 | `src/zeyi/core/agent/runner.py` | 同上：5 处 `len//4` 折算点改调 `estimate_tokens` |
| E4 | `src/zeyi/core/agent/compaction/hardening.py` | 超长阈值由字符数改为**按估算 token 比较**（语义变更） |
| E5 | `src/zeyi/core/tokens.py`（新增） | `estimate_tokens` / `truncate_to_tokens`；不提供 `chars_for_tokens` |
| E5 | `src/zeyi/core/agent/compaction/planning.py` | 改调 `tokens.py` |
| E6 | `src/zeyi/memory_scope.py`（新增） | `memory_scope_of(session_id, *, owner) -> MemoryScope(kind, key)`，`kind ∈ {personal, guest, legacy}` |
| E6 | `src/zeyi/core/agent/tools/memorize.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/agent/tools/forget.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/memory_archive.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/sop_extraction.py` | 改调 `memory_scope` |
| E6 | `src/zeyi/core/context_engine.py` | 两处 `_derive_session_key` 调用点（`:127`、`:151`）改调 `memory_scope` |
| E6 | `src/zeyi/_resources.py` | SDK 按标识解析（`sdk:` → 个人） |
| E7 | `src/zeyi/core/commands/memory.py` | 记忆命令按作用域分流：个人读所有者键，非所有者拒绝，未覆盖渠道保持原样 |
| E7 | `src/zeyi/core/commands/curator.py` | 同上 |
| E8 | `src/zeyi/infra/settings.py` | `data_root` 派生各路径；`CONFIG_SEARCH_PATHS` 去掉两条 `~/.zeyi`；`_ensure_example_config` 写数据根；**`storage.session_backend` 默认 `memory` → `sqlite`**（原默认等于重启即丢历史，与 SDK 侧默认不一致） |
| E8 | `src/zeyi/storage/workspace/file.py` | 路径改读 Settings（原硬编码 `~/.zeyi/workspaces`） |
| E8 | `src/zeyi/storage/session/factory.py` | 路径改读 Settings（原硬编码 `~/.zeyi/sessions`） |
| E9 | `pyproject.toml` | 名称 `openmuse`、license MIT、`all` extra 指向自身、入口 `openmuse` 并保留 `zeyi`/`zeyi-skill`、packages 含 `src/openmuse` |
| E9 | `scripts/start.sh` | 改为启动产品形态 |
| E9 | `scripts/install.sh` | 改为从源码树安装到数据根，包装器名 `openmuse` |
| E9 | `docker-compose.yml` | 发布端口绑回环 `127.0.0.1:8000:8000` |
| E10 | `src/zeyi/channels/web/spa.py` | 入口文档 `no-cache`、`assets/*` 长期不可变缓存（原两者都不发 `Cache-Control`，浏览器会启发式缓存 `index.html`，部署后长期跑旧 bundle） |

`src/zeyi/` 下共 **22 个文件**（19 个既有 + 2 个新增 + 1 个既有文件的额外改动只在 E10 的 `spa.py`）。`channels/feishu/*` **不在表内**：P0 不改它的任何文件（`handler.py:138`/`webhook.py:65` 的默认值在装配时已被 `app.py` 注入覆盖，见对应 change 的 design D6）。

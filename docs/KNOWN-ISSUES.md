# 已知问题（PEF）

记录本仓在 P0 阶段**已知存在但本期不修**的问题。每条写清现象、触发条件与复现方式——不写"暂时不管"这类无法行动的条目。

## 1. `python-docx` 不在任何依赖组里

- **现象**：`tests/unit/core/agent/tools/test_office_read.py` 的 6 个 docx 用例全部 `ModuleNotFoundError: No module named 'docx'`。
- **触发**：任何一次全量回归（`.[all,dev]` 装完仍然缺）。
- **复现**：`.venv/bin/python -m pytest tests/unit/core/agent/tools/test_office_read.py -q` → 6 failed。
- **原因**：`markitdown[docx]` 装的是 `mammoth`，不是 `python-docx`；测试辅助函数自己 `import docx` 造 fixture。
- **影响**：docx 读取路径实际上没有被测试覆盖。**这是基线的一部分，不是本 change 引入的回归。**

## 2. 技能集成测试会读到宿主的 `~/.agents/skills`

- **现象**：`tests/unit/skills/test_integration.py::TestEndToEndPipeline` 的 4 个用例断言技能数量，实际数量取决于开发机上装了什么技能。
- **触发**：宿主 `~/.agents/skills` 里存在除测试 fixture 之外的技能时（本机有 `codebase-design`、`improve-codebase-architecture` 两个）。
- **复现**：`.venv/bin/python -m pytest tests/unit/skills/test_integration.py -q` → 4 failed，断言值为 `5 == 3`、`3 == 2`、`4 == 2`。
- **原因**：`discover_skills(tmp_path)` 仍会扫全局技能目录（`settings.py` 的种子路径），测试没有隔离 HOME。
- **影响**：同一条测试在不同机器上结果不同。**属于基线，不是本 change 引入的回归。**

## 3. 引擎命令行/SDK 与产品的配置来源不同

- **现象**：`zeyi` / `zeyi-skill` 两个入口保留，但它们按引擎的搜索顺序找配置（含工作目录里的 `zeyi.json`），而产品 `opensteward serve` 只读 `$OPENSTEWARD_CONFIG` 或 `~/.opensteward/opensteward.json`。
- **触发**：同时使用产品形态与引擎 CLI，且两处配置不一致。
- **影响**：数据根一致（都由 `Settings.data_root` 派生），但**读到的配置可能不同**。
- **复现**：在同一个工作目录下放一份 `zeyi.json`（写 `data_root: /tmp/a`），同时让 `~/.opensteward/opensteward.json` 写 `data_root: /tmp/b`；分别跑 `zeyi --version` 与 `opensteward serve`，前者读前者、后者读后者。

## 4. `opensteward dev` 会装载两次配置

- **现象**：`dev()` 自己装载一次用于取 host/port，uvicorn 的 reload 子进程再装载一次。
- **触发**：只用 `opensteward dev`（生产形态 `serve()` 不存在这个问题，它传应用实例）。
- **影响**：开发时配置的两处副作用（如首次启动写默认配置）会执行两次；两次来自同一来源，内容一致。
- **复现**：`opensteward dev` 启动后 `ps` 可见两个 Python 进程（reloader 父进程 + 服务子进程）；在 `load()` 里加一行日志，会看到两次输出。

## 5. `opensteward dev` 下子进程崩溃会留下占端口的父进程

- **现象**：改配置改坏了，reload 子进程因装载失败退出，但 reloader 父进程不退出、端口一直被占。
- **触发**：`opensteward dev` 运行中把配置改成非法内容。
- **复现**：`opensteward dev` 起服务 → 把配置文件写成非法 JSON → 保存触发 reload → 子进程报错退出，`lsof -nP -iTCP:<port> -sTCP:LISTEN` 仍显示父进程在监听。
- **绕过**：杀掉那个父进程即可。**仅开发形态；生产形态 `serve()` 不使用 reload，不存在此问题。**

## 6. 非所有者会话里记忆工具仍会出现在提示词的工具清单中

- **现象**：工具清单是进程级派生的，`memory_search` / `memory_get` / `memory_explain` 在非所有者会话与未覆盖渠道的会话里也列在提示词中，调用时返回"不可用"。
- **触发**：非所有者账号的网页会话，或飞书会话。
- **影响**：模型会看到一个调用后报错的工具。运行时会返回明确原因（不是空结果），不会泄露记忆。
- **为什么不在 P0 修**：按会话过滤工具需要 runner 在每轮重建工具清单，代价大于收益。
- **复现**：以非所有者账号登录网页通道，发 `/tools`，清单里仍会出现这三个记忆工具；调用任一个返回"当前会话无个人记忆"。

## 7. `sdk:` 前缀归入个人作用域是**行为变化**

- **现象**：SDK 建出的会话（`sdk:{workspace_id}` 或 `sdk:{hex}`）解析到所有者个人记忆键。
- **触发**：通过 SDK 使用记忆功能。
- **影响**：合并前 SDK 会话有自己独立的记忆键，现在与网页共用所有者键。这是 D5 有意为之（SDK 是所有者自己的工具），登记在此以免被当成 bug。
- **复现**：用 SDK 建会话并 `memorize` 一条事实，然后以所有者身份在网页通道检索同一关键词，能命中；反之亦然。

## 8. 非所有者作用域没有保留期策略

- **现象**：`guest:{user_id}` 下的记忆只增不减，只有该会话自己的 `forget` 能删。
- **触发**：非所有者账号长期使用。
- **影响**：数据根会持续增长。P0 不做配额、过期或清理策略。
- **复现**：以非所有者账号连续多轮让系统 `memorize`，`guest:{user_id}` 键下的记录只增不减；数据根里的记忆库文件随之增长，没有任何自动清理。

## 9. 已签发的凭据在账号被移出配置后仍然有效

- **现象**：`get_current_user` 只验 JWT 签名与过期时间，不复查账号是否仍在 `users` 里。
- **触发**：管理员从配置里删掉某个账号；该账号已签发的 token 在过期前（默认 24h）仍然可用。
- **影响**：被移除的账号可继续以 `guest:{user_id}` 写入。若该 id 之后被分配给另一个人并列为所有者，旧 token 会解析到所有者作用域。
- **绕过**：轮换 `web.jwt_secret`（会令所有已签发 token 立即失效）。

## 10. 会话级模型覆盖不受"默认模型必须已声明"的约束

- **现象**：启动时只校验 `agent.default_model` 在某个供应商的 `models` 里声明过；会话级 `model` 覆盖值仍会被引擎的前缀规则路由。
- **触发**：客户端在请求里指定一个未声明的模型名，且它恰好命中某供应商的 prefix。
- **影响**：该轮请求在供应商 API 侧失败（通常是 401/404），而不是在启动时被拦下。默认路径不受影响。
- **复现**：在配置里只声明 `deepseek/deepseek-v4-pro` 作为默认模型，然后由客户端在请求里把 `model` 覆盖为同供应商前缀下一个未声明的模型名；启动成功，该轮请求在供应商侧报错。

# Tasks

## 1. 索引

- [x] 1.1 `src/opensteward/search/index.py`：`tokenize`（中文二分 + 西文按词）、
      `SearchIndex.init/index_entries/search/rebuild`、watermark。
- [x] 1.2 单测：双字/三字/英文大小写/未命中为空/重复不重复/重建/倒序/上限。

## 2. 补齐

- [x] 2.1 `src/opensteward/search/sync.py`：只读引擎库、`session_id → session_key`
      取自 `sessions.session_key`（不是 `workspace_id`）、增量与重建。
- [x] 2.2 单测：首次全量、二次只补新增、新消息被拾到、引擎库结构不变、
      缺库与表结构不符只报错。

## 3. 接口

- [x] 3.1 `src/opensteward/status/search_routes.py`：`GET /api/search`，
      每次查询前补 200 条，归属按 `web:{owner}:` fail-closed 过滤。
- [x] 3.2 挂到 `_assemble()`（SPA 之前），`app.state.search_db` / `sessions_db`。
- [x] 3.3 单测：401、只见自己的、他人不可见、带跳转信息、空结果、limit 上限。

## 4. 前端

- [x] 4.1 `web/src/hooks/useMessageSearch.ts`：防抖 200ms、请求序号、失败清空。
- [x] 4.2 `CommandPalette` 增加 Messages 分组、命中词高亮、角色与时间。
- [x] 4.3 `Chat` 接入：查询词上行、点结果打开所属会话。

## 5. 验证

- [x] 5.1 全量回归与基线双向差集为空（10 failed / 3891 passed / 34 skipped）。
- [x] 5.2 mypy 50 文件干净、ruff 干净、tsc 与 build 通过。
- [x] 5.3 真机：中文双字/三字、英文大小写命中；界面 Messages 分组 + 高亮 + 来源。
- [ ] 5.4 4-slot 审查最后一轮 0 🔴；archive + 报告。

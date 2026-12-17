# Tasks

## 1. 文件模型（安全优先）

- [ ] 1.1 `src/opensteward/library/store.py`：集合登记表（id/目录/标题/说明）与
      `resolve_entry(collection, relative)`——`resolve()` 后 `is_relative_to()` 判定。
- [ ] 1.2 `list_entries(collection, relative)`：类型/大小/mtime/相对路径，过滤逃逸的符号链接，
      500 项上限 + `truncated`。
- [ ] 1.3 `read_preview(collection, relative)`：64 KiB 上限、NUL 判二进制、返回完整大小。
- [ ] 1.4 单测：`..`/绝对路径/编码穿越/前缀陷阱/符号链接/白名单外集合/凭据不可见。

## 2. 接口

- [ ] 2.1 `src/opensteward/status/library_routes.py`：`GET /api/library/collections`、
      `GET /api/library/{cid}`（列目录）、`GET /api/library/{cid}/preview`、
      `GET /api/library/{cid}/download`。
- [ ] 2.2 挂到 `_assemble()` 的路由表（SPA 挂载之前，复用 `_unshadow_spa`）。
- [ ] 2.3 单测：401、未知集合 404、下载媒体类型不是 `text/html`、两接口判定一致。

## 3. 前端

- [ ] 3.1 `web/src/hooks/useLibrary.ts`。
- [ ] 3.2 `web/src/components/LibraryDialog.tsx`：集合列表 → 条目列表 → 预览/下载。
- [ ] 3.3 空集合显示"还没有产生过产物"而不是错误态；截断要显式提示。
- [ ] 3.4 左栏入口 + `Esc`/焦点纪律（与 P5/P6 同一套）。

## 4. 验证

- [ ] 4.1 全量回归与基线双向差集为空；mypy / ruff / tsc / build 干净。
- [ ] 4.2 真机：造产物 → 看到 → 预览 → 下载 → 穿越被拒。
- [ ] 4.3 4-slot 审查最后一轮 0 🔴；archive + 报告。

# Proposal

## Why

P1 收尾时核对前端产物，发现应用**装不到桌面与主屏**，而且有两个已经存在的可见缺陷：

1. **没有任何 PWA 入口**：`web/index.html` 既没有 `rel="manifest"`，也没有 Service Worker。浏览器因此不提供"安装"入口——手机上只能当网页用，每次都要重新输地址。
2. **`index.html` 引用的 `/favicon.svg` 不存在**：仓库里搜不到这个文件，`GET /favicon.svg` 是 404。标签页图标一直是浏览器默认的空白页图标。
3. **入口文档语言是 `en`**：`<html lang="en">`，而产品界面、人格、文档全是中文。这会影响朗读器发音、字体回退与搜索索引。

还有一个必须避开的反向风险：E10 已经修过"入口文档被缓存住、部署后长期跑旧 bundle"的缺陷。**任何 PWA 方案如果预缓存 `index.html`，就等于把这个缺陷带回来。**

## What Changes

- **新增 `web/public/manifest.webmanifest`**：`name`/`short_name`/`start_url`/`standalone`/`lang: zh-CN`/主题色与背景色（取界面实际色值 `--c-accent`、`--c-bg`，不另造一套），图标同时提供 `any` 与 `maskable`。
- **新增 `web/public/sw.js`**（最小 Service Worker）：导航 **network-first**，断网时返回**内联**离线页；`/assets/*` cache-first（文件名带内容哈希）；`/api/*`、`/v1/*` 完全绕过；**预缓存清单里没有 `index.html`**。
- **新增 `web/public/favicon.svg` 与四个 PNG 图标**：`icon-192`、`icon-512`、`icon-maskable-512`、`apple-touch-icon`。由 `scripts/make_pwa_icons.py` 生成（PIL），产物入库、脚本可重跑。
- **`web/index.html`**：接上 manifest、`theme-color`、`apple-touch-icon`，`viewport-fit=cover`，并把 `lang` 改为 `zh-CN`。
- **`web/src/main.tsx`**：仅在 `import.meta.env.PROD` 注册 SW（开发期注册会让热更新拿到缓存旧模块）。
- **新增 `tests/integration/web/test_pwa_assets.py`**（12 条）：manifest 字段、图标声明尺寸与文件实际尺寸一致、SW **不**预缓存入口文档、导航是 network-first、接口被绕过、`sw.js`/manifest 必须 `no-cache`、构建产物含全部 PWA 文件。

## Impact

- 受影响规格：新增能力 `pwa`。
- 受影响代码：`web/public/*`（新增）、`web/index.html`、`web/src/main.tsx`、`scripts/make_pwa_icons.py`（新增）。
- **`src/zeyi/` 零改动**：`spa.py` 的缓存策略已经覆盖新文件（除 `assets/*` 外一律 `no-cache`），实测确认。
- 不受影响：接口、会话、记忆、技能与连接器逻辑。

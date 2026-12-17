# Design

## 0. 事实基线（本机实测）

| # | 事实 | 证据 |
|---|---|---|
| G1 | 交付前没有任何 PWA 入口 | `web/index.html` 里既无 `rel="manifest"` 也无 SW 注册；全局搜 `manifest.webmanifest` 无结果 |
| G2 | `/favicon.svg` 是 404 | 仓库内搜不到该文件；`GET /favicon.svg` 返回 404 |
| G3 | 入口文档语言是 `en` | `<html lang="en" data-theme="light">`，与中文界面不一致 |
| G4 | 静态文件缓存策略已可用 | `spa.py` 对 `assets/*` 发 `immutable`，其余一律 `no-cache`；实测 `/manifest.webmanifest`、`/sw.js` 均为 `no-cache` |
| G5 | Vite 会自动把 `web/public/` 复制进 `dist/` | 构建产物里出现 `manifest.webmanifest`、`sw.js`、图标 |
| G6 | 构建产物已含 PWA 文件且入口 `lang` 正确 | `dist/index.html` 为 `<html lang="zh-CN"` |
| G7 | 界面主色与底色 | `--c-accent: #3b82f6`、`--c-bg: #0a0a0b`（`web/src/index.css`） |
| G8 | PIL 可用（13.0.0） | 图标由脚本生成，不引入新依赖 |
| G9 | `web/test` 无前端测试框架 | 前端只有 `tsc`/`vite build`；断言放在 Python 集成测试里，和既有 `test_spa_cache.py` 同层 |

## 1. 决策

### D1 不预缓存入口文档（最重要）

E10 的教训是：`index.html` 决定加载哪个带哈希的 bundle，它一旦被缓存，部署后用户会长期跑旧代码。
Service Worker 是第二个可能缓存它的地方，所以：

- `PRECACHE` 只含 manifest、四个图标、favicon；**不含 `index.html`，也不含 `'/'`**。
- 导航请求走 `fetch(request)`（network-first），**失败时返回内联离线页**，而不是缓存的旧首页。
- 这条被测试锁住（`test_never_precaches_the_entry_document`），并额外断言 `'/'` 不在清单里
  ——写成 `'/'` 与写成 `'index.html'` 是同一个错误。

### D2 离线页内联，不额外请求

断网时连"再取一个 offline.html"都做不到。所以离线页是 SW 里的一个字符串常量，
`new Response(OFFLINE_HTML, …)` 直接构造，并带 `cache-control: no-store`，避免它反过来被缓存。

### D3 只在生产注册 Service Worker

开发期注册 SW 会让 Vite 的 HMR 拿到缓存里的旧模块，表现成"改了代码没反应"，
排查成本极高。用 `import.meta.env.PROD` 挡住，`catch` 里只告警不抛——注册失败不该让应用不可用。

### D4 不引入 `vite-plugin-pwa`

它会把 Workbox 带进来，并**默认预缓存构建产物（含 `index.html`）**——正是 D1 要避免的。
本产品只需要两个静态文件（manifest + SW）与一套明确的缓存策略；引入插件反而要花力气关掉它的默认行为。
代价：SW 的更新与版本管理由我们自己写（当前就是 `opensteward-v1` 一个常量 + `activate` 里清旧缓存）。

### D5 图标脚本入库、产物入库

`scripts/make_pwa_icons.py` 用 PIL 画"三根波形柱"（与 `--c-accent` 同色、`--c-bg` 深底），
maskable 版把图形缩到 72% 留在安全区内。PNG 产物直接入库：安装器不认 SVG 图标的情况很常见，
而重跑脚本需要 Pillow——产物入库让部署端零依赖。

### D6 断言放在 Python 集成测试里

仓库没有前端测试框架（只有 `tsc` 类型检查 + `vite build`）。为这几条断言引入 Vitest 要多一套
依赖与配置；而它们本来就是"文件形态与服务端响应头"的检查，与既有的 `test_spa_cache.py` 同层。
`web/dist` 不存在时（未构建）跳过构建产物那两条，避免 CI 顺序依赖。

## 2. 验证策略

| 层 | 判据 |
|---|---|
| 单测/集成（12 条） | manifest 字段齐全且 `lang: zh-CN`；`any` 与 `maskable` 都在；**图标声明的尺寸与文件实际尺寸一致**；SW 不预缓存入口文档；导航 network-first；接口被绕过；`sw.js`/manifest 响应头 `no-cache`；构建产物齐全且入口 `lang` 正确 |
| 真机 HTTP | 运行中的服务上 6 个资产均 200、`cache-control: no-cache`、MIME 正确（manifest 为 `application/manifest+json`） |
| 人工（不可自动化） | 浏览器/手机上的"添加到主屏幕"点击本身；`beforeinstallprompt` 是否出现属浏览器 UI，不做假断言 |

**为什么最后一行不做自动化**：无头浏览器里"是否显示安装入口"依赖浏览器版本与安全上下文，
把它写成断言会得到一条今天绿、明天因浏览器策略变化而红的测试，而它并不反映我们的代码。

## 3. 风险

| 风险 | 处置 |
|---|---|
| SW 缓存旧 `index.html` 导致部署后跑旧 bundle | D1；测试断言预缓存清单不含 `index.html` 与 `'/'` |
| SW 自身被长缓存，更新不生效 | 依赖 `spa.py` 的 `no-cache`（实测），并加断言 |
| 图标声明尺寸与实际不符，安装后图标糊 | 用 PIL 打开文件比对声明尺寸 |
| 离线页被误缓存 | `no-store` |
| 开发期 SW 干扰 HMR | 仅 `PROD` 注册 |

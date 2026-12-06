# Tasks

全部落在 `web/`、`scripts/` 与测试；`src/zeyi/` 零改动（`spa.py` 的缓存策略已覆盖新文件）。

## 1. 图标与 manifest

- [x] 1.1 `scripts/make_pwa_icons.py`：用 PIL 画三根波形柱（底色 `--c-bg`、图形 `--c-accent`），maskable 版缩到 72% 留安全区；产出 `icon-192`、`icon-512`、`icon-maskable-512`、`apple-touch-icon`。验证：脚本跑通，四张 PNG 尺寸正确
- [x] 1.2 `web/public/manifest.webmanifest`：`name`/`short_name`/`start_url`/`scope`/`standalone`/`lang: zh-CN`/主题色与背景色/`any` + `maskable` 图标。验证：`GET` 后 `content-type` 为 `application/manifest+json`

## 2. Service Worker

- [x] 2.1 `web/public/sw.js`：预缓存清单只含 manifest 与图标（**不含** `index.html` 与 `'/'`）；导航 network-first + 内联离线页（`no-store`）；`/assets/*` cache-first；`/api/*`、`/v1/*` 绕过；`activate` 清旧缓存并 `clients.claim()`
- [x] 2.2 `web/src/main.tsx`：仅 `import.meta.env.PROD` 注册；失败只告警不抛

## 3. 入口文档

- [x] 3.1 `web/index.html`：接上 `rel="manifest"`、`theme-color`、`apple-touch-icon`、`viewport-fit=cover`；`lang` 改 `zh-CN`
- [x] 3.2 补 `web/public/favicon.svg`（此前 `/favicon.svg` 是 404）

## 4. 断言

- [x] 4.1 `tests/integration/web/test_pwa_assets.py`（12 条）：manifest 字段与 `lang`；`any`/`maskable` 并存；**图标声明尺寸 = 文件实际尺寸**；SW 不预缓存入口文档（含 `'/'` 等价形式）；导航 network-first；接口被绕过；`sw.js`/manifest `no-cache`；入口文档链接齐全且 favicon 存在；构建产物齐全且入口 `lang` 保留
- [x] 4.2 未构建时跳过构建产物两条（`skipif not DIST.is_dir()`），避免 CI 顺序依赖

## 5. 真机

- [x] 5.1 运行服务上逐个取 6 个资产：均 200、`cache-control: no-cache`、MIME 正确（manifest 为 `application/manifest+json`）
- [x] 5.2 构建后 `dist/index.html` 为 `<html lang="zh-CN"`，manifest 链接保留
- [x] 5.3 记录不可自动化项：浏览器/手机的"添加到主屏幕"点击与 `beforeinstallprompt` 属浏览器 UI，不做假断言（design §2）

## 6. 文档与归档

- [x] 6.1 `docs/reports/2026-12-06-p1-pwa.md`：三个交付前缺陷、D1 的反向风险、证据分层
- [x] 6.2 全量回归（与 `/tmp/baseline.txt` 双向差集为空）→ `openspec validate p1-pwa --strict` → 归档

# pwa Specification

## Purpose

定义"可安装"与"离线可打开"在本产品里到底要求什么，以及**绝不能**为了可安装而牺牲的两条既有性质：入口文档每次回源、接口不经缓存。

## Requirements

### Requirement: 应用必须可安装

系统 MUST 提供 Web App Manifest，并声明足以让浏览器/系统提供安装入口的字段。

#### Scenario: 清单字段齐全
- **WHEN** 浏览器请求 `/manifest.webmanifest`
- **THEN** 返回 200，`content-type` 为 `application/manifest+json`，且含 `name`、`short_name`、`start_url`、`display: standalone`、`theme_color`、`background_color`、`lang`

#### Scenario: 中文用户的语言声明
- **WHEN** 读取入口文档与 manifest 的语言声明
- **THEN** 两者一致为 `zh-CN`；MUST NOT 出现 `lang="en"` 与中文界面并存

#### Scenario: 图标既可普通显示也可被裁形
- **WHEN** 系统选用图标
- **THEN** manifest 同时提供 `purpose: any` 与 `purpose: maskable` 的图标，且**每条声明的尺寸与文件实际像素尺寸一致**

#### Scenario: 引用的图标必须存在
- **WHEN** 入口文档引用了 favicon 或 apple-touch-icon
- **THEN** 该文件必须真实存在并可 200 返回；MUST NOT 留下 404 的图标引用

### Requirement: Service Worker 不得缓存入口文档

系统 MUST NOT 预缓存入口文档，MUST 让导航请求以 network-first 方式回源。
这是可安装性的代价最容易踩坏既有性质的地方，因此单独规定。

#### Scenario: 预缓存清单
- **WHEN** 读取 Service Worker 的预缓存清单
- **THEN** 清单里既没有 `index.html`，也没有 `/`；MUST NOT 以任何等价形式预缓存入口文档

#### Scenario: 导航请求
- **WHEN** 用户打开或刷新页面
- **THEN** 请求走 network-first；断网时才返回**内联**离线页，且离线响应带 `no-store`

#### Scenario: 接口不经缓存
- **WHEN** 请求路径以 `/api/` 或 `/v1/` 开头，或为 WebSocket
- **THEN** Service Worker 不拦截、不缓存；MUST NOT 让接口响应出现在任何缓存里

### Requirement: Service Worker 自身必须可更新

系统 MUST 以 `no-cache` 返回 `/sw.js`，且在新版激活时 MUST 清除旧版本缓存。

#### Scenario: 更新不被缓存挡住
- **WHEN** 服务端返回 `/sw.js`
- **THEN** `cache-control` 为 `no-cache`，浏览器每次回源校验

#### Scenario: 新版激活时清理旧缓存
- **WHEN** Service Worker 升级并激活
- **THEN** 清除除当前版本以外的缓存，并 `clients.claim()`

### Requirement: 开发期不得注册 Service Worker

开发模式 MUST NOT 注册 Service Worker，以免热更新读到缓存中的旧模块。

#### Scenario: 热更新不被旧模块干扰
- **WHEN** 以开发模式运行前端
- **THEN** 不注册 Service Worker；MUST NOT 让开发者拿到缓存中的旧模块

### Requirement: 构建产物必须包含 PWA 资产

生产构建 MUST 产出 manifest、`sw.js`、全部图标与 favicon，MUST 保留入口文档的 `lang="zh-CN"` 与 manifest 链接。

#### Scenario: 构建后可安装
- **WHEN** 执行前端生产构建
- **THEN** `dist/` 内含 manifest、`sw.js`、全部图标与 favicon，且入口文档保留 `lang="zh-CN"` 与 manifest 链接

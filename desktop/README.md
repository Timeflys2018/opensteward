# OpenSteward 桌面壳（Tauri v2）

托管本地服务、托盘常驻、**关窗也能收通知**。业务仍然全在 Python 侧，壳不复制任何逻辑。

## 为什么需要它

Web 端的承诺只到"回到页面能看到"：浏览器关掉之后，后台任务的结论没有任何通道送到用户面前。
桌面壳补的就是这一半——关窗不退出、结论由系统通知弹出。

## 结构

```
desktop/
  Cargo.toml            tauri v2 + notification/shell 插件
  tauri.conf.json       窗口指向 http://127.0.0.1:8000；resources 带上 sidecar
  src/main.rs           启动 sidecar、托盘（打开/退出）、原生通知命令、关窗只隐藏
  icons/icon.png        复用 PWA 图标，保证与网页端视觉一致
  bin/opensteward          打包时放入的 sidecar 可执行文件（不入库）
```

## 三个刻意的取舍

- **关窗不退出**：`CloseRequested` 被拦下改成隐藏。否则用户一关窗后台任务与通知就断了，
  而这正是桌面壳存在的理由。真正退出走托盘菜单。
- **没有 sidecar 也能开窗口**：开发时 `bin/opensteward` 不存在，壳打一行提示后照常启动窗口，
  你手动跑 `opensteward serve` 即可。这样改前端时不用每次打包。
- **等服务就绪才建窗口**：`tauri.conf.json` 里窗口是 `create: false`，由 `main.rs` 轮询
  `/health` 通了再用 `WebviewWindowBuilder::from_config` 建出来。否则窗口一创建就会去加载
  `http://127.0.0.1:8000`，那时 sidecar 还没起来（约 4 秒），用户先看到的是一屏「连不上」。

## 启动

```bash
scripts/desktop.sh            # 用现成二进制（release 优先，其次 debug）
scripts/desktop.sh --build    # 先编译 release 再启动
```

脚本会做三件事：检查 `.venv`、缺前端产物就先构建、把 `OPENSTEWARD_SIDECAR`
指向 `.venv/bin/opensteward` 后启动壳。模型密钥不在启动前检查——没有密钥也能起服务，
界面里的「设置 → 模型」可以填自己的 key。

不装 `tauri-cli` 也能跑——壳就是一个普通 cargo 二进制。`npx tauri dev` / `tauri build`
才需要它。

## 构建

```bash
# 1. 先构建前端与 sidecar（前端是窗口内容，sidecar 是本地服务）
cd web && npm ci && npm run build && cd ..
.venv/bin/pyinstaller --onefile --name opensteward -m opensteward.app \
  --distpath desktop/bin   # 或复制 scripts/install.sh 产出的包装器

# 2. 装 tauri CLI（本机当前未安装）
npm i -D @tauri-apps/cli

# 3. 开发形态 / 打包
npx tauri dev
npx tauri build
```

## 验证状态（诚实记录）

| 项目 | 状态 |
|---|---|
| 代码与配置 | 已完成，可评审 |
| `cargo check` / 打包 | **未在本机验证**：`tauri-cli` 未安装，首次构建要拉取约 400 个 crate |
| 通知链路 | 命令已就绪（`notify`），前端调用点待接（需在收到 `chat.notify` 时调用） |

下一步（P4.1）：把前端收到的 `chat.notify` 转成 `window.__TAURI__.core.invoke('notify', …)`，
并在真机上验证"关窗后仍弹通知"。

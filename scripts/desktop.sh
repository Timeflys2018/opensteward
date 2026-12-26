#!/usr/bin/env bash
# 启动桌面壳（Tauri v2）。壳只负责窗口、托盘与通知，业务全在 Python 侧。
#
# 用法：
#   scripts/desktop.sh            优先用 release 二进制，没有则用 debug
#   scripts/desktop.sh --build    先编译再启动
#
# 壳的行为：8000 已在监听就不重复起服务；否则用 OPENSTEWARD_SIDECAR 指定的可执行文件
# 拉起 `opensteward serve`。没有 sidecar 也能开窗口，只是需要你自己起服务。
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"

BUILD=0
[ "${1:-}" = "--build" ] && BUILD=1

fail() { echo "错误：$*" >&2; exit 1; }

[ -x ".venv/bin/opensteward" ] || fail "缺少 .venv/bin/opensteward。先跑 scripts/install.sh（或 scripts/start.sh）。"

# 窗口加载的是服务端提供的 web/dist，不是热更新；缺了就先构建。
if [ ! -f "web/dist/index.html" ]; then
  echo "前端产物缺失，先构建..."
  (cd web && npm install && npm run build)
fi

# 模型密钥不再在启动前检查：没有密钥也能起服务，界面的「设置 → 模型」里填。

BIN=""
for candidate in desktop/target/release/opensteward-desktop desktop/target/debug/opensteward-desktop; do
  if [ -x "$candidate" ]; then BIN="$candidate"; break; fi
done

if [ "$BUILD" = "1" ]; then
  echo "编译桌面壳（release，首次会拉取依赖，需要几分钟）..."
  (cd desktop && cargo build --release) || fail "编译失败"
  BIN="desktop/target/release/opensteward-desktop"
elif [ -z "$BIN" ]; then
  echo "没有现成二进制，编译 debug 版本（首次会拉取依赖，需要几分钟）..."
  (cd desktop && cargo build) || fail "编译失败"
  BIN="desktop/target/debug/opensteward-desktop"
fi

[ -x "$BIN" ] || fail "找不到桌面壳二进制。试试 scripts/desktop.sh --build"

# 关窗不退出：托盘还在，后台任务与通知继续跑。真正退出走托盘菜单。
echo "启动 ${BIN}（关窗不退出，退出请用托盘菜单）"
OPENSTEWARD_SIDECAR="$PROJECT_ROOT/.venv/bin/opensteward" exec "$BIN"

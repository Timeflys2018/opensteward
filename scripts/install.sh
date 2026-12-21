#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENSTEWARD_HOME="${OPENSTEWARD_HOME:-$HOME/.opensteward}"
VENV_DIR="$OPENSTEWARD_HOME/venv"
BIN_DIR="${OPENSTEWARD_BIN_DIR:-$HOME/.local/bin}"
PY_MIN_MAJOR=3
PY_MIN_MINOR=12

find_python() {
  for candidate in python3.12 python3.13 python3.14 python3; do
    if command -v "$candidate" &>/dev/null; then
      local ver
      ver=$("$candidate" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
      local major minor
      major=$(echo "$ver" | cut -d. -f1)
      minor=$(echo "$ver" | cut -d. -f2)
      if [ "$major" -gt "$PY_MIN_MAJOR" ] || { [ "$major" -eq "$PY_MIN_MAJOR" ] && [ "$minor" -ge "$PY_MIN_MINOR" ]; }; then
        echo "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

PYTHON_BIN=$(find_python) || {
  echo "ERROR: Python >= ${PY_MIN_MAJOR}.${PY_MIN_MINOR} not found." >&2
  echo "Install Python 3.12+ from https://python.org or use pyenv/homebrew." >&2
  exit 1
}

if [ ! -f "$REPO_ROOT/web/dist/index.html" ]; then
  echo "ERROR: 前端产物缺失：$REPO_ROOT/web/dist/index.html" >&2
  echo "安装前必须先构建前端（pyproject 的 force-include 依赖它）：" >&2
  echo "  cd \"$REPO_ROOT/web\" && npm ci && npm run build" >&2
  exit 1
fi

echo "Using Python: $($PYTHON_BIN --version)"

if [ ! -d "$VENV_DIR" ]; then
  echo "Creating venv at $VENV_DIR..."
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

echo "Installing opensteward from $REPO_ROOT..."
"$VENV_DIR/bin/pip" install --upgrade "$REPO_ROOT"

mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/opensteward" <<WRAPPER
#!/usr/bin/env bash
exec "$VENV_DIR/bin/opensteward" "\$@"
WRAPPER
chmod +x "$BIN_DIR/opensteward"

echo ""
echo "Installed: opensteward $($VENV_DIR/bin/pip show opensteward 2>/dev/null | grep Version || echo 'unknown')"
echo "Data root: $OPENSTEWARD_HOME"
echo "Binary: $BIN_DIR/opensteward"
echo ""
if ! echo "$PATH" | grep -q "$BIN_DIR"; then
  echo "NOTE: $BIN_DIR is not in your PATH."
  echo "Add this line to your shell profile (~/.bashrc / ~/.zshrc):"
  echo "  export PATH=\"$BIN_DIR:\$PATH\""
fi
echo "Run: opensteward serve"
echo "First login: open the page to create your admin account, or run 'opensteward credentials set' first."

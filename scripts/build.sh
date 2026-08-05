#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "Building frontend..."
cd web
if [ ! -d node_modules ]; then
  npm install
fi
npm run build
cd ..

echo "Building wheel..."
python -m build --wheel

echo "Verifying wheel contains frontend..."
WHEEL=$(ls dist/zeyi-*.whl | tail -1)
if ! unzip -l "$WHEEL" | grep -q "zeyi/web/dist/index.html"; then
  echo "ERROR: wheel does not contain zeyi/web/dist/index.html" >&2
  exit 1
fi

echo "OK: $WHEEL contains frontend assets"

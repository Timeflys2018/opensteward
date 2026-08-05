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

echo "Building wheel + sdist..."
python -m build

echo "Verifying wheel contains frontend..."
WHEEL=$(ls -1 dist/zeyi-*.whl 2>/dev/null | sort -V | tail -1)
if [ -z "$WHEEL" ] || ! unzip -l "$WHEEL" 2>/dev/null | grep -q "zeyi/web/dist/index.html"; then
  echo "ERROR: wheel does not contain zeyi/web/dist/index.html" >&2
  exit 1
fi

echo "OK: $WHEEL contains frontend assets"

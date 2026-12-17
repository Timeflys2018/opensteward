#!/bin/sh
# 本仓库只允许 GitHub 账号 Timeflys2018 开发和提交。
ALLOWED_NAME="Timeflys2018"
ALLOWED_EMAIL="42441638+Timeflys2018@users.noreply.github.com"

fail() {
  echo "opensteward: $1" >&2
  echo "opensteward: 本仓库只允许 $ALLOWED_NAME <$ALLOWED_EMAIL> 提交，请执行:" >&2
  echo "  git config user.name \"$ALLOWED_NAME\"" >&2
  echo "  git config user.email \"$ALLOWED_EMAIL\"" >&2
  exit 1
}

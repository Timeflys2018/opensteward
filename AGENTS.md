# AGENTS.md

## 提交账号（强制）

本仓库只允许 GitHub 账号 `Timeflys2018` 开发、提交和推送。

- 提交身份：`Timeflys2018 <42441638+Timeflys2018@users.noreply.github.com>`
- 不得使用全局 git 身份（如公司邮箱）提交，不得修改上述本地配置。
- `.githooks/` 中的 pre-commit / pre-push 钩子会拒绝其他身份的提交和推送。

新克隆后执行一次：

```sh
git config user.name "Timeflys2018"
git config user.email "42441638+Timeflys2018@users.noreply.github.com"
git config user.useConfigOnly true
git config credential.https://github.com.username Timeflys2018
git config core.hooksPath .githooks
```

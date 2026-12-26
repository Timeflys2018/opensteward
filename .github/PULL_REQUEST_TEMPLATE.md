## 改了什么

<!-- 一句话。界面改动请贴截图。 -->

## 为什么

<!-- 对应的 issue；或踩到了什么 -->

## 怎么验的

- [ ] `python -m pytest tests/unit tests/integration -m "not e2e" -q`
- [ ] `ruff check src/opensteward` 与 `mypy src/opensteward`
- [ ] 改了前端：`cd web && npm run build`
- [ ] 改了引擎 `src/zeyi`：`AGENTS.md` 的引擎改动登记表已补 E 编号

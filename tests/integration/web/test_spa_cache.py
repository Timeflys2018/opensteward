"""SPA 静态文件的缓存策略。

入口文档 `index.html` 决定加载哪一个带哈希的 bundle。它一旦被浏览器按启发式缓存住，
部署后用户会长时间停留在旧 bundle 上——这不是理论问题：12.3 的 CDP 验证就被它挡住了，
页面跑的是上一次构建的 `index-*.js`，而服务端发的是新的。

因此：入口文档必须每次回源校验（`no-cache`），带内容哈希的资源可以长期不可变缓存。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from starlette.testclient import TestClient

from zeyi.channels.web.spa import SPAStaticFiles

INDEX_HTML = "<!doctype html><title>OpenSteward</title>\n"


def _client(tmp_path: Path) -> TestClient:
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index-abc123.js").write_text("console.log(1)\n", encoding="utf-8")

    app = FastAPI()
    app.mount("/", SPAStaticFiles(directory=str(tmp_path), html=True), name="spa")
    return TestClient(app)


def test_entry_document_must_revalidate(tmp_path: Path) -> None:
    res = _client(tmp_path).get("/")

    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-cache", (
        "入口文档没有要求回源校验，部署后浏览器会继续用旧 bundle"
    )


def test_hashed_asset_is_immutable(tmp_path: Path) -> None:
    res = _client(tmp_path).get("/assets/index-abc123.js")

    assert res.status_code == 200
    cache = res.headers["cache-control"]
    assert "immutable" in cache
    assert "max-age=31536000" in cache


def test_spa_fallback_still_revalidates(tmp_path: Path) -> None:
    """深链接回落到入口文档时，缓存策略必须与直接取 index.html 一致。"""
    res = _client(tmp_path).get("/deep/route")

    assert res.status_code == 200
    assert "OpenSteward" in res.text
    assert res.headers["cache-control"] == "no-cache"

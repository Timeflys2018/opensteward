"""路由顺序：产品接口必须排在 SPA 的 `/` 挂载之前。

这个文件存在的唯一理由是一个**只在真实部署里出现**的故障：引擎在 `create_app` 的最后一步
把 SPA 挂在 `/` 上，Starlette 按注册顺序匹配、`Mount("/")` 吃一切前缀。所以"拿到 app 之后
再 `include_router`"在装了前端产物的部署里全部失效——`GET /api/status/jobs` 返回
`index.html` 加 200，前端 `res.json()` 抛一句无用的解析错误。

而它极容易被单测放过：`web/dist` 被 gitignore，没构建过的环境里挂载被跳过，测试全绿。
所以这里用 monkeypatch 把 `spa_dist_dir()` 指到一个临时目录，让挂载一定存在。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import zeyi.app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    spa = tmp_path / "dist"
    spa.mkdir()
    (spa / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    monkeypatch.setattr(zeyi.app, "spa_dist_dir", lambda: spa)

    from opensteward import app as product_app
    from opensteward.app import _assemble, _build_scheduling
    from opensteward.settings import SkillsExport

    # 这个文件测的是挂载顺序，不是配置装载也不是密钥校验：
    # 直接构造最小 Settings，免得整套测试变成"必须有人先 export 一个真实密钥"
    # 或者"必须读开发者本机的 ~/.opensteward"才能跑。
    from zeyi.infra.settings import Settings

    monkeypatch.setattr(product_app, "require_model_key", lambda _settings: None)
    settings = Settings()
    settings.channels.web.enabled = True
    settings.data_root = tmp_path / "data"
    settings.server.host = "127.0.0.1"
    scheduling = _build_scheduling(settings)
    app = _assemble(
        settings,
        SkillsExport(dirs=[]),
        scheduling,
    )
    # 这个测试只管路由顺序，不跑 lifespan：`get_current_user` 只读这一个属性。
    app.state.web_settings = settings.channels.web
    return TestClient(app)


def test_spa_mount_is_last(client: TestClient) -> None:
    routes = client.app.router.routes
    assert getattr(routes[-1], "name", None) == "spa"


def test_api_route_beats_spa_mount(client: TestClient) -> None:
    """不带令牌：要 401 JSON，不能是 200 的 HTML。"""
    response = client.get("/api/status/jobs")
    assert response.status_code == 401
    assert "application/json" in response.headers["content-type"]
    assert "<html>" not in response.text


def test_misspelled_subpath_returns_json_404(client: TestClient) -> None:
    """拼错的子路径也必须回 JSON。

    没有 catch-all，它会落到 SPA 兜底拿到 200 的 index.html——
    与"整个接口面挂掉"是同一种症状，只是范围小一点。
    """
    response = client.get("/api/status/jobz")
    assert response.status_code == 404
    assert "application/json" in response.headers["content-type"]
    assert "<html>" not in response.text


def test_head_request_on_misspelled_subpath_is_json(client: TestClient) -> None:
    response = client.head("/api/status/jobz")
    assert response.status_code == 404
    assert "html" not in response.headers.get("content-type", "")


def test_wrong_method_keeps_405(client: TestClient) -> None:
    """用错方法访问**存在**的路径时要保住 405，不能被兜底改写成 404。"""
    response = client.post("/api/status/jobs")
    assert response.status_code in (401, 405)
    assert "application/json" in response.headers["content-type"]


def test_bare_prefix_does_not_serve_html(client: TestClient) -> None:
    response = client.get("/api/status")
    assert "<html>" not in response.text


def test_spa_still_serves_the_root(client: TestClient) -> None:
    """重排不能把前端弄丢：根路径仍由 SPA 提供。"""
    response = client.get("/")
    assert response.status_code == 200
    assert "SPA" in response.text


def test_library_routes_are_not_shadowed_by_spa(client: TestClient) -> None:
    """P7 的四个接口同样必须排在 SPA 挂载之前。

    没有这条，`_assemble` 里漏掉一次 `_unshadow_spa` 就会让 Library 在装了前端产物
    的部署里全部返回 index.html——而裸 router 的单测察觉不到。
    """
    for path in (
        "/api/library/collections",
        "/api/library/workspaces",
        "/api/library/workspaces/preview?path=x",
        "/api/library/workspaces/download?path=x",
    ):
        response = client.get(path)
        assert response.status_code == 401, path
        assert "application/json" in response.headers["content-type"], path
        assert "<html>" not in response.text, path


def test_settings_routes_are_not_shadowed_by_spa(client: TestClient) -> None:
    response = client.get("/api/settings/connectors")
    assert response.status_code == 401
    assert "<html>" not in response.text


def test_setup_route_is_not_shadowed_by_spa(client: TestClient) -> None:
    """首次设置接口必须是产品层的 JSON，不能是 SPA 的 index.html。"""
    response = client.get("/api/auth/setup")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "<html>" not in response.text

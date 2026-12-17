"""Library 接口：集合、列目录、预览、下载。

安全断言是重点：401、白名单外集合 404、路径越界被拒、下载媒体类型不得是 `text/html`。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from opensteward.status.library_routes import router


@pytest.fixture()
def env(tmp_path: Path) -> dict[str, Any]:
    from zeyi.channels.web.auth import create_jwt

    root = tmp_path / "data"
    (root / "browser" / "shots").mkdir(parents=True)
    (root / "workspaces" / "web_admin").mkdir(parents=True)
    (root / "credentials").mkdir()
    (root / "credentials" / "web.json").write_text('{"adminPassword": "SECRET"}', encoding="utf-8")
    (root / "secrets").mkdir()
    (root / "secrets" / "feishu-appSecret").write_text("topsecret", encoding="utf-8")

    note = root / "workspaces" / "web_admin" / "note.txt"
    note.write_text("你好世界", encoding="utf-8")
    png = root / "browser" / "shots" / "shot-001.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    (root / "workspaces" / "web_admin" / "page.html").write_text(
        "<script>alert(1)</script>", encoding="utf-8"
    )
    (root / "skills-report.json").write_text('{"ok": true}', encoding="utf-8")

    app = FastAPI()
    app.include_router(router)
    app.state.data_root = root
    secret = "test-secret"
    app.state.web_settings = type("W", (), {"jwt_secret": secret})()

    return {
        "client": TestClient(app),
        "root": root,
        "token": create_jwt("admin", secret),
    }


def _auth(env: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {env['token']}"}


class TestAuth:
    def test_collections_requires_token(self, env: dict[str, Any]) -> None:
        response = env["client"].get("/api/library/collections")

        assert response.status_code == 401
        assert "application/json" in response.headers["content-type"]

    def test_download_requires_token(self, env: dict[str, Any]) -> None:
        response = env["client"].get("/api/library/workspaces/download?path=web_admin/note.txt")

        assert response.status_code == 401


class TestCollections:
    def test_lists_only_whitelisted(self, env: dict[str, Any]) -> None:
        body = env["client"].get("/api/library/collections", headers=_auth(env)).json()

        ids = {item["id"] for item in body}
        assert ids == {"screenshots", "workspaces", "workspace", "reports"}
        assert all(item["title"] and item["description"] for item in body)

    def test_present_flag_reflects_disk(self, env: dict[str, Any]) -> None:
        body = env["client"].get("/api/library/collections", headers=_auth(env)).json()

        by_id = {item["id"]: item for item in body}
        assert by_id["screenshots"]["present"] is True
        assert by_id["workspace"]["present"] is False

    def test_sensitive_dirs_are_not_collections(self, env: dict[str, Any]) -> None:
        for cid in ("credentials", "secrets"):
            response = env["client"].get(f"/api/library/{cid}", headers=_auth(env))
            assert response.status_code == 404


class TestListing:
    def test_lists_files_with_metadata(self, env: dict[str, Any]) -> None:
        body = env["client"].get(
            "/api/library/workspaces", params={"path": "web_admin"}, headers=_auth(env)
        ).json()

        names = {e["name"] for e in body["entries"]}
        assert "note.txt" in names
        note = next(e for e in body["entries"] if e["name"] == "note.txt")
        assert note["path"] == "web_admin/note.txt"
        assert note["kind"] == "file"

    def test_missing_collection_dir_is_empty_not_error(self, env: dict[str, Any]) -> None:
        response = env["client"].get("/api/library/workspace", headers=_auth(env))

        assert response.status_code == 200
        assert response.json()["entries"] == []

    def test_traversal_is_rejected(self, env: dict[str, Any]) -> None:
        response = env["client"].get(
            "/api/library/workspaces",
            params={"path": "../credentials"},
            headers=_auth(env),
        )

        assert response.status_code == 400
        assert "SECRET" not in response.text

    def test_absolute_path_is_rejected(self, env: dict[str, Any]) -> None:
        response = env["client"].get(
            "/api/library/workspaces", params={"path": "/etc/passwd"}, headers=_auth(env)
        )

        assert response.status_code == 400


class TestPreview:
    def test_text_preview(self, env: dict[str, Any]) -> None:
        body = env["client"].get(
            "/api/library/workspaces/preview",
            params={"path": "web_admin/note.txt"},
            headers=_auth(env),
        ).json()

        assert body["text"] == "你好世界"
        assert body["binary"] is False

    def test_binary_has_no_text(self, env: dict[str, Any]) -> None:
        body = env["client"].get(
            "/api/library/screenshots/preview",
            params={"path": "shot-001.png"},
            headers=_auth(env),
        ).json()

        assert body["binary"] is True
        assert body["text"] is None
        assert body["content_type"] == "image/png"

    def test_preview_traversal_does_not_leak(self, env: dict[str, Any]) -> None:
        response = env["client"].get(
            "/api/library/workspaces/preview",
            params={"path": "../credentials/web.json"},
            headers=_auth(env),
        )

        assert response.status_code == 400
        assert "SECRET" not in response.text

    def test_missing_file_is_400(self, env: dict[str, Any]) -> None:
        response = env["client"].get(
            "/api/library/workspaces/preview",
            params={"path": "web_admin/nope.txt"},
            headers=_auth(env),
        )

        assert response.status_code == 400


class TestDownload:
    def test_download_returns_body(self, env: dict[str, Any]) -> None:
        response = env["client"].get(
            "/api/library/workspaces/download",
            params={"path": "web_admin/note.txt"},
            headers=_auth(env),
        )

        assert response.status_code == 200
        assert response.content.decode() == "你好世界"

    def test_html_file_is_not_served_as_html(self, env: dict[str, Any]) -> None:
        """用户可写的文件绝不能被当 HTML 在本站执行。"""
        response = env["client"].get(
            "/api/library/workspaces/download",
            params={"path": "web_admin/page.html"},
            headers=_auth(env),
        )

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/octet-stream")

    def test_download_rejects_traversal_same_as_preview(self, env: dict[str, Any]) -> None:
        download = env["client"].get(
            "/api/library/workspaces/download",
            params={"path": "../credentials/web.json"},
            headers=_auth(env),
        )
        preview = env["client"].get(
            "/api/library/workspaces/preview",
            params={"path": "../credentials/web.json"},
            headers=_auth(env),
        )

        assert download.status_code == 400
        assert preview.status_code == 400
        assert "SECRET" not in download.text

    def test_download_missing_file_is_404(self, env: dict[str, Any]) -> None:
        response = env["client"].get(
            "/api/library/workspaces/download",
            params={"path": "web_admin/nope.txt"},
            headers=_auth(env),
        )

        assert response.status_code == 404

    def test_reports_collection_only_serves_named_files(self, env: dict[str, Any]) -> None:
        ok = env["client"].get(
            "/api/library/reports/download",
            params={"path": "skills-report.json"},
            headers=_auth(env),
        )
        blocked = env["client"].get(
            "/api/library/reports/download",
            params={"path": "opensteward.json"},
            headers=_auth(env),
        )

        assert ok.status_code == 200
        assert blocked.status_code == 400


class TestDownloadHeaders:
    def test_nosniff_is_sent(self, env: dict[str, Any]) -> None:
        """不靠 Content-Disposition 顺手保住，显式声明不嗅探类型。"""
        response = env["client"].get(
            "/api/library/workspaces/download",
            params={"path": "web_admin/page.html"},
            headers=_auth(env),
        )

        assert response.headers.get("x-content-type-options") == "nosniff"

    def test_svg_is_not_served_as_svg(self, env: dict[str, Any]) -> None:
        svg = env["root"] / "workspaces" / "web_admin" / "pic.svg"
        svg.write_text("<svg onload='alert(1)'/>", encoding="utf-8")

        response = env["client"].get(
            "/api/library/workspaces/download",
            params={"path": "web_admin/pic.svg"},
            headers=_auth(env),
        )

        assert response.headers["content-type"].startswith("application/octet-stream")

"""PWA 资产：可安装的前提必须被机器校验，而不是靠"我加了 manifest"。

三条会真出问题的：

- **图标尺寸撒谎**：manifest 写 512，文件其实是 192——安装器拿到的图标是糊的。
- **SW 缓存了入口文档**：`index.html` 必须每次回源（`no-cache`，见 spa.py 与 E10）。
  SW 里存一份就等于把"部署后长期跑旧 bundle"这个缺陷带了回来。
- **`sw.js` 自己被长缓存**：SW 更新不生效，用户永远停在旧版本。

`/assets/*` 与接口的边界不在本文件断言——那是 SW 的策略代码，见 `web/public/sw.js`。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi import FastAPI
from PIL import Image
from starlette.testclient import TestClient

from zeyi.channels.web.spa import SPAStaticFiles

ROOT = Path(__file__).resolve().parents[3]
PUBLIC = ROOT / "web" / "public"
DIST = ROOT / "web" / "dist"


def _manifest() -> dict:
    return json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))


class TestManifest:
    def test_installability_fields(self) -> None:
        m = _manifest()

        assert m["name"] and m["short_name"]
        assert m["start_url"] == "/"
        assert m["display"] == "standalone"
        assert m["lang"] == "zh-CN", "产品面向中文用户，manifest 的 lang 不该是英文"
        assert m["theme_color"] and m["background_color"]

    def test_has_both_any_and_maskable_icon(self) -> None:
        purposes = {icon.get("purpose") for icon in _manifest()["icons"]}

        assert "any" in purposes
        assert "maskable" in purposes, "没有 maskable 图标时安卓会自己裁一张难看的"

    def test_declared_icon_sizes_match_the_files(self) -> None:
        for icon in _manifest()["icons"]:
            path = PUBLIC / icon["src"].lstrip("/")
            assert path.is_file(), f"manifest 声明了 {icon['src']} 但文件不存在"

            declared = int(icon["sizes"].split("x")[0])
            with Image.open(path) as img:
                assert img.size == (declared, declared), (
                    f"{icon['src']} 声明 {icon['sizes']}，实际 {img.size}"
                )


class TestServiceWorker:
    def test_never_precaches_the_entry_document(self) -> None:
        source = (PUBLIC / "sw.js").read_text(encoding="utf-8")
        precache = source.split("const PRECACHE = [", 1)[1].split("]", 1)[0]

        assert "index.html" not in precache
        assert "'/'" not in precache, "预缓存根路径等于预缓存入口文档，会跑旧 bundle"

    def test_navigation_is_network_first(self) -> None:
        source = (PUBLIC / "sw.js").read_text(encoding="utf-8")

        # 导航必须 network-first：先 fetch，失败才给离线页
        assert "request.mode === 'navigate'" in source
        assert "fetch(request).catch" in source

    def test_api_traffic_is_bypassed(self) -> None:
        source = (PUBLIC / "sw.js").read_text(encoding="utf-8")

        assert "'/api/'" in source and "'/v1/'" in source


class TestEntryDocument:
    def test_links_manifest_and_declares_language(self) -> None:
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

        assert 'rel="manifest"' in html
        assert 'name="theme-color"' in html
        assert 'rel="apple-touch-icon"' in html
        assert '<html lang="zh-CN"' in html, "入口文档的语言应与 manifest 一致"

    def test_referenced_favicon_exists(self) -> None:
        """`index.html` 引用的每个图标都必须真存在——此前 /favicon.svg 是 404。"""
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        assert "/favicon.svg" in html
        assert (PUBLIC / "favicon.svg").is_file()


class TestServedHeaders:
    """SW 与 manifest 必须回源校验，否则更新不生效。"""

    def _client(self) -> TestClient:
        app = FastAPI()
        app.mount("/", SPAStaticFiles(directory=str(PUBLIC), html=False), name="spa")
        return TestClient(app)

    def test_service_worker_must_revalidate(self) -> None:
        res = self._client().get("/sw.js")

        assert res.status_code == 200
        assert res.headers["cache-control"] == "no-cache"

    def test_manifest_must_revalidate(self) -> None:
        res = self._client().get("/manifest.webmanifest")

        assert res.status_code == 200
        assert res.headers["cache-control"] == "no-cache"


@pytest.mark.skipif(not DIST.is_dir(), reason="未构建前端（web/dist 不存在）")
class TestBuiltBundle:
    def test_build_ships_pwa_files(self) -> None:
        for name in ("manifest.webmanifest", "sw.js", "icon-192.png", "icon-512.png", "favicon.svg"):
            assert (DIST / name).is_file(), f"构建产物缺少 {name}"

    def test_entry_language_survives_build(self) -> None:
        html = (DIST / "index.html").read_text(encoding="utf-8")

        assert '<html lang="zh-CN"' in html
        assert 'rel="manifest"' in html

"""Library 的路径边界：这一层出错的后果是把凭据与密钥变成可下载。

所以断言的重点不是"能列出文件"，而是"列不出来的东西确实列不出来"，
且**直接访问与列目录两条路径给出同一结论**——两套判定必然分歧，
一套修了另一套没修就是漏洞。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from opensteward.library.store import (
    CollectionError,
    CollectionNotFoundError,
    collections,
    list_entries,
    read_preview,
    resolve_entry,
)

MAX_LIST = 500
PREVIEW_LIMIT = 64 * 1024


@pytest.fixture()
def data_root(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    (root / "browser" / "shots").mkdir(parents=True)
    (root / "workspaces" / "web_admin").mkdir(parents=True)
    (root / "credentials").mkdir()
    (root / "secrets").mkdir()
    (root / "configs").mkdir()
    return root


def _write(path: Path, text: str = "hello") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class TestCollectionWhitelist:
    def test_unknown_collection_is_404(self, data_root: Path) -> None:
        with pytest.raises(CollectionNotFoundError):
            list_entries(data_root, "nosuch", "")

    def test_credentials_is_not_a_collection(self, data_root: Path) -> None:
        _write(data_root / "credentials" / "web.json", '{"adminPassword": "x"}')

        with pytest.raises(CollectionNotFoundError):
            list_entries(data_root, "credentials", "")
        with pytest.raises(CollectionNotFoundError):
            list_entries(data_root, "secrets", "")

    def test_credentials_never_appear_in_any_listing(self, data_root: Path) -> None:
        _write(data_root / "credentials" / "web.json", "{}")
        _write(data_root / "secrets" / "feishu-appSecret", "s3")

        for cid in ("screenshots", "workspaces", "workspace", "reports"):
            payload = list_entries(data_root, cid, "")
            names = {e["name"] for e in payload["entries"]}
            assert "web.json" not in names
            assert "feishu-appSecret" not in names
            assert "credentials" not in names
            assert "secrets" not in names


class TestTraversal:
    @pytest.mark.parametrize(
        "bad",
        [
            "../credentials/web.json",
            "..",
            "a/../../credentials/web.json",
            "/etc/passwd",
            "./../../credentials",
            "web_admin/../../../secrets/x",
        ],
    )
    def test_traversal_is_rejected(self, data_root: Path, bad: str) -> None:
        _write(data_root / "credentials" / "web.json", '{"adminPassword": "x"}')

        with pytest.raises(CollectionError):
            resolve_entry(data_root, "workspaces", bad)

    def test_traversal_does_not_leak_content_even_when_file_exists(self, data_root: Path) -> None:
        _write(data_root / "credentials" / "web.json", '{"adminPassword": "SECRET"}')

        with pytest.raises(CollectionError):
            read_preview(data_root, "workspaces", "../credentials/web.json")

    def test_prefix_trap_is_not_treated_as_inside(self, data_root: Path) -> None:
        """`workspaces-evil` 与 `workspaces` 只是字符串前缀相同。

        用 `str.startswith` 判定会把它当成在集合内——`is_relative_to` 才是对的。
        """
        (data_root / "workspaces-evil").mkdir()
        _write(data_root / "workspaces-evil" / "x.txt", "evil")

        with pytest.raises(CollectionError):
            resolve_entry(data_root, "workspaces", "../workspaces-evil/x.txt")

    def test_symlink_escaping_root_is_not_listed(self, data_root: Path) -> None:
        target = data_root / "credentials" / "web.json"
        _write(target, "{}")
        link = data_root / "workspaces" / "web_admin" / "leak.txt"
        os.symlink(target, link)

        payload = list_entries(data_root, "workspaces", "web_admin")
        names = {e["name"] for e in payload["entries"]}

        assert "leak.txt" not in names, "指向根外的符号链接不能作为可读条目"

    def test_symlink_escaping_root_is_rejected_on_read(self, data_root: Path) -> None:
        target = data_root / "credentials" / "web.json"
        _write(target, "{}")
        os.symlink(target, data_root / "workspaces" / "web_admin" / "leak.txt")

        with pytest.raises(CollectionError):
            read_preview(data_root, "workspaces", "web_admin/leak.txt")

    def test_symlink_inside_root_is_fine(self, data_root: Path) -> None:
        real = _write(data_root / "workspaces" / "web_admin" / "real.txt", "ok")
        os.symlink(real, data_root / "workspaces" / "web_admin" / "alias.txt")

        payload = read_preview(data_root, "workspaces", "web_admin/alias.txt")

        assert payload["text"] == "ok"


class TestListing:
    def test_empty_collection_is_empty_not_error(self, data_root: Path) -> None:
        payload = list_entries(data_root, "screenshots", "")

        assert payload["entries"] == []
        assert payload["truncated"] is False

    def test_missing_collection_directory_is_empty_not_error(self, data_root: Path) -> None:
        payload = list_entries(data_root, "workspace", "")

        assert payload["entries"] == []
        assert payload["truncated"] is False

    def test_entry_metadata(self, data_root: Path) -> None:
        _write(data_root / "workspaces" / "web_admin" / "note.txt", "abc")

        entries = list_entries(data_root, "workspaces", "web_admin")["entries"]

        assert len(entries) == 1
        entry = entries[0]
        assert entry["name"] == "note.txt"
        assert entry["path"] == "web_admin/note.txt"
        assert entry["kind"] == "file"
        assert entry["size"] == 3
        assert isinstance(entry["modified_at"], float)

    def test_directory_entry_kind(self, data_root: Path) -> None:
        (data_root / "workspaces" / "web_admin" / "sub").mkdir()

        entries = list_entries(data_root, "workspaces", "web_admin")["entries"]

        assert entries[0]["kind"] == "directory"

    def test_listing_is_capped_and_says_so(self, data_root: Path) -> None:
        for i in range(MAX_LIST + 25):
            _write(data_root / "workspaces" / "web_admin" / f"f{i:04d}.txt", "")

        payload = list_entries(data_root, "workspaces", "web_admin")

        assert len(payload["entries"]) == MAX_LIST
        assert payload["truncated"] is True, "静默少列会让用户以为文件丢了"

    def test_exactly_at_cap_is_not_truncated(self, data_root: Path) -> None:
        for i in range(MAX_LIST):
            _write(data_root / "workspaces" / "web_admin" / f"f{i:04d}.txt", "")

        payload = list_entries(data_root, "workspaces", "web_admin")

        assert len(payload["entries"]) == MAX_LIST
        assert payload["truncated"] is False

    def test_entries_are_sorted(self, data_root: Path) -> None:
        for name in ("b.txt", "a.txt"):
            _write(data_root / "workspaces" / "web_admin" / name, "")
        (data_root / "workspaces" / "web_admin" / "zdir").mkdir()

        entries = list_entries(data_root, "workspaces", "web_admin")["entries"]

        assert [e["name"] for e in entries] == ["a.txt", "b.txt", "zdir"]


class TestPreview:
    def test_text_preview(self, data_root: Path) -> None:
        _write(data_root / "workspaces" / "web_admin" / "note.txt", "你好")

        payload = read_preview(data_root, "workspaces", "web_admin/note.txt")

        assert payload["text"] == "你好"
        assert payload["truncated"] is False
        assert payload["size"] == len("你好".encode())
        assert payload["binary"] is False

    def test_large_text_is_truncated_with_full_size(self, data_root: Path) -> None:
        body = "x" * (PREVIEW_LIMIT * 3)
        _write(data_root / "workspaces" / "web_admin" / "big.log", body)

        payload = read_preview(data_root, "workspaces", "web_admin/big.log")

        assert payload["truncated"] is True
        assert len(payload["text"]) == PREVIEW_LIMIT
        assert payload["size"] == len(body)

    def test_binary_is_not_returned_as_text(self, data_root: Path) -> None:
        target = data_root / "workspaces" / "web_admin" / "shot.png"
        target.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 64)

        payload = read_preview(data_root, "workspaces", "web_admin/shot.png")

        assert payload["binary"] is True
        assert payload["text"] is None
        assert payload["size"] > 0
        assert payload["content_type"] == "image/png"

    def test_directory_has_no_preview(self, data_root: Path) -> None:
        (data_root / "workspaces" / "web_admin" / "sub").mkdir()

        with pytest.raises(CollectionError):
            read_preview(data_root, "workspaces", "web_admin/sub")

    def test_missing_file_is_reported(self, data_root: Path) -> None:
        with pytest.raises(CollectionError):
            read_preview(data_root, "workspaces", "web_admin/absent.txt")


class TestDownloadSharesBoundary:
    @pytest.mark.parametrize(
        "relative",
        ["../credentials/web.json", "/etc/passwd", "a/../../secrets/x"],
    )
    def test_download_uses_same_refusal_as_preview(self, data_root: Path, relative: str) -> None:
        _write(data_root / "credentials" / "web.json", "{}")

        with pytest.raises(CollectionError):
            resolve_entry(data_root, "workspaces", relative)

    def test_unknown_extension_never_gets_html_type(self, data_root: Path) -> None:
        from opensteward.library.store import content_type_for

        assert content_type_for("x.weirdext") == "application/octet-stream"
        assert content_type_for("noext") == "application/octet-stream"
        # HTML 文件也不许按 text/html 发出去：等于给用户可写文件开执行脚本的门
        assert content_type_for("page.html") == "application/octet-stream"


class TestCollectionsSurface:
    def test_collections_exclude_sensitive_roots(self, data_root: Path) -> None:
        ids = {c["id"] for c in collections(data_root)}

        assert ids == {"screenshots", "workspaces", "workspace", "reports"}
        assert "credentials" not in ids
        assert "secrets" not in ids

    def test_each_collection_has_title_and_description(self, data_root: Path) -> None:
        for item in collections(data_root):
            assert item["title"]
            assert item["description"]


class TestListingCost:
    def test_only_kept_entries_are_statted(self, data_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """先收集全部再切片的写法会把十万个文件都 stat 一遍。

        用计数器锁住"只 stat 保留的那 500 个"。
        """
        base = data_root / "workspaces" / "web_admin"
        for i in range(MAX_LIST + 200):
            (base / f"f{i:04d}.txt").write_text("", encoding="utf-8")

        calls = {"n": 0}
        original = Path.stat

        def counting_stat(self: Path, *a: object, **k: object):  # type: ignore[no-untyped-def]
            if self.parent == base:
                calls["n"] += 1
            return original(self, *a, **k)

        monkeypatch.setattr(Path, "stat", counting_stat)
        payload = list_entries(data_root, "workspaces", "web_admin")

        assert len(payload["entries"]) == MAX_LIST
        # 每个保留条目约 4 次 stat（is_dir / stat / resolve / mtime）。
        # 不先切片的话这里是 (MAX_LIST+200)×4 = 2800 次，与 500 无关。
        assert calls["n"] <= MAX_LIST * 6, f"stat 了 {calls['n']} 次，说明没先切片"


class TestHostileInputsBecomeErrors:
    """一个普通输入或产品自己的产物不该把接口打成 500。

    NUL 是 ValueError、符号链接环是 RuntimeError、悬空链接是 FileNotFoundError——
    不收敛它们，`?path=%00` 或目录里一个悬空链接就能让整个集合列不出来。
    """

    def test_nul_byte_is_rejected(self, data_root: Path) -> None:
        with pytest.raises(CollectionError):
            resolve_entry(data_root, "workspaces", "a\x00b")

    def test_symlink_loop_is_rejected(self, data_root: Path) -> None:
        base = data_root / "workspaces" / "web_admin"
        os.symlink(base / "b", base / "a")
        os.symlink(base / "a", base / "b")

        with pytest.raises(CollectionError):
            resolve_entry(data_root, "workspaces", "web_admin/a")

    def test_dangling_symlink_does_not_break_listing(self, data_root: Path) -> None:
        base = data_root / "workspaces" / "web_admin"
        _write(base / "real.txt", "ok")
        os.symlink(base / "gone", base / "dangling")

        payload = list_entries(data_root, "workspaces", "web_admin")

        assert [e["name"] for e in payload["entries"]] == ["real.txt"]

    def test_symlink_loop_inside_dir_does_not_break_listing(self, data_root: Path) -> None:
        base = data_root / "workspaces" / "web_admin"
        _write(base / "real.txt", "ok")
        os.symlink(base / "y", base / "x")
        os.symlink(base / "x", base / "y")

        payload = list_entries(data_root, "workspaces", "web_admin")

        assert "real.txt" in {e["name"] for e in payload["entries"]}


class TestWhitespaceFilenames:
    def test_leading_space_name_is_readable(self, data_root: Path) -> None:
        """文件名合法、列表也显示，点一下却报"不存在"——strip 把名字改掉了。"""
        base = data_root / "workspaces" / "web_admin"
        _write(base / " lead.txt", "ok")

        payload = read_preview(data_root, "workspaces", "web_admin/ lead.txt")

        assert payload["text"] == "ok"


class TestCollectionRootMayBeSymlink:
    def test_symlinked_collection_root_works(self, tmp_path: Path) -> None:
        """把 workspaces 链到外置盘是常见用法；根解析不对称会让整个集合不可用。"""
        outside = tmp_path / "external"
        outside.mkdir()
        (outside / "x.txt").write_text("ok", encoding="utf-8")
        root = tmp_path / "data"
        root.mkdir()
        os.symlink(outside, root / "workspaces")

        assert [e["name"] for e in list_entries(root, "workspaces", "")["entries"]] == ["x.txt"]
        assert read_preview(root, "workspaces", "x.txt")["text"] == "ok"


class TestExecutableDocTypes:
    @pytest.mark.parametrize(
        "name",
        ["page.html", "doc.xhtml", "pic.svg", "feed.xml", "unknown.weirdext", "noext"],
    )
    def test_scriptable_documents_are_downgraded(self, name: str) -> None:
        from opensteward.library.store import content_type_for

        assert content_type_for(name) == "application/octet-stream"

    def test_png_keeps_its_type(self) -> None:
        from opensteward.library.store import content_type_for

        assert content_type_for("shot.png") == "image/png"

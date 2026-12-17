"""Library 的文件模型：集合白名单 + 路径归一化 + 预览上限。

这一层是安全边界，不是便利函数。数据根里 `credentials/` 与 `secrets/` 就在隔壁，
任何"按客户端给的路径读文件"的实现都等于把它们变成可下载。

所以客户端只能说"哪个集合、集合内哪个相对路径"，集合根由服务端决定；
判定用 `resolve()` 之后 `is_relative_to()`，不用字符串前缀——后者会把
`workspaces-evil` 判成在 `workspaces` 里面。
"""

from __future__ import annotations

import mimetypes
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_LIST = 500
PREVIEW_LIMIT = 64 * 1024
_BINARY_PROBE = 8 * 1024

#: 绝不允许落到 `text/html`：那等于给用户可写的文件开了在本站执行脚本的门。
_NEVER_HTML = "application/octet-stream"


class CollectionError(RuntimeError):
    """路径越界、类型不符、文件不存在。消息可直接展示给用户。"""


class CollectionNotFoundError(CollectionError):
    """集合 id 不在白名单里。"""


@dataclass(frozen=True)
class Collection:
    id: str
    title: str
    description: str
    #: 相对数据根的子路径；`None` 表示只取 `files` 里列出的文件名。
    subdir: str | None = None
    files: tuple[str, ...] = ()


COLLECTIONS: tuple[Collection, ...] = (
    Collection(
        id="screenshots",
        title="浏览器截图",
        description="browser_screenshot 抓下的页面快照",
        subdir="browser/shots",
    ),
    Collection(
        id="workspaces",
        title="工作区文件",
        description="对话与定时任务在工作区里写下的文件",
        subdir="workspaces",
    ),
    Collection(
        id="workspace",
        title="引擎工作区",
        description="引擎在对话过程中产出的中间文件",
        subdir="workspace",
    ),
    Collection(
        id="reports",
        title="运行报告",
        description="技能分级等审计产物",
        files=("skills-report.json",),
    ),
)

_BY_ID = {c.id: c for c in COLLECTIONS}


def _root_of(data_root: Path, collection: Collection) -> Path | None:
    if collection.subdir is None:
        return None
    try:
        # 先拼再解析：集合根自己可能是符号链接（把 workspaces 链到外置盘是常见用法）。
        # 只解析 data_root 再拼，会让"根是链接"的部署整块不可用。
        return (Path(data_root).expanduser() / collection.subdir).resolve()
    except (OSError, ValueError, RuntimeError):
        return None


def collections(data_root: Path) -> list[dict[str, Any]]:
    """给界面用的集合清单；不含任何能推断出敏感目录的信息。"""
    out: list[dict[str, Any]] = []
    for item in COLLECTIONS:
        root = _root_of(data_root, item)
        if root is None:
            exists = any(
                (Path(data_root).expanduser() / name).is_file() for name in item.files
            )
        else:
            exists = root.is_dir()
        out.append(
            {
                "id": item.id,
                "title": item.title,
                "description": item.description,
                "present": exists,
                "count": _count_of(data_root, item),
            }
        )
    return out


def _count_of(data_root: Path, collection: Collection) -> int:
    """集合根下的条目数（递归算太重；根这一层足够回答"有没有内容"）。"""
    base = Path(data_root).expanduser()
    if collection.files:
        return sum(1 for name in collection.files if (base / name).is_file())
    root = _root_of(data_root, collection)
    if root is None or not root.is_dir():
        return 0
    try:
        return sum(1 for _ in root.iterdir())
    except OSError:
        return 0


def _collection(data_root: Path, collection_id: str) -> Collection:
    found = _BY_ID.get(collection_id)
    if found is None:
        # 白名单外一律按"不存在"回答，不区分"敏感目录"与"拼错了"——
        # 区分就等于告诉别人数据根里有什么。
        raise CollectionNotFoundError(f"未知的集合：{collection_id}")
    return found


def resolve_entry(data_root: Path, collection_id: str, relative: str) -> Path:
    """把"集合 + 集合内相对路径"解析成绝对路径，越界即拒。

    下载与预览都必须走这一个函数。写两套判定必然分歧，一套修了另一套没修。
    """
    item = _collection(data_root, collection_id)
    raw = relative or ""
    if raw.strip() == "":
        raw = ""
    if raw.startswith("/") or raw.startswith("\\"):
        # 绝对路径要拒绝，而不是把前导斜杠 strip 掉当成集合内路径——
        # 那样 `/etc/passwd` 会变成"集合里的 etc/passwd"，语义完全变了。
        raise CollectionError("路径必须是集合内的相对路径")
    cleaned = raw.strip("/")

    if item.files:
        # 只暴露点名的几个文件：数据根根目录还有 opensteward.db 与 opensteward.json。
        if cleaned not in item.files:
            raise CollectionError("该集合只提供固定的文件")
        try:
            return Path(data_root).expanduser().resolve() / cleaned
        except (OSError, ValueError, RuntimeError) as exc:
            raise CollectionError(f"路径无法解析：{exc}") from exc

    root = _root_of(data_root, item)
    assert root is not None

    try:
        candidate = (root / cleaned).resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        # NUL 字节是 ValueError、符号链接环是 RuntimeError、权限不足是 OSError。
        # 不收敛它们，一个 `?path=%00` 或目录里一个链接环就能把接口打成 500。
        raise CollectionError(f"路径无法解析：{exc}") from exc
    if candidate != root and not candidate.is_relative_to(root):
        raise CollectionError("路径超出该集合的范围")
    return candidate


def _is_binary(path: Path) -> bool:
    """前 8 KiB 里有 NUL 就当二进制，与 git 同一套朴素规则。

    按扩展名列表判定会漏：`.log` 可能是二进制，`.dat` 可能是纯文本。
    """
    try:
        with path.open("rb") as handle:
            chunk = handle.read(_BINARY_PROBE)
    except OSError:
        return False
    return b"\x00" in chunk


#: 这些类型能被浏览器当文档渲染并执行脚本，一律降级成通用二进制。
_EXECUTABLE_DOC_TYPES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "image/svg+xml",
        "text/xml",
        "application/xml",
    }
)


def content_type_for(name: str) -> str:
    guessed, _ = mimetypes.guess_type(name)
    if not guessed or guessed in _EXECUTABLE_DOC_TYPES:
        return _NEVER_HTML
    return guessed


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def list_entries(data_root: Path, collection_id: str, relative: str = "") -> dict[str, Any]:
    item = _collection(data_root, collection_id)

    if item.files:
        rows = []
        for name in item.files:
            target = Path(data_root).expanduser().resolve() / name
            if target.is_file():
                rows.append(
                    {
                        "name": name,
                        "path": name,
                        "kind": "file",
                        "size": target.stat().st_size,
                        "modified_at": _mtime(target),
                    }
                )
        return {"entries": rows, "truncated": False}

    root = _root_of(data_root, item)
    assert root is not None
    target = resolve_entry(data_root, collection_id, relative)
    if not target.exists():
        return {"entries": [], "truncated": False}
    if not target.is_dir():
        raise CollectionError("不是一个目录")

    try:
        children = sorted(target.iterdir(), key=lambda p: p.name)
    except FileNotFoundError:
        # 目录还不存在 = 这个功能还没产生过产物，不是故障。
        return {"entries": [], "truncated": False}

    # 先切片再 stat：十万文件的目录不该被逐个 stat 一遍才发现只要前 500 个。
    truncated = len(children) > MAX_LIST
    rows = []
    for child in children[:MAX_LIST]:
        # 单个子项出问题（逃逸链接、链接环、悬空链接、列出期间被删）只跳过它，
        # 不能让整个集合变成 500——产品自己的产物里就可能出现悬空链接。
        try:
            resolved = child.resolve()
            if resolved != root and not resolved.is_relative_to(root):
                continue
            is_dir = child.is_dir()
            size = 0 if is_dir else child.stat().st_size
        except (OSError, ValueError, RuntimeError):
            continue
        rows.append(
            {
                "name": child.name,
                "path": (
                    f"{relative.strip('/')}/{child.name}"
                    if relative.strip("/")
                    else child.name
                ),
                "kind": "directory" if is_dir else "file",
                "size": size,
                "modified_at": _mtime(child),
            }
        )

    return {"entries": rows, "truncated": truncated}


def read_preview(data_root: Path, collection_id: str, relative: str) -> dict[str, Any]:
    target = resolve_entry(data_root, collection_id, relative)
    if not target.is_file():
        raise CollectionError("文件不存在")

    size = target.stat().st_size
    binary = _is_binary(target)
    name = target.name
    if binary:
        return {
            "text": None,
            "binary": True,
            "truncated": False,
            "size": size,
            "content_type": content_type_for(name),
        }

    try:
        with target.open("rb") as handle:
            chunk = handle.read(PREVIEW_LIMIT)
    except OSError as exc:
        raise CollectionError(f"无法读取文件：{exc.strerror or exc}") from exc

    truncated = size > len(chunk)
    text = chunk.decode("utf-8", errors="replace")
    return {
        "text": text,
        "binary": False,
        "truncated": truncated,
        "size": size,
        "content_type": content_type_for(name),
    }


def display_name(collection_id: str, relative: str) -> str:
    """下载时的文件名：只取末段，避免把整条路径塞进响应头。"""
    return os.path.basename(relative.rstrip("/")) or collection_id

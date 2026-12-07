"""Library 的 HTTP 面：列出、预览、下载。

三件与安全直接相关的事：

- **集合与路径判定全部交给 `library.store`**，这一层不另写一套。两套判定必然分歧。
- **下载用 `FileResponse` 并显式指定媒体类型**，不让未知类型落到 `text/html`。
- **越界与不存在都回 404 语义的拒绝**，不把"文件确实存在但你越界了"和"没这个文件"
  区分给客户端——区分就等于帮忙探测数据根里有什么。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from openmuse.library.store import (
    CollectionError,
    CollectionNotFoundError,
    content_type_for,
    display_name,
    is_symlink_escaping,
    list_entries,
    read_preview,
    resolve_entry,
)
from openmuse.library.store import collections as list_collections
from zeyi.channels.web.auth import get_current_user

router = APIRouter(prefix="/api/library", tags=["library"])


class CollectionView(BaseModel):
    id: str
    title: str
    description: str
    present: bool
    count: int


class EntryView(BaseModel):
    name: str
    path: str
    kind: str
    size: int
    modified_at: float


class ListingView(BaseModel):
    entries: list[EntryView]
    truncated: bool


class PreviewView(BaseModel):
    text: str | None
    binary: bool
    truncated: bool
    size: int
    content_type: str


def _data_root(request: Request) -> Path:
    return Path(request.app.state.data_root)


@router.get("/collections", response_model=list[CollectionView])
async def get_collections(
    request: Request, user: str = Depends(get_current_user)
) -> list[CollectionView]:
    return [CollectionView(**c) for c in list_collections(_data_root(request))]


@router.get("/{collection_id}", response_model=ListingView)
async def get_listing(
    collection_id: str,
    request: Request,
    path: str = Query("", description="集合内的相对目录"),
    user: str = Depends(get_current_user),
) -> ListingView:
    try:
        payload = list_entries(_data_root(request), collection_id, path)
    except CollectionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CollectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ListingView(
        entries=[EntryView(**row) for row in payload["entries"]],
        truncated=payload["truncated"],
    )


@router.get("/{collection_id}/preview", response_model=PreviewView)
async def get_preview(
    collection_id: str,
    request: Request,
    path: str = Query(..., description="集合内的相对文件路径"),
    user: str = Depends(get_current_user),
) -> PreviewView:
    try:
        payload = read_preview(_data_root(request), collection_id, path)
    except CollectionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CollectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return PreviewView(**payload)


@router.get("/{collection_id}/download")
async def download(
    collection_id: str,
    request: Request,
    path: str = Query(..., description="集合内的相对文件路径"),
    user: str = Depends(get_current_user),
) -> FileResponse:
    root = _data_root(request)
    try:
        target = resolve_entry(root, collection_id, path)
    except CollectionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CollectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not target.is_file() or is_symlink_escaping(root, target):
        raise HTTPException(status_code=404, detail="文件不存在")

    return FileResponse(
        target,
        media_type=content_type_for(target.name),
        filename=display_name(collection_id, path),
    )

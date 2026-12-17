"""搜索接口：按关键词找消息。

两条纪律：

- **只搜得到自己的消息。** 索引里存了 `session_key`，查询时按 `web:{owner}:` 过滤；
  不带过滤的搜索在多用户部署里等于让 A 读到 B 的对话。
- **搜不到就是空结果，不是错误。** 语法问题、索引还没建、关键词不存在都返回空列表。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from opensteward.search.index import RESULT_LIMIT, SearchIndex
from opensteward.search.sync import sync
from zeyi.channels.web.auth import get_current_user

router = APIRouter(prefix="/api/search", tags=["search"])


class HitView(BaseModel):
    session_id: str
    session_key: str
    entry_id: str
    role: str
    timestamp: str
    snippet: str


class SearchView(BaseModel):
    hits: list[HitView]
    truncated: bool
    #: 索引还没补完（库很大时首次使用会经历这个阶段）。
    indexing_pending: bool = False


def _index(request: Request) -> SearchIndex:
    return SearchIndex(Path(request.app.state.search_db))


@router.get("", response_model=SearchView)
async def search(
    request: Request,
    q: str = Query("", description="关键词"),
    limit: int = Query(RESULT_LIMIT, ge=1, le=RESULT_LIMIT),
    user: str = Depends(get_current_user),
) -> SearchView:
    index = _index(request)
    # 每次查询先把还没进索引的消息补上：否则用户刚说完的话搜不到，
    # 看起来就像搜索坏了。
    synced = sync(index, Path(request.app.state.sessions_db), limit=200)
    # 归属由 SQL 下推（`web:{user}:` 前缀比较，与引擎侧口径一致）。
    # fail-closed：没有该前缀的会话一律不返回。
    hits = index.search(q, limit=limit + 1, owner=user)
    return SearchView(
        hits=[HitView(**h.__dict__) for h in hits[:limit]],
        truncated=len(hits) > limit,
        indexing_pending=not synced.done,
    )

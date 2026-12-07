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

from openmuse.search.index import RESULT_LIMIT, SearchIndex
from openmuse.search.sync import sync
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


def _index(request: Request) -> SearchIndex:
    return SearchIndex(Path(request.app.state.search_db))


def _owner_of(session_key: str) -> str | None:
    """`web:{owner}:...` → owner；非 web 会话没有可归属的用户。"""
    parts = session_key.split(":")
    if len(parts) >= 2 and parts[0] == "web":
        return parts[1]
    return None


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
    sync(index, Path(request.app.state.sessions_db), limit=200)
    hits = index.search(q, limit=limit * 4)
    # fail-closed：只给明确属于当前用户的会话。没有 `web:{user}:` 前缀的旧会话
    # 不在这里露出来——"没归属"不等于"所有人都能看"。
    mine = [h for h in hits if _owner_of(h.session_key) == user]
    return SearchView(
        hits=[HitView(**h.__dict__) for h in mine[:limit]],
        truncated=len(mine) > limit,
    )

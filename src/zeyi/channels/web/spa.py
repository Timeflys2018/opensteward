from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

#: Vite 产出的 `assets/*` 文件名带内容哈希，内容变了文件名就变，可以长期不可变缓存。
_IMMUTABLE_PREFIX = "assets/"
_IMMUTABLE_CACHE = "public, max-age=31536000, immutable"

#: 入口文档必须每次回源校验：它决定加载哪一个带哈希的 bundle。
#: 若放任浏览器按启发式缓存 `index.html`，部署后用户会长时间停留在旧 bundle 上。
_REVALIDATE_CACHE = "no-cache"


class SPAStaticFiles(StaticFiles):
    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1000})
            return
        await super().__call__(scope, receive, send)

    async def get_response(self, path: str, scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException:
            response = await super().get_response("index.html", scope)
            path = "index.html"
        _apply_cache_policy(response, path)
        return response


def _apply_cache_policy(response: Response, path: str) -> None:
    if path.startswith(_IMMUTABLE_PREFIX):
        response.headers["cache-control"] = _IMMUTABLE_CACHE
    else:
        response.headers["cache-control"] = _REVALIDATE_CACHE

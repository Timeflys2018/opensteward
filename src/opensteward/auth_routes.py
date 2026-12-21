"""首次设置管理员账号的接口。

登录页先问 `GET /api/auth/setup`：`needs_setup` 为真时显示「创建管理员账号」。
`POST /api/auth/setup` 只在尚未指定过凭据时成功（否则 409）；写完后立刻把运行中的
登录账号与所有者切换成新的用户名——不必重启。设置过一次以后，这个匿名接口不能
被用来重置已有账号。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from opensteward.config_write import ConfigWriteError, write_patch
from opensteward.credentials import (
    AlreadyConfiguredError,
    Credentials,
    InvalidAdminCredentialsError,
    complete_setup,
    needs_setup,
    sync_admin_users,
    validate_admin_password,
    validate_admin_username,
)
from zeyi.channels.web.passwords import is_password_hash
from zeyi.infra.settings import Settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SetupStatus(BaseModel):
    needs_setup: bool


class SetupRequest(BaseModel):
    user_id: str
    password: str


class SetupResponse(BaseModel):
    ok: bool = True
    user_id: str


def _settings(request: Request) -> Settings:
    settings: Settings | None = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(status_code=503, detail="配置尚未加载")
    return settings


@router.get("/setup")
async def get_setup_status(request: Request) -> SetupStatus:
    return SetupStatus(needs_setup=needs_setup(_settings(request)))


@router.post("/setup")
async def post_setup(body: SetupRequest, request: Request) -> SetupResponse:
    settings = _settings(request)
    try:
        username = validate_admin_username(body.user_id)
        validate_admin_password(body.password)
    except InvalidAdminCredentialsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not needs_setup(settings):
        raise HTTPException(status_code=409, detail="管理员账号已经设置过了")

    _rewrite_owner_user_ids(request, settings, new_username=username)

    try:
        creds = complete_setup(settings, username=username, password=body.password)
    except AlreadyConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidAdminCredentialsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _apply_live(request.app, settings, creds)
    return SetupResponse(ok=True, user_id=creds.admin_user)


def _managed_user_id(settings: Settings) -> str | None:
    """凭据库管的那个账号（口令是摘要）；`needs_setup` 通过时它是唯一的网页账号。"""
    for user in settings.channels.web.users:
        if is_password_hash(user.password):
            return user.id
    return None


def _rewrite_owner_user_ids(request: Request, settings: Settings, *, new_username: str) -> None:
    """配置显式写了 `owner.webUserIds` 时，改名要同步写回——否则下次启动引用旧账号会拒启。"""
    ids = list(settings.owner.web_user_ids)
    old_id = _managed_user_id(settings)
    if not ids or old_id is None or old_id not in ids:
        return
    updated = [new_username if uid == old_id else uid for uid in ids]
    config_path = getattr(request.app.state, "config_path", None)
    if config_path is None:
        raise HTTPException(status_code=500, detail="无法定位配置文件，未修改账号")
    try:
        write_patch(config_path, {"owner.webUserIds": updated})
    except ConfigWriteError as exc:
        raise HTTPException(status_code=500, detail=f"无法写入配置文件：{exc}") from exc
    settings.owner.web_user_ids = updated


def _apply_live(app: object, settings: Settings, creds: Credentials) -> None:
    """让当前进程立刻认新账号：登录账号与「所有者」都换成新的用户名。"""
    web = settings.channels.web
    web.users = sync_admin_users(web.users, creds)

    state = getattr(app, "state", None)
    owner = getattr(state, "owner", None)
    setter = getattr(owner, "set_web_user_ids", None)
    if setter is not None:
        setter(frozenset({creds.admin_user}))

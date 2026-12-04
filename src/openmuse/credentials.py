"""首次启动的凭据：随机生成、原子写入、最后收紧权限。

顺序是有讲究的，两处都不能反：

- **先判内容、后收紧权限**。以临时文件替换后，新文件的权限是 umask 默认值；若先 chmod
  再替换，0600 会被替换掉，漏洞复活。
- **写入必须走临时文件 + rename**。原地 `open(path, "w")` 会**穿过符号链接**：本地有人
  把 `web.json` 链到任意文件，一次"重生成密钥"就写坏了目标。rename 换的是目录项本身。
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from zeyi.infra.settings import Settings

logger = logging.getLogger(__name__)

PUBLIC_JWT_LITERAL = "change-me-in-production"
PUBLIC_PASSWORDS = frozenset({"", "changeme"})

_CREDENTIALS_SUBPATH = Path("credentials") / "web.json"

JWT_SECRET_BYTES = 48
ADMIN_PASSWORD_BYTES = 24


class CredentialsError(RuntimeError):
    """凭据无法生成或无法收紧权限。消息里不得含密钥内容。"""


@dataclass(frozen=True)
class Credentials:
    jwt_secret: str = field(repr=False)
    admin_password: str = field(repr=False)


def credentials_path(settings: Settings) -> Path:
    return Path(settings.data_root).expanduser() / _CREDENTIALS_SUBPATH


def ensure_credentials(settings: Settings) -> Credentials:
    """确保数据根下有一份可用的 web 凭据，并返回它。"""
    path = credentials_path(settings)
    stored = _read_existing(path)

    jwt_secret = str(stored.get("jwtSecret") or "")
    admin_password = str(stored.get("adminPassword") or "")

    if _needs_regeneration(jwt_secret, admin_password):
        jwt_secret = secrets.token_urlsafe(JWT_SECRET_BYTES)
        admin_password = secrets.token_urlsafe(ADMIN_PASSWORD_BYTES)
        _write_atomic(path, {"jwtSecret": jwt_secret, "adminPassword": admin_password})
        logger.info("已生成新的 web 凭据：%s", path)

    _restrict_permissions(path)
    return Credentials(jwt_secret=jwt_secret, admin_password=admin_password)


def _needs_regeneration(jwt_secret: str, admin_password: str) -> bool:
    return (
        not jwt_secret
        or jwt_secret == PUBLIC_JWT_LITERAL
        or admin_password in PUBLIC_PASSWORDS
    )


def _read_existing(path: Path) -> dict[str, object]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise CredentialsError(f"无法读取凭据文件 {path}: {exc.strerror or exc}") from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("凭据文件 %s 不是合法 JSON，将重新生成", path)
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _write_atomic(path: Path, payload: dict[str, str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CredentialsError(
            f"无法创建凭据目录 {path.parent}: {exc.strerror or exc}"
        ) from exc

    temp_path: Path | None = None
    try:
        fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".web-", suffix=".tmp")
        temp_path = Path(temp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        raise CredentialsError(
            f"无法写入凭据文件 {path}: {exc.strerror or exc}"
        ) from exc
    finally:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                logger.debug("临时凭据文件清理失败: %s", temp_path, exc_info=True)


def _restrict_permissions(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        raise CredentialsError(
            f"无法把凭据文件权限收紧到 0600（{path}）: {exc.strerror or exc}"
        ) from exc


__all__ = [
    "ADMIN_PASSWORD_BYTES",
    "Credentials",
    "CredentialsError",
    "JWT_SECRET_BYTES",
    "PUBLIC_JWT_LITERAL",
    "PUBLIC_PASSWORDS",
    "credentials_path",
    "apply_credentials",
    "ensure_credentials",
]


def apply_credentials(settings: Settings) -> Credentials:
    """确保凭据存在，并把仍处于公开字面量的配置项换成生成值。

    返回的 ``Credentials`` 只用于启动日志里提示"已生成/已复用"，不打印内容。
    """
    creds = ensure_credentials(settings)

    web = settings.channels.web
    if web.jwt_secret == PUBLIC_JWT_LITERAL or not web.jwt_secret:
        web.jwt_secret = creds.jwt_secret

    for user in web.users:
        if user.password in PUBLIC_PASSWORDS:
            user.password = creds.admin_password

    return creds

"""首次启动的凭据：随机生成或由用户设置，摘要落盘、原子写入、最后收紧权限。

顺序是有讲究的，两处都不能反：

- **先判内容、后收紧权限**。以临时文件替换后，新文件的权限是 umask 默认值；若先 chmod
  再替换，0600 会被替换掉，漏洞复活。
- **写入必须走临时文件 + rename**。原地 `open(path, "w")` 会**穿过符号链接**：本地有人
  把 `web.json` 链到任意文件，一次"重生成密钥"就写坏了目标。rename 换的是目录项本身。

口令只以 PBKDF2 摘要落盘（`passwordHash`），明文只在"本次刚生成随机口令"时存在内存里，
用来向终端打印一次。旧格式文件里的明文 `adminPassword` 读到即升级成摘要。
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from zeyi.channels.web.passwords import hash_password, is_password_hash
from zeyi.infra.settings import Settings, WebUserConfig

logger = logging.getLogger(__name__)

PUBLIC_JWT_LITERAL = "change-me-in-production"
PUBLIC_PASSWORDS = frozenset({"", "changeme"})

ADMIN_USER_ENV_VAR = "OPENSTEWARD_ADMIN_USER"
ADMIN_PASSWORD_ENV_VAR = "OPENSTEWARD_ADMIN_PASSWORD"

MIN_PASSWORD_LENGTH = 8
MAX_USERNAME_LENGTH = 64

#: 首次启动随机生成、尚未被用户改过。
SOURCE_GENERATED = "generated"
#: 用户在首次设置页或 `opensteward credentials set` 里自己设的。
SOURCE_CHOSEN = "chosen"
#: 首次启动时取自 OPENSTEWARD_ADMIN_USER / OPENSTEWARD_ADMIN_PASSWORD。
SOURCE_ENV = "env"
_SOURCES = frozenset({SOURCE_GENERATED, SOURCE_CHOSEN, SOURCE_ENV})

_CREDENTIALS_SUBPATH = Path("credentials") / "web.json"

JWT_SECRET_BYTES = 48
ADMIN_PASSWORD_BYTES = 24

_ADMIN_ROLE = "admin"
_ADMIN_TIER = "approval"

_SETUP_LOCK = threading.Lock()


class CredentialsError(RuntimeError):
    """凭据无法生成或无法收紧权限。消息里不得含密钥内容。"""


class InvalidAdminCredentialsError(CredentialsError):
    """用户名或口令不合规；消息可以直接展示给用户。"""


class AlreadyConfiguredError(CredentialsError):
    """首次设置接口在已经设置过账号之后被调用。"""


@dataclass(frozen=True)
class Credentials:
    jwt_secret: str = field(repr=False)
    admin_user: str
    password_hash: str = field(repr=False)
    source: str = SOURCE_GENERATED
    #: 只在"本次调用里刚生成"的随机口令上有值；之后再也拿不回明文。
    admin_password: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class AdminSummary:
    """只读地描述数据根里的管理员凭据（不含任何密钥内容）。"""

    path: Path
    username: str | None
    source: str | None

    @property
    def initialized(self) -> bool:
        return self.username is not None


def credentials_path(settings: Settings) -> Path:
    return Path(settings.data_root).expanduser() / _CREDENTIALS_SUBPATH


def ensure_credentials(settings: Settings) -> Credentials:
    """确保数据根下有一份可用的 web 凭据，并返回它。"""
    path = credentials_path(settings)
    raw = _read_existing(path)
    creds = _from_stored(raw)

    if creds is None:
        creds = _create_fresh(raw)
    if raw != _payload(creds):
        _write_atomic(path, _payload(creds))
        logger.info("已写入 web 凭据：%s", path)
        if (
            creds.source == SOURCE_GENERATED
            and creds.admin_password is not None
            and not _has_configured_users(settings)
        ):
            print(first_boot_message(creds, settings), flush=True)

    _restrict_permissions(path)
    return creds


def apply_credentials(settings: Settings) -> Credentials:
    """确保凭据存在，并把仍处于公开字面量的配置项换成摘要/生成值。

    返回的 ``Credentials`` 只用于启动日志里提示"已生成/已复用"，不打印内容。
    """
    creds = ensure_credentials(settings)

    web = settings.channels.web
    if web.jwt_secret == PUBLIC_JWT_LITERAL or not web.jwt_secret:
        web.jwt_secret = creds.jwt_secret

    web.users = sync_admin_users(web.users, creds)
    return creds


def sync_admin_users(users: list[WebUserConfig], creds: Credentials) -> list[WebUserConfig]:
    """配置里写实的账号优先；只有占位账号（或没有账号）时用凭据库里的主账号。

    占位账号（口令仍是 ``changeme`` / 空）不是真账号，直接丢弃——否则改过用户名后
    旧的 ``admin`` 占位会拿到新口令，变成两个同口令的账号。
    """
    real = [user for user in users if _is_configured_user(user)]
    if real:
        return real
    return [_admin_user(creds)]


def needs_setup(settings: Settings) -> bool:
    """首次设置页是否应该出现：没人自己设过账号，且配置里没有写实的账号。"""
    if _has_configured_users(settings):
        return False
    creds = _from_stored(_read_existing(credentials_path(settings)))
    if creds is None:
        return True
    return creds.source == SOURCE_GENERATED


def complete_setup(settings: Settings, *, username: str, password: str) -> Credentials:
    """首次设置页提交：只在尚未指定过凭据时允许，否则抛 ``AlreadyConfiguredError``。"""
    username = validate_admin_username(username)
    password = validate_admin_password(password)
    with _SETUP_LOCK:
        path = credentials_path(settings)
        existing = _from_stored(_read_existing(path))
        if existing is not None and existing.source != SOURCE_GENERATED:
            raise AlreadyConfiguredError(
                "管理员账号已经设置过了；如需修改请运行 `opensteward credentials set`"
            )
        return _write_chosen(path, existing, username=username, password=password)


def set_admin_credentials(settings: Settings, *, username: str, password: str) -> Credentials:
    """无条件写入新的管理员账号与口令（`opensteward credentials set`）。"""
    username = validate_admin_username(username)
    password = validate_admin_password(password)
    with _SETUP_LOCK:
        path = credentials_path(settings)
        existing = _from_stored(_read_existing(path))
        return _write_chosen(path, existing, username=username, password=password)


def admin_summary(settings: Settings) -> AdminSummary:
    """只读地查看当前管理员账号；不创建、不改写凭据文件。"""
    path = credentials_path(settings)
    creds = _from_stored(_read_existing(path))
    if creds is None:
        return AdminSummary(path=path, username=None, source=None)
    return AdminSummary(path=path, username=creds.admin_user, source=creds.source)


def validate_admin_username(username: str) -> str:
    if not isinstance(username, str):
        raise InvalidAdminCredentialsError("用户名必须是字符串")
    if not username:
        raise InvalidAdminCredentialsError("用户名不能为空")
    if username != username.strip():
        raise InvalidAdminCredentialsError("用户名不得以空白开头或结尾")
    if len(username) > MAX_USERNAME_LENGTH:
        raise InvalidAdminCredentialsError(f"用户名最长 {MAX_USERNAME_LENGTH} 个字符")
    if ":" in username or any(ch.isspace() for ch in username):
        raise InvalidAdminCredentialsError("用户名不得包含冒号或空白字符")
    return username


def validate_admin_password(password: str) -> str:
    if not isinstance(password, str) or not password.strip():
        raise InvalidAdminCredentialsError("密码不能为空")
    if password in PUBLIC_PASSWORDS:
        raise InvalidAdminCredentialsError("密码过于简单，请换一个")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidAdminCredentialsError(f"密码至少需要 {MIN_PASSWORD_LENGTH} 个字符")
    return password


def first_boot_message(creds: Credentials, settings: Settings) -> str:
    """首次生成随机口令时打印到终端的一段文字（只在这一次能拿到明文）。"""
    host = settings.server.host
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    lines = [
        "",
        "=" * 62,
        "OpenSteward 首次启动：已生成临时管理员账号。",
        f"  地址:   http://{host}:{settings.server.port}",
        f"  用户名: {creds.admin_user}",
        f"  密码:   {creds.admin_password or ''}",
        "打开页面按提示创建自己的账号，或运行 `opensteward credentials set` 修改。",
        "=" * 62,
        "",
    ]
    return "\n".join(lines)


def _is_configured_user(user: WebUserConfig) -> bool:
    """配置里写实的账号（口令是明文且不是占位字面量，或由别处写死的摘要）。"""
    return user.password not in PUBLIC_PASSWORDS and not is_password_hash(user.password)


def _has_configured_users(settings: Settings) -> bool:
    return any(_is_configured_user(user) for user in settings.channels.web.users)


def _admin_user(creds: Credentials) -> WebUserConfig:
    return WebUserConfig(
        id=creds.admin_user,
        password=creds.password_hash,
        role=_ADMIN_ROLE,
        tier_default=_ADMIN_TIER,
    )


def _write_chosen(
    path: Path, existing: Credentials | None, *, username: str, password: str
) -> Credentials:
    jwt_secret = (
        existing.jwt_secret
        if existing is not None
        else secrets.token_urlsafe(JWT_SECRET_BYTES)
    )
    creds = Credentials(
        jwt_secret=jwt_secret,
        admin_user=username,
        password_hash=hash_password(password),
        source=SOURCE_CHOSEN,
    )
    _write_atomic(path, _payload(creds))
    logger.info("已写入管理员凭据：%s（用户 %s）", path, username)
    _restrict_permissions(path)
    return creds


def _payload(creds: Credentials) -> dict[str, str]:
    return {
        "jwtSecret": creds.jwt_secret,
        "adminUser": creds.admin_user,
        "passwordHash": creds.password_hash,
        "source": creds.source,
    }


def _valid_jwt(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value != PUBLIC_JWT_LITERAL


def _from_stored(raw: dict[str, object]) -> Credentials | None:
    """把磁盘内容解析成可用的 ``Credentials``；缺失或损坏返回 ``None``（需要重建）。"""
    jwt_secret = raw.get("jwtSecret")
    if not _valid_jwt(jwt_secret):
        return None

    admin_user = raw.get("adminUser")
    username = admin_user if isinstance(admin_user, str) and admin_user else "admin"

    password_hash = raw.get("passwordHash")
    if isinstance(password_hash, str) and is_password_hash(password_hash):
        source = raw.get("source")
        return Credentials(
            jwt_secret=str(jwt_secret),
            admin_user=username,
            password_hash=password_hash,
            source=source if isinstance(source, str) and source in _SOURCES else SOURCE_CHOSEN,
        )

    # 旧格式：明文 adminPassword。非占位值升级为摘要；占位值视为没有可用口令。
    legacy = raw.get("adminPassword")
    if isinstance(legacy, str) and legacy and legacy not in PUBLIC_PASSWORDS:
        return Credentials(
            jwt_secret=str(jwt_secret),
            admin_user=username,
            password_hash=hash_password(legacy),
            source=SOURCE_CHOSEN,
        )
    return None


def _create_fresh(raw: dict[str, object]) -> Credentials:
    stored_jwt = raw.get("jwtSecret")
    jwt_secret = (
        str(stored_jwt)
        if _valid_jwt(stored_jwt)
        else secrets.token_urlsafe(JWT_SECRET_BYTES)
    )

    env_password = os.environ.get(ADMIN_PASSWORD_ENV_VAR)
    if env_password:
        username = validate_admin_username(os.environ.get(ADMIN_USER_ENV_VAR) or "admin")
        password = validate_admin_password(env_password)
        return Credentials(
            jwt_secret=jwt_secret,
            admin_user=username,
            password_hash=hash_password(password),
            source=SOURCE_ENV,
        )
    if os.environ.get(ADMIN_USER_ENV_VAR):
        logger.warning(
            "%s 已设置但 %s 未设置，忽略该用户名",
            ADMIN_USER_ENV_VAR,
            ADMIN_PASSWORD_ENV_VAR,
        )

    password = secrets.token_urlsafe(ADMIN_PASSWORD_BYTES)
    return Credentials(
        jwt_secret=jwt_secret,
        admin_user="admin",
        password_hash=hash_password(password),
        source=SOURCE_GENERATED,
        admin_password=password,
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
    "ADMIN_PASSWORD_ENV_VAR",
    "ADMIN_USER_ENV_VAR",
    "AdminSummary",
    "AlreadyConfiguredError",
    "Credentials",
    "CredentialsError",
    "InvalidAdminCredentialsError",
    "JWT_SECRET_BYTES",
    "MIN_PASSWORD_LENGTH",
    "PUBLIC_JWT_LITERAL",
    "PUBLIC_PASSWORDS",
    "SOURCE_CHOSEN",
    "SOURCE_ENV",
    "SOURCE_GENERATED",
    "admin_summary",
    "apply_credentials",
    "complete_setup",
    "credentials_path",
    "ensure_credentials",
    "first_boot_message",
    "needs_setup",
    "set_admin_credentials",
    "sync_admin_users",
    "validate_admin_password",
    "validate_admin_username",
]

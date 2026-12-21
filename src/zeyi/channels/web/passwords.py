"""口令摘要：落盘的是不可逆的 PBKDF2-SHA256 摘要，登录校验同时认旧明文。

格式：``pbkdf2_sha256$<迭代次数>$<salt base64>$<digest base64>``。
同一口令每次摘要都不同（随机 salt），比较用常量时间。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 200_000
SALT_BYTES = 16
_PREFIX = f"{ALGORITHM}$"


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    """把口令变成可安全落盘的摘要串。"""
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"{_PREFIX}{ITERATIONS}${_b64encode(salt)}${_b64encode(digest)}"


def is_password_hash(value: str) -> bool:
    """是否为本模块写出的摘要格式（旧明文配置返回 False）。"""
    return isinstance(value, str) and value.startswith(_PREFIX)


def verify_password(stored: str, candidate: str) -> bool:
    """校验候选口令。

    ``stored`` 是摘要时按摘要验；否则按旧明文做常量时间比较（兼容直接写在
    配置 ``channels.web.users`` 里的账号）。空值与格式损坏的摘要一律不通过。
    """
    if not isinstance(stored, str) or not stored or not isinstance(candidate, str):
        return False
    if not is_password_hash(stored):
        return hmac.compare_digest(stored.encode("utf-8"), candidate.encode("utf-8"))

    parts = stored.split("$")
    if len(parts) != 4:
        return False
    _algo, iterations_text, salt_text, digest_text = parts
    try:
        iterations = int(iterations_text)
        salt = _b64decode(salt_text)
        expected = _b64decode(digest_text)
    except (ValueError, binascii.Error):
        return False
    if iterations <= 0 or not salt or not expected:
        return False

    actual = hashlib.pbkdf2_hmac("sha256", candidate.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)

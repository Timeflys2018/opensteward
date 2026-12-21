"""登录口令的存储与校验：落盘的是不可逆摘要，登录路由认它。

界面里设置的口令不能以明文写进数据根；但旧配置（`channels.web.users` 里直接写明文）
和旧凭据文件必须继续能用。两个方向的判定都在这组测试里。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from zeyi.channels.web.auth_routes import auth_router
from zeyi.channels.web.passwords import hash_password, is_password_hash, verify_password
from zeyi.infra.settings import WebSettings, WebUserConfig


class TestHashPassword:
    def test_hash_does_not_contain_the_plaintext(self) -> None:
        hashed = hash_password("correct horse battery")

        assert "correct horse battery" not in hashed

    def test_hash_verifies_the_same_password(self) -> None:
        hashed = hash_password("correct horse battery")

        assert verify_password(hashed, "correct horse battery")

    def test_hash_rejects_a_different_password(self) -> None:
        hashed = hash_password("correct horse battery")

        assert not verify_password(hashed, "wrong horse battery")

    def test_same_password_hashes_differently(self) -> None:
        assert hash_password("same-password") != hash_password("same-password")

    def test_hash_is_recognised(self) -> None:
        assert is_password_hash(hash_password("some-password"))
        assert not is_password_hash("plaintext-password")
        assert not is_password_hash("")

    def test_malformed_stored_hash_never_verifies(self) -> None:
        assert not verify_password("pbkdf2_sha256$not-a-number$x$y", "anything")
        assert not verify_password("pbkdf2_sha256$1000$onlythree", "anything")

    def test_legacy_plaintext_still_verifies(self) -> None:
        assert verify_password("my-old-password", "my-old-password")
        assert not verify_password("my-old-password", "other")

    def test_empty_stored_value_never_verifies(self) -> None:
        assert not verify_password("", "")
        assert not verify_password("", "anything")


def _client(password: str) -> TestClient:
    app = FastAPI()
    app.state.web_settings = WebSettings(
        jwt_secret="s" * 40,
        users=[WebUserConfig(id="alice", password=password, role="admin")],
    )
    app.include_router(auth_router)
    return TestClient(app)


class TestLoginWithHashedPassword:
    def test_hashed_password_can_log_in(self) -> None:
        client = _client(hash_password("my-pass-123"))

        response = client.post(
            "/api/auth/token", json={"user_id": "alice", "password": "my-pass-123"}
        )

        assert response.status_code == 200
        assert response.json()["user_id"] == "alice"

    def test_hashed_password_rejects_wrong_password(self) -> None:
        client = _client(hash_password("my-pass-123"))

        response = client.post(
            "/api/auth/token", json={"user_id": "alice", "password": "not-my-pass-123"}
        )

        assert response.status_code == 401

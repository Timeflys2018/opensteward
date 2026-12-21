"""首次启动安全：默认不可被局域网利用；口令可以自己设。

三条底线：
- 默认只监听回环。
- 凭据首次生成；**顺序固定**是先判定内容（是公开字面量就重生成）、最后收紧到 0600。
  顺序颠倒会让漏洞复活：以临时文件替换后权限是 umask 默认值。
- 默认权限档不得是全放行。

口令自己设：浏览器首次设置页 / `opensteward credentials set` / 环境变量三种入口，
落盘的永远是摘要而不是明文；旧文件里的明文 `adminPassword` 读到时升级成摘要。
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from opensteward.credentials import (
    AlreadyConfiguredError,
    CredentialsError,
    InvalidAdminCredentialsError,
    apply_credentials,
    complete_setup,
    ensure_credentials,
    needs_setup,
    set_admin_credentials,
)
from zeyi.channels.web.passwords import is_password_hash, verify_password
from zeyi.infra.settings import Settings

PUBLIC_JWT = "change-me-in-production"
PUBLIC_PASSWORD = "changeme"


def _settings(root: Path, **web: object) -> Settings:
    payload: dict[str, object] = {"dataRoot": str(root)}
    if web:
        payload["channels"] = {"web": dict(web)}
    return Settings.model_validate(payload)


def _real_user_settings(root: Path) -> Settings:
    return _settings(
        root,
        users=[{"id": "bob", "password": "bob-own-secret", "role": "admin"}],
    )


def _cred_file(root: Path) -> Path:
    return root / "credentials" / "web.json"


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture(autouse=True)
def _no_admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENSTEWARD_ADMIN_USER", raising=False)
    monkeypatch.delenv("OPENSTEWARD_ADMIN_PASSWORD", raising=False)


class TestLoopbackDefault:
    def test_server_host_defaults_to_loopback(self) -> None:
        assert Settings().server.host == "127.0.0.1"

    def test_default_tier_is_not_full_access(self) -> None:
        user = Settings().channels.web.users[0]
        assert user.tier_default != "yolo", "默认管理员档位不得是全放行"


class TestCredentialsGenerated:
    def test_first_boot_creates_the_file(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        root.mkdir()

        creds = ensure_credentials(_settings(root))

        assert _cred_file(root).is_file()
        assert creds.jwt_secret and creds.admin_password

    def test_generated_values_are_random(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        root.mkdir()

        creds = ensure_credentials(_settings(root))

        assert creds.jwt_secret != PUBLIC_JWT
        assert creds.admin_password != PUBLIC_PASSWORD
        assert len(creds.jwt_secret) >= 32
        assert len(creds.admin_password) >= 16

    def test_file_permission_is_0600(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        root.mkdir()

        ensure_credentials(_settings(root))

        mode = stat.S_IMODE(_cred_file(root).stat().st_mode)
        assert mode == 0o600, f"凭据文件权限是 {oct(mode)}"

    def test_existing_public_literal_is_regenerated(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _write_json(
            _cred_file(root),
            {"jwtSecret": PUBLIC_JWT, "adminPassword": PUBLIC_PASSWORD},
        )

        creds = ensure_credentials(_settings(root))

        assert creds.jwt_secret != PUBLIC_JWT
        assert creds.admin_password != PUBLIC_PASSWORD

    def test_regenerated_file_ends_up_0600(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        path = _cred_file(root)
        _write_json(path, {"jwtSecret": PUBLIC_JWT, "adminPassword": PUBLIC_PASSWORD})
        os.chmod(path, 0o644)

        ensure_credentials(_settings(root))

        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_existing_valid_credentials_are_reused(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _write_json(_cred_file(root), {"jwtSecret": "s" * 40, "adminPassword": "p" * 24})

        creds = ensure_credentials(_settings(root))

        assert creds.jwt_secret == "s" * 40
        assert creds.admin_user == "admin"
        assert verify_password(creds.password_hash, "p" * 24)

    def test_too_permissive_existing_file_is_tightened(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        path = _cred_file(root)
        _write_json(path, {"jwtSecret": "s" * 40, "adminPassword": "p" * 24})
        os.chmod(path, 0o644)

        ensure_credentials(_settings(root))

        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_write_is_atomic_via_rename(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _cred_file(root).parent.mkdir(parents=True)
        target = tmp_path / "outside.txt"
        target.write_text("untouched", encoding="utf-8")
        path = _cred_file(root)
        try:
            path.symlink_to(target)
        except OSError:
            pytest.skip("symlink unsupported here")

        ensure_credentials(_settings(root))

        assert target.read_text(encoding="utf-8") == "untouched", (
            "凭据写入穿过了符号链接，原地覆写能写坏任意文件"
        )

    def test_unwritable_data_root_fails_loudly(self, tmp_path: Path) -> None:
        root = tmp_path / "ro"
        root.mkdir()
        os.chmod(root, 0o500)
        try:
            with pytest.raises(CredentialsError):
                ensure_credentials(_settings(root))
        finally:
            os.chmod(root, 0o700)

    def test_no_credentials_file_written_by_settings_alone(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _settings(root)

        assert not _cred_file(root).exists(), "只构造 Settings 就写出了凭据文件"


class TestCredentialsShape:
    def test_file_keeps_hash_and_username_not_the_plaintext(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        root.mkdir()

        creds = ensure_credentials(_settings(root))

        data = json.loads(_cred_file(root).read_text(encoding="utf-8"))
        assert set(data) >= {"jwtSecret", "adminUser", "passwordHash", "source"}
        assert data["adminUser"] == "admin"
        assert data["source"] == "generated"
        assert is_password_hash(data["passwordHash"])
        assert verify_password(data["passwordHash"], creds.admin_password)
        assert "adminPassword" not in data
        assert creds.admin_password not in json.dumps(data)

    def test_legacy_plaintext_file_is_upgraded_to_hash(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _write_json(_cred_file(root), {"jwtSecret": "s" * 40, "adminPassword": "p" * 24})

        ensure_credentials(_settings(root))

        data = json.loads(_cred_file(root).read_text(encoding="utf-8"))
        assert "adminPassword" not in data
        assert is_password_hash(data["passwordHash"])
        assert data["source"] == "chosen"
        assert verify_password(data["passwordHash"], "p" * 24)

    def test_new_format_is_reused_as_is(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        ensure_credentials(_settings(root))
        first = _cred_file(root).read_text(encoding="utf-8")

        ensure_credentials(_settings(root))

        assert _cred_file(root).read_text(encoding="utf-8") == first

    def test_repr_does_not_leak_secrets(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        root.mkdir()

        creds = ensure_credentials(_settings(root))

        assert creds.jwt_secret not in repr(creds)
        assert creds.admin_password not in repr(creds)
        assert creds.password_hash not in repr(creds)


class TestEnvAdmin:
    def test_env_credentials_are_used_on_first_boot(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = tmp_path / "om"
        monkeypatch.setenv("OPENSTEWARD_ADMIN_USER", "alice")
        monkeypatch.setenv("OPENSTEWARD_ADMIN_PASSWORD", "alice-strong-pass")

        creds = ensure_credentials(_settings(root))

        assert creds.admin_user == "alice"
        assert creds.source == "env"
        assert creds.admin_password is None
        assert verify_password(creds.password_hash, "alice-strong-pass")
        data = json.loads(_cred_file(root).read_text(encoding="utf-8"))
        assert data["adminUser"] == "alice"
        assert "alice-strong-pass" not in json.dumps(data)

    def test_env_password_only_keeps_default_user(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENSTEWARD_ADMIN_PASSWORD", "alice-strong-pass")

        creds = ensure_credentials(_settings(tmp_path / "om"))

        assert creds.admin_user == "admin"
        assert creds.source == "env"

    def test_env_is_ignored_when_a_file_already_exists(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = tmp_path / "om"
        first = ensure_credentials(_settings(root))
        monkeypatch.setenv("OPENSTEWARD_ADMIN_PASSWORD", "another-strong-pass")

        second = ensure_credentials(_settings(root))

        assert second.admin_user == first.admin_user
        assert second.password_hash == first.password_hash
        assert second.source == "generated"

    def test_weak_env_password_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENSTEWARD_ADMIN_PASSWORD", "short")

        with pytest.raises(InvalidAdminCredentialsError):
            ensure_credentials(_settings(tmp_path / "om"))

    def test_public_env_password_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENSTEWARD_ADMIN_PASSWORD", PUBLIC_PASSWORD)

        with pytest.raises(InvalidAdminCredentialsError):
            ensure_credentials(_settings(tmp_path / "om"))

    def test_env_user_without_password_is_ignored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENSTEWARD_ADMIN_USER", "alice")

        creds = ensure_credentials(_settings(tmp_path / "om"))

        assert creds.admin_user == "admin"
        assert creds.source == "generated"


class TestFirstBootBanner:
    def test_generated_password_is_printed_once(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "om"
        creds = ensure_credentials(_settings(root))

        out = capsys.readouterr().out
        assert creds.admin_password is not None
        assert creds.admin_password in out
        assert creds.admin_user in out

    def test_second_boot_does_not_print_the_password(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "om"
        first = ensure_credentials(_settings(root))
        capsys.readouterr()

        ensure_credentials(_settings(root))

        out = capsys.readouterr().out
        assert first.admin_password is not None
        assert first.admin_password not in out

    def test_banner_is_skipped_when_config_defines_real_users(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """配置里写实了账号时，随机口令不属于任何可登录账号，打印它是误导。"""
        root = tmp_path / "om"

        ensure_credentials(_real_user_settings(root))

        out = capsys.readouterr().out
        assert "临时管理员账号" not in out


class TestSetupLifecycle:
    def test_needs_setup_before_anyone_chose(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)

        assert needs_setup(settings) is True

    def test_complete_setup_sets_user_and_password(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)

        creds = complete_setup(settings, username="alice", password="alice-strong-pass")

        assert creds.admin_user == "alice"
        assert creds.source == "chosen"
        assert verify_password(creds.password_hash, "alice-strong-pass")
        assert needs_setup(settings) is False

    def test_complete_setup_keeps_the_existing_jwt_secret(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        before = ensure_credentials(settings)

        after = complete_setup(settings, username="alice", password="alice-strong-pass")

        assert after.jwt_secret == before.jwt_secret

    def test_complete_setup_refuses_once_configured(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)
        complete_setup(settings, username="alice", password="alice-strong-pass")

        with pytest.raises(AlreadyConfiguredError):
            complete_setup(settings, username="mallory", password="another-strong-pass")

    def test_complete_setup_refuses_when_env_configured(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        settings = _settings(tmp_path / "om")
        monkeypatch.setenv("OPENSTEWARD_ADMIN_PASSWORD", "alice-strong-pass")
        ensure_credentials(settings)

        with pytest.raises(AlreadyConfiguredError):
            complete_setup(settings, username="mallory", password="another-strong-pass")

    def test_invalid_input_leaves_the_file_untouched(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)
        before = _cred_file(root).read_text(encoding="utf-8")

        with pytest.raises(InvalidAdminCredentialsError):
            complete_setup(settings, username="alice", password="short")

        assert _cred_file(root).read_text(encoding="utf-8") == before

    @pytest.mark.parametrize("bad", ["", "   ", "has space", "a:b", " x", "x "])
    def test_bad_usernames_are_rejected(self, tmp_path: Path, bad: str) -> None:
        settings = _settings(tmp_path / "om")
        ensure_credentials(settings)

        with pytest.raises(InvalidAdminCredentialsError):
            complete_setup(settings, username=bad, password="alice-strong-pass")

    def test_too_long_username_is_rejected(self, tmp_path: Path) -> None:
        settings = _settings(tmp_path / "om")
        ensure_credentials(settings)

        with pytest.raises(InvalidAdminCredentialsError):
            complete_setup(settings, username="a" * 65, password="alice-strong-pass")

    def test_public_password_is_rejected(self, tmp_path: Path) -> None:
        settings = _settings(tmp_path / "om")
        ensure_credentials(settings)

        with pytest.raises(InvalidAdminCredentialsError):
            complete_setup(settings, username="alice", password=PUBLIC_PASSWORD)

    def test_whitespace_only_password_is_rejected(self, tmp_path: Path) -> None:
        settings = _settings(tmp_path / "om")
        ensure_credentials(settings)

        with pytest.raises(InvalidAdminCredentialsError):
            complete_setup(settings, username="alice", password=" " * 12)

    def test_configured_users_in_config_mean_no_setup_page(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _real_user_settings(root)
        ensure_credentials(settings)

        assert needs_setup(settings) is False

    def test_set_admin_credentials_overrides_an_existing_choice(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)
        complete_setup(settings, username="alice", password="alice-strong-pass")

        creds = set_admin_credentials(settings, username="carol", password="carol-strong-pass")

        assert creds.admin_user == "carol"
        assert verify_password(creds.password_hash, "carol-strong-pass")
        assert verify_password(creds.password_hash, "carol-strong-pass")


class TestApplyCredentials:
    def test_placeholder_admin_user_becomes_the_credential_admin(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root)

        creds = apply_credentials(settings)

        users = settings.channels.web.users
        assert len(users) == 1
        assert users[0].id == creds.admin_user
        assert users[0].role == "admin"
        assert is_password_hash(users[0].password)
        assert verify_password(users[0].password, creds.admin_password)

    def test_public_jwt_secret_is_replaced(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(root, jwtSecret=PUBLIC_JWT)

        creds = apply_credentials(settings)

        assert settings.channels.web.jwt_secret == creds.jwt_secret

    def test_configured_real_user_is_kept(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _real_user_settings(root)

        apply_credentials(settings)

        users = settings.channels.web.users
        assert [u.id for u in users] == ["bob"]
        assert users[0].password == "bob-own-secret"

    def test_placeholders_are_dropped_when_real_users_exist(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(
            root,
            users=[
                {"id": "admin", "password": PUBLIC_PASSWORD, "role": "admin"},
                {"id": "bob", "password": "bob-own-secret", "role": "admin"},
            ],
        )

        apply_credentials(settings)

        assert [u.id for u in settings.channels.web.users] == ["bob"]

    def test_all_placeholder_users_collapse_to_the_credential_admin(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        settings = _settings(
            root,
            users=[
                {"id": "admin", "password": PUBLIC_PASSWORD, "role": "admin"},
                {"id": "alice", "password": PUBLIC_PASSWORD, "role": "member"},
            ],
        )

        creds = apply_credentials(settings)

        users = settings.channels.web.users
        assert [u.id for u in users] == [creds.admin_user]

"""首次启动安全：默认不可被局域网利用。

三条底线：
- 默认只监听回环。
- 凭据首次生成；**顺序固定**是先判定内容（是公开字面量就重生成）、最后收紧到 0600。
  顺序颠倒会让漏洞复活：以临时文件替换后权限是 umask 默认值。
- 默认权限档不得是全放行。
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from opensteward.credentials import CredentialsError, ensure_credentials
from zeyi.infra.settings import Settings

PUBLIC_JWT = "change-me-in-production"
PUBLIC_PASSWORD = "changeme"


def _settings(root: Path) -> Settings:
    return Settings.model_validate({"dataRoot": str(root)})


def _cred_file(root: Path) -> Path:
    return root / "credentials" / "web.json"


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
        _cred_file(root).parent.mkdir(parents=True)
        _cred_file(root).write_text(
            json.dumps({"jwtSecret": PUBLIC_JWT, "adminPassword": PUBLIC_PASSWORD}),
            encoding="utf-8",
        )

        creds = ensure_credentials(_settings(root))

        assert creds.jwt_secret != PUBLIC_JWT
        assert creds.admin_password != PUBLIC_PASSWORD

    def test_regenerated_file_ends_up_0600(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _cred_file(root).parent.mkdir(parents=True)
        path = _cred_file(root)
        path.write_text(
            json.dumps({"jwtSecret": PUBLIC_JWT, "adminPassword": PUBLIC_PASSWORD}),
            encoding="utf-8",
        )
        os.chmod(path, 0o644)

        ensure_credentials(_settings(root))

        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_existing_valid_credentials_are_reused(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _cred_file(root).parent.mkdir(parents=True)
        _cred_file(root).write_text(
            json.dumps({"jwtSecret": "s" * 40, "adminPassword": "p" * 24}), encoding="utf-8"
        )

        creds = ensure_credentials(_settings(root))

        assert creds.jwt_secret == "s" * 40
        assert creds.admin_password == "p" * 24

    def test_too_permissive_existing_file_is_tightened(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        _cred_file(root).parent.mkdir(parents=True)
        path = _cred_file(root)
        path.write_text(
            json.dumps({"jwtSecret": "s" * 40, "adminPassword": "p" * 24}), encoding="utf-8"
        )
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
    def test_file_contains_both_secrets(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        root.mkdir()

        ensure_credentials(_settings(root))

        data = json.loads(_cred_file(root).read_text(encoding="utf-8"))
        assert set(data) >= {"jwtSecret", "adminPassword"}

    def test_repr_does_not_leak_secrets(self, tmp_path: Path) -> None:
        root = tmp_path / "om"
        root.mkdir()

        creds = ensure_credentials(_settings(root))

        assert creds.jwt_secret not in repr(creds)
        assert creds.admin_password not in repr(creds)

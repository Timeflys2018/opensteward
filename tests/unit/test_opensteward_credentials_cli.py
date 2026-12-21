"""`opensteward credentials show|set`：不用浏览器也能设置登录账号。

两条底线：
- 输出里绝不出现口令（落盘也已是摘要）。
- 两次输入不一致或口令不合规时不写文件。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opensteward.credentials import admin_summary, ensure_credentials
from opensteward.credentials_cli import run
from zeyi.channels.web.passwords import verify_password
from zeyi.infra.settings import Settings

NEW_PASSWORD = "new-strong-pass"


def _settings(root: Path) -> Settings:
    return Settings.model_validate({"dataRoot": str(root)})


def _cred_file(root: Path) -> Path:
    return root / "credentials" / "web.json"


class TestShow:
    def test_shows_username_and_source_but_never_the_password(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        settings = _settings(tmp_path / "om")
        creds = ensure_credentials(settings)
        capsys.readouterr()

        code = run(["show"], settings=settings)

        out = capsys.readouterr().out
        assert code == 0
        assert "admin" in out
        assert "自动生成" in out
        assert creds.admin_password is not None
        assert creds.admin_password not in out

    def test_uninitialized_reports_so_and_does_not_create_a_file(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "om"
        settings = _settings(root)

        code = run(["show"], settings=settings)

        assert code == 1
        assert "尚未" in capsys.readouterr().out
        assert not _cred_file(root).exists()


class TestSet:
    def test_writes_username_and_hashed_password(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)
        answers = iter([NEW_PASSWORD, NEW_PASSWORD])

        code = run(
            ["set", "--user", "alice"],
            settings=settings,
            prompt=lambda _: next(answers),
        )

        out = capsys.readouterr().out
        assert code == 0
        assert "alice" in out
        assert NEW_PASSWORD not in out
        assert admin_summary(settings).username == "alice"
        assert admin_summary(settings).source == "chosen"
        raw = json.loads(_cred_file(root).read_text(encoding="utf-8"))
        assert verify_password(raw["passwordHash"], NEW_PASSWORD)
        assert NEW_PASSWORD not in json.dumps(raw)

    def test_defaults_to_the_current_username(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        settings = _settings(tmp_path / "om")
        ensure_credentials(settings)
        answers = iter([NEW_PASSWORD, NEW_PASSWORD])

        code = run(["set"], settings=settings, prompt=lambda _: next(answers))

        assert code == 0
        assert admin_summary(settings).username == "admin"

    def test_mismatched_confirmation_does_not_write(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)
        before = _cred_file(root).read_text(encoding="utf-8")
        answers = iter([NEW_PASSWORD, "different-strong-pass"])

        code = run(["set"], settings=settings, prompt=lambda _: next(answers))

        assert code == 1
        assert "不一致" in capsys.readouterr().out
        assert _cred_file(root).read_text(encoding="utf-8") == before

    def test_short_password_is_rejected(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)
        before = _cred_file(root).read_text(encoding="utf-8")
        answers = iter(["short", "short"])

        code = run(["set"], settings=settings, prompt=lambda _: next(answers))

        assert code == 1
        assert "8" in capsys.readouterr().out
        assert _cred_file(root).read_text(encoding="utf-8") == before

    def test_bad_username_is_rejected(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "om"
        settings = _settings(root)
        ensure_credentials(settings)
        answers = iter([NEW_PASSWORD, NEW_PASSWORD])

        code = run(
            ["set", "--user", "a:b"], settings=settings, prompt=lambda _: next(answers)
        )

        assert code == 1
        assert capsys.readouterr().out
        assert admin_summary(settings).username == "admin"

    def test_works_before_any_credentials_exist(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        settings = _settings(tmp_path / "om")
        answers = iter([NEW_PASSWORD, NEW_PASSWORD])

        code = run(
            ["set", "--user", "alice"], settings=settings, prompt=lambda _: next(answers)
        )

        assert code == 0
        assert _cred_file(tmp_path / "om").is_file()
        assert admin_summary(settings).source == "chosen"

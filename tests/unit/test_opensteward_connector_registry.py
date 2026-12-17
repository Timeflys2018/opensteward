"""连接器登记、实时可用性判定与 `connector_search`。

可用性是**环境属性**而不是启动快照：装了 CLI 之后不该重启服务才能用。所以每次调用
都重新判定，并且判定要能说出"缺哪个"，不能只回一个布尔。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from opensteward.connectors.registry import (
    ConnectorProblem,
    load_connectors,
    probe,
)
from opensteward.tools.connector_search import ConnectorSearchTool


def _write(root: Path, cid: str, body: str, *, doc: str = "# doc\n") -> None:
    target = root / cid
    target.mkdir(parents=True, exist_ok=True)
    (target / "connector.yaml").write_text(body, encoding="utf-8")
    (target / "CONNECTOR.md").write_text(doc, encoding="utf-8")


ACTIVE = """id: {cid}
title: {cid} title
description: does {cid} things
status: active
bins: [{bin}]
env: []
capabilities: [send, read]
"""


class TestLoading:
    def test_valid_entry_is_listed(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        _write(bundled, "feishu", ACTIVE.format(cid="feishu", bin="true"))

        specs, problems = load_connectors(bundled_root=bundled, user_root=None)

        assert [s.id for s in specs] == ["feishu"]
        assert specs[0].doc_path.endswith("CONNECTOR.md")
        assert Path(specs[0].doc_path).is_file()
        assert problems == []

    def test_missing_id_is_reported_not_silently_skipped(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        _write(bundled, "broken", "title: x\nstatus: active\n")

        specs, problems = load_connectors(bundled_root=bundled, user_root=None)

        assert specs == []
        assert problems and problems[0].reason.startswith("missing-id")

    def test_id_must_match_directory(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        _write(bundled, "feishu", ACTIVE.format(cid="other", bin="true"))

        specs, problems = load_connectors(bundled_root=bundled, user_root=None)

        assert specs == []
        assert problems[0].reason.startswith("id-mismatch")

    def test_invalid_status_is_reported(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        _write(bundled, "typo", ACTIVE.format(cid="typo", bin="true").replace("active", "activee"))

        specs, problems = load_connectors(bundled_root=bundled, user_root=None)

        assert specs == []
        assert "activee" in problems[0].reason

    def test_missing_status_is_reported(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        _write(bundled, "nostatus", "id: nostatus\ntitle: t\nbins: []\n")

        specs, problems = load_connectors(bundled_root=bundled, user_root=None)

        assert specs == []
        assert problems[0].reason.startswith("invalid-status")

    def test_non_connector_directories_are_ignored(self, tmp_path: Path) -> None:
        """`__pycache__`、点目录这类不是连接器，不该被报成"缺 yaml"。"""
        bundled = tmp_path / "bundled"
        _write(bundled, "mico", ACTIVE.format(cid="mico", bin="true"))
        (bundled / "__pycache__").mkdir()
        (bundled / ".git").mkdir()

        specs, problems = load_connectors(bundled_root=bundled, user_root=None)

        assert [s.id for s in specs] == ["mico"]
        assert problems == []

    def test_user_root_overrides_bundled(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        user = tmp_path / "user"
        _write(bundled, "mico", ACTIVE.format(cid="mico", bin="true"), doc="# bundled\n")
        _write(user, "mico", ACTIVE.format(cid="mico", bin="true"), doc="# user\n")

        specs, _ = load_connectors(bundled_root=bundled, user_root=user)

        assert len(specs) == 1
        assert specs[0].source == "user"
        assert Path(specs[0].doc_path).read_text(encoding="utf-8") == "# user\n"


class TestProbe:
    def test_missing_bin_names_it(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        _write(bundled, "mico", ACTIVE.format(cid="mico", bin="definitely-not-here"))
        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        available, reason = probe(specs[0])

        assert available is False
        assert reason == "missing-bin:definitely-not-here"

    def test_absolute_path_bin_is_checked_directly(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        script = tmp_path / "tool.sh"
        script.write_text("#!/bin/sh\n", encoding="utf-8")
        script.chmod(0o755)
        _write(bundled, "abs", ACTIVE.format(cid="abs", bin=str(script)))
        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        available, reason = probe(specs[0])

        assert available is True, reason

    def test_missing_env_names_it(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("OM_TEST_TOKEN", raising=False)
        bundled = tmp_path / "bundled"
        body = ACTIVE.format(cid="feishu", bin="true").replace("env: []", "env: [OM_TEST_TOKEN]")
        _write(bundled, "feishu", body)
        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        available, reason = probe(specs[0])

        assert available is False
        assert reason == "missing-env:OM_TEST_TOKEN"

    def test_empty_env_counts_as_missing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OM_TEST_TOKEN", "   ")
        bundled = tmp_path / "bundled"
        body = ACTIVE.format(cid="feishu", bin="true").replace("env: []", "env: [OM_TEST_TOKEN]")
        _write(bundled, "feishu", body)
        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        available, reason = probe(specs[0])

        assert available is False
        assert reason == "missing-env:OM_TEST_TOKEN"

    def test_planned_is_unavailable_even_without_bins(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        body = ACTIVE.format(cid="gmail", bin="true").replace("active", "planned").replace(
            "bins: [true]", "bins: []"
        )
        _write(bundled, "gmail", body)
        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        available, reason = probe(specs[0])

        assert available is False
        assert reason == "status:planned"

    def test_missing_required_config_names_it(self, tmp_path: Path) -> None:
        """飞书这类没有独立 CLI 的连接器：可用性取决于产品配置，不是二进制。"""
        bundled = tmp_path / "bundled"
        body = ACTIVE.format(cid="feishu", bin="true").replace(
            "env: []", "env: []\nrequired_config: [channels.feishu.appId]"
        )
        _write(bundled, "feishu", body)
        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        assert probe(specs[0], {"channels.feishu.appId": ""}) == (
            False,
            "missing-config:channels.feishu.appId",
        )
        assert probe(specs[0], {"channels.feishu.appId": "cli_xxx"}) == (True, None)

    def test_availability_follows_the_environment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        bundled = tmp_path / "bundled"
        _write(bundled, "late", ACTIVE.format(cid="late", bin="late-cli"))
        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        monkeypatch.setattr(shutil, "which", lambda name: None if name == "late-cli" else "/usr/bin/x")
        assert probe(specs[0])[0] is False

        monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/late-cli")
        assert probe(specs[0]) == (True, None)


class TestTool:
    def _tool(self, tmp_path: Path) -> ConnectorSearchTool:
        bundled = tmp_path / "bundled"
        _write(bundled, "mico", ACTIVE.format(cid="mico", bin="true"))
        _write(bundled, "gmail", ACTIVE.format(cid="gmail", bin="true").replace("active", "planned"))
        specs, problems = load_connectors(bundled_root=bundled, user_root=None)
        return ConnectorSearchTool(specs, problems)

    def test_lists_everything_with_reasons(self, tmp_path: Path) -> None:
        tool = self._tool(tmp_path)

        payload = tool.list_connectors()

        ids = [c["id"] for c in payload["connectors"]]
        assert ids == ["gmail", "mico"]
        gmail = next(c for c in payload["connectors"] if c["id"] == "gmail")
        mico = next(c for c in payload["connectors"] if c["id"] == "mico")
        assert gmail["available"] is False and gmail["unavailable_reason"] == "status:planned"
        assert mico["available"] is True and mico["unavailable_reason"] is None
        assert Path(mico["doc_path"]).is_file()
        assert mico["capabilities"]

    def test_keyword_filter(self, tmp_path: Path) -> None:
        payload = self._tool(tmp_path).list_connectors("mico")

        assert [c["id"] for c in payload["connectors"]] == ["mico"]

    def test_empty_registry_is_explicit(self, tmp_path: Path) -> None:
        tool = ConnectorSearchTool([], [])

        payload = tool.list_connectors()

        assert payload["connectors"] == []
        assert payload["note"]

    def test_problems_are_visible(self, tmp_path: Path) -> None:
        tool = ConnectorSearchTool([], [ConnectorProblem(dir="broken", reason="missing-id")])

        assert "broken" in tool.describe_problems()


class TestCliField:
    """连接器必须声明"该敲什么命令"。

    真机发现：`connector_search` 只给名字与文档路径，模型得自己猜前缀，
    猜错就是 command not found——技能的第一步断在这里。
    """

    def test_cli_is_parsed(self, tmp_path: Path) -> None:
        bundled = tmp_path / "bundled"
        _write(
            bundled,
            "feishu",
            ACTIVE.format(cid="feishu", bin="true") + "cli: opensteward feishu\n",
        )

        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        assert specs[0].cli == "opensteward feishu"

    def test_cli_defaults_to_empty_string(self, tmp_path: Path) -> None:
        """缺省是空串而不是 None：调用方不该有两套判空。"""
        bundled = tmp_path / "bundled"
        _write(bundled, "mico", ACTIVE.format(cid="mico", bin="true"))

        specs, _ = load_connectors(bundled_root=bundled, user_root=None)

        assert specs[0].cli == ""

    def test_non_string_cli_is_a_problem(self, tmp_path: Path) -> None:
        """数字或列表不能被 `str()` 混进结果——模型会照着一个不存在的命令去敲。"""
        bundled = tmp_path / "bundled"
        _write(
            bundled,
            "gmail",
            ACTIVE.format(cid="gmail", bin="true") + "cli: [opensteward, gmail]\n",
        )

        specs, problems = load_connectors(bundled_root=bundled, user_root=None)

        assert specs == []
        assert problems and "cli" in problems[0].reason

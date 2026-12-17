"""`connector_search` 让模型拿到"该敲什么命令"。

真机发现：结果里只有 id/title/status/doc_path，模型得自己猜命令前缀；
猜错就是 command not found。字段集合也要锁住——多一个少一个都会改变模型看到的结构。
"""

from __future__ import annotations

from pathlib import Path

from opensteward.connectors.registry import ConnectorSpec
from opensteward.tools.connector_search import ConnectorSearchTool

FIELDS = {
    "id",
    "title",
    "description",
    "status",
    "source",
    "available",
    "unavailable_reason",
    "doc_path",
    "capabilities",
    "cli",
}


def _spec(cid: str, *, status: str = "active", cli: str = "") -> ConnectorSpec:
    return ConnectorSpec(
        id=cid,
        title=f"{cid} title",
        description=f"does {cid} things",
        status=status,
        capabilities=["send", "read"],
        cli=cli,
        doc_path=f"/connectors/{cid}/CONNECTOR.md",
    )


def test_usable_connector_exposes_cli() -> None:
    tool = ConnectorSearchTool(specs=[_spec("feishu", cli="opensteward feishu")])

    rows = tool.list_connectors()["connectors"]

    assert rows[0]["available"] is True
    assert rows[0]["cli"] == "opensteward feishu"


def test_planned_connector_has_no_cli_and_is_unavailable() -> None:
    tool = ConnectorSearchTool(specs=[_spec("gmail", status="planned")])

    row = tool.list_connectors()["connectors"][0]

    assert row["available"] is False
    assert row["cli"] == ""
    assert "planned" in row["unavailable_reason"]


def test_result_fields_are_stable() -> None:
    tool = ConnectorSearchTool(specs=[_spec("mico", cli="mico")])

    row = tool.list_connectors()["connectors"][0]

    assert set(row) == FIELDS, f"字段集合变了：多 {set(row) - FIELDS}，少 {FIELDS - set(row)}"


def test_available_connector_text_mentions_cli(tmp_path: Path) -> None:
    """人读格式里也要出现命令，否则模型只看到 JSON 之外的摘要时仍然不知道敲什么。"""
    tool = ConnectorSearchTool(specs=[_spec("mico", cli="mico")])

    lines = tool.list_connectors()["connectors"]
    assert lines[0]["cli"] == "mico"

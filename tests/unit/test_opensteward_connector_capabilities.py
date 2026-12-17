"""能力分级：连接器可用 != 每条能力都可用。

真机踩到的形态是飞书：填了 appId/appSecret，`connector_search` 说它可用，
但 `channels.feishu.enabled` 是 false，用户发消息进来一条也收不到。
"能不能主动发"与"能不能被动收"是两件事，混成一个布尔就是在骗模型。
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from opensteward.connectors.registry import (
    Capability,
    ConnectorSpec,
    describe,
    load_connectors,
)
from opensteward.tools.connector_search import ConnectorSearchTool


def _write(dir_path: Path, yaml_text: str) -> Path:
    dir_path.mkdir(parents=True, exist_ok=True)
    (dir_path / "CONNECTOR.md").write_text("# 说明\n", encoding="utf-8")
    (dir_path / "connector.yaml").write_text(
        textwrap.dedent(yaml_text).strip() + "\n", encoding="utf-8"
    )
    return dir_path


class TestCapabilityRequires:
    def test_capability_with_satisfied_requires_is_available(self) -> None:
        spec = ConnectorSpec(
            id="demo",
            title="Demo",
            description="",
            status="active",
            capabilities=[Capability(name="发送", requires=["channels.demo.appId"])],
        )

        row = describe(spec, {"channels.demo.appId": "cli_123"})

        assert row["available"] is True
        assert row["capabilities"] == [{"name": "发送", "available": True, "reason": None}]

    def test_capability_with_missing_require_names_the_config(self) -> None:
        """凭据齐（连接器可用）但通道没开：该能力必须自己报不可用并指出是哪个开关。"""
        spec = ConnectorSpec(
            id="demo",
            title="Demo",
            description="",
            status="active",
            required_config=["channels.demo.appId"],
            capabilities=[
                Capability(name="发送消息"),
                Capability(name="接收消息", requires=["channels.demo.enabled"]),
            ],
        )

        row = describe(spec, {"channels.demo.appId": "cli_123"})

        assert row["available"] is True, "连接器整体仍可用——主动发送确实能用"
        caps = {c["name"]: c for c in row["capabilities"]}
        assert caps["发送消息"]["available"] is True
        assert caps["接收消息"]["available"] is False
        assert caps["接收消息"]["reason"] == "missing-config:channels.demo.enabled"

    def test_all_capabilities_unavailable_when_connector_is_not(self) -> None:
        spec = ConnectorSpec(
            id="demo",
            title="Demo",
            description="",
            status="active",
            required_config=["channels.demo.appId"],
            capabilities=[Capability(name="发送消息"), Capability(name="接收消息")],
        )

        row = describe(spec, {})

        assert row["available"] is False
        assert row["unavailable_reason"] == "missing-config:channels.demo.appId"
        for cap in row["capabilities"]:
            assert cap["available"] is False
            assert cap["reason"] == "missing-config:channels.demo.appId", (
                "连接器整体不可用时，每条能力都该指向同一个根因，而不是空原因"
            )

    def test_planned_connector_capabilities_carry_status_reason(self) -> None:
        spec = ConnectorSpec(
            id="demo",
            title="Demo",
            description="",
            status="planned",
            capabilities=[Capability(name="发送消息")],
        )

        row = describe(spec, {})

        assert row["capabilities"] == [
            {"name": "发送消息", "available": False, "reason": "status:planned"}
        ]

    def test_empty_string_config_value_counts_as_not_configured(self) -> None:
        """空字符串是"填了但没填"，不是"已配置"——否则界面清空一个字段仍显示可用。"""
        spec = ConnectorSpec(
            id="demo",
            title="Demo",
            description="",
            status="active",
            capabilities=[Capability(name="发送", requires=["channels.demo.appId"])],
        )

        row = describe(spec, {"channels.demo.appId": "   "})

        assert row["capabilities"][0]["available"] is False


class TestCapabilityParsing:
    def test_plain_string_capabilities_still_work(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "demo",
            """
            id: demo
            title: Demo
            status: active
            capabilities:
              - 发送消息
              - 读取消息
            """,
        )

        specs, problems = load_connectors(bundled_root=tmp_path, user_root=None)

        assert problems == []
        assert [c.name for c in specs[0].capabilities] == ["发送消息", "读取消息"]
        assert specs[0].capabilities[0].requires == []

    def test_structured_capability_parses_requires(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "demo",
            """
            id: demo
            title: Demo
            status: active
            capabilities:
              - name: 发送消息
              - name: 接收消息
                requires:
                  - channels.demo.enabled
            """,
        )

        specs, problems = load_connectors(bundled_root=tmp_path, user_root=None)

        assert problems == []
        caps = {c.name: c for c in specs[0].capabilities}
        assert caps["发送消息"].requires == []
        assert caps["接收消息"].requires == ["channels.demo.enabled"]

    def test_capability_missing_name_is_a_problem(self, tmp_path: Path) -> None:
        """`- requires: [...]` 漏了 name：不能当成一条空能力放进结果。"""
        _write(
            tmp_path / "demo",
            """
            id: demo
            title: Demo
            status: active
            capabilities:
              - requires:
                  - channels.demo.enabled
            """,
        )

        specs, problems = load_connectors(bundled_root=tmp_path, user_root=None)

        assert specs == []
        assert len(problems) == 1
        assert "capability" in problems[0].reason


class TestConfigDeclaration:
    def test_config_section_parses_shape(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "demo",
            """
            id: demo
            title: Demo
            status: active
            config:
              - path: channels.demo.appId
                kind: text
                label: App ID
                help: 开放平台里的应用标识
              - path: channels.demo.appSecret
                kind: secret
                label: App Secret
            """,
        )

        specs, problems = load_connectors(bundled_root=tmp_path, user_root=None)

        assert problems == []
        fields = specs[0].config_fields
        assert [f.path for f in fields] == [
            "channels.demo.appId",
            "channels.demo.appSecret",
        ]
        assert fields[0].kind == "text"
        assert fields[0].help == "开放平台里的应用标识"
        assert fields[1].kind == "secret"

    def test_unknown_kind_is_rejected_not_silently_a_textbox(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "demo",
            """
            id: demo
            title: Demo
            status: active
            config:
              - path: channels.demo.appId
                kind: dropdown
                label: App ID
            """,
        )

        specs, problems = load_connectors(bundled_root=tmp_path, user_root=None)

        assert specs == [], "非法 kind 不能让这条登记生效——界面会渲染出点什么，但语义是假的"
        assert len(problems) == 1
        assert "config-kind" in problems[0].reason

    def test_config_entry_without_path_is_rejected(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "demo",
            """
            id: demo
            title: Demo
            status: active
            config:
              - kind: text
                label: 没有路径
            """,
        )

        specs, problems = load_connectors(bundled_root=tmp_path, user_root=None)

        assert specs == []
        assert len(problems) == 1
        assert "config" in problems[0].reason


class TestRealtimeConfig:
    """`connector_search` 必须看到"现在的"配置，而不是注册时那份快照。

    不修这条，界面上说"保存后可用"就是假的——模型调工具时仍按旧值报缺配置。
    """

    def _tool(self, config: object) -> ConnectorSearchTool:
        spec = ConnectorSpec(
            id="demo",
            title="Demo",
            description="",
            status="active",
            required_config=["channels.demo.appId"],
            capabilities=["发送消息"],
        )
        return ConnectorSearchTool([spec], [], config)

    def test_callable_config_is_resolved_per_call(self) -> None:
        box = {"channels.demo.appId": ""}
        tool = self._tool(lambda: dict(box))

        before = tool.list_connectors()["connectors"][0]
        box["channels.demo.appId"] = "cli_now"
        after = tool.list_connectors()["connectors"][0]

        assert before["available"] is False
        assert after["available"] is True, "配置变了但工具还在用旧快照"

    def test_static_mapping_still_works(self) -> None:
        tool = self._tool({"channels.demo.appId": "cli_x"})

        assert tool.list_connectors()["connectors"][0]["available"] is True

    def test_plain_string_capability_matches_by_name(self) -> None:
        tool = self._tool({"channels.demo.appId": "cli_x"})

        assert [c["id"] for c in tool.list_connectors("发送")["connectors"]] == ["demo"]


class TestExecuteOutput:
    """`execute()` 是模型真正看到的那一层；只测 `list_connectors()` 会漏掉格式化代码。"""

    async def _run(self, tool: ConnectorSearchTool) -> str:
        from zeyi.core.agent.tools.registry import ToolContext

        context = ToolContext(workspace_id="w", workspace_path="/tmp", session_id="s")
        result = await tool.execute({}, context)
        blocks = getattr(result, "content", result)
        if isinstance(blocks, str):
            return blocks
        return "".join(getattr(b, "text", "") or str(b) for b in blocks)

    @pytest.mark.asyncio
    async def test_structured_capabilities_do_not_break_formatting(self) -> None:
        spec = ConnectorSpec(
            id="feishu",
            title="飞书",
            description="收发消息",
            status="active",
            required_config=["channels.feishu.appId"],
            capabilities=[
                Capability(name="发送消息"),
                Capability(name="接收消息", requires=["channels.feishu.enabled"]),
            ],
            doc_path="/x/CONNECTOR.md",
        )
        tool = ConnectorSearchTool([spec], [], {"channels.feishu.appId": "cli_x"})

        text = await self._run(tool)

        assert "发送消息" in text
        assert "接收消息" in text, "能力名必须出现在给模型的输出里"
        assert "{" not in text, "结构化能力不能被原样序列化给模型"
        # 入站能力不可用时，模型要能从这一行看出缺哪个开关
        assert "channels.feishu.enabled" in text

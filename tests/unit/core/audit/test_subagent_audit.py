from __future__ import annotations

import json
import logging

import pytest

from unione.infra.audit_logger import AuditLogger


@pytest.fixture
def captured(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.INFO, logger="unione.audit.tool_approval")
    return caplog


def _last_record(captured: pytest.LogCaptureFixture) -> dict:
    records = [
        r for r in captured.records if r.name == "unione.audit.tool_approval"
    ]
    assert records, "no audit log lines were emitted"
    return json.loads(records[-1].message)


class TestAuditLoggerSubAgentFields:
    def test_main_agent_call_has_no_subagent_fields(
        self, captured: pytest.LogCaptureFixture
    ) -> None:
        AuditLogger().log_decision(
            conv_id="conv_1",
            session_id="sess_1",
            channel="web",
            tool_name="bash",
            tool_call_id="c1",
            tier="approval",
            decision="approve",
            decided_by="user_42",
        )
        record = _last_record(captured)
        assert "subagent_name" not in record
        assert "subagent_source" not in record
        assert "parent_session_id" not in record
        assert "subagent_depth" not in record

    def test_sub_agent_inner_tool_call_has_all_four(
        self, captured: pytest.LogCaptureFixture
    ) -> None:
        AuditLogger().log_decision(
            conv_id="conv_1",
            session_id="sess_1#sub:abcd",
            channel="web",
            tool_name="read",
            tool_call_id="c1",
            tier="approval",
            decision="approve",
            decided_by="auto:approval",
            subagent_name="oracle",
            subagent_source="managed",
            parent_session_id="sess_1",
            subagent_depth=1,
        )
        record = _last_record(captured)
        assert record["subagent_name"] == "oracle"
        assert record["subagent_source"] == "managed"
        assert record["parent_session_id"] == "sess_1"
        assert record["subagent_depth"] == 1

    def test_partial_subagent_fields_emitted(
        self, captured: pytest.LogCaptureFixture
    ) -> None:
        AuditLogger().log_decision(
            conv_id="conv_1",
            session_id="sess_1",
            channel="web",
            tool_name="read",
            tool_call_id="c1",
            tier="approval",
            decision="approve",
            decided_by="auto:approval",
            subagent_name="oracle",
            subagent_source="user",
        )
        record = _last_record(captured)
        assert record["subagent_name"] == "oracle"
        assert record["subagent_source"] == "user"
        assert "parent_session_id" not in record
        assert "subagent_depth" not in record

    def test_pre_existing_fields_still_work_alongside_subagent(
        self, captured: pytest.LogCaptureFixture
    ) -> None:
        AuditLogger().log_decision(
            conv_id="conv_1",
            session_id="sess_1#sub:xyz",
            channel="feishu",
            tool_name="bash",
            tool_call_id="c1",
            tier="approval",
            decision="deny",
            decided_by="user_42",
            user_id="user_42",
            role="member",
            sandbox_backend="srt",
            subagent_name="oracle",
            subagent_source="managed",
            parent_session_id="sess_1",
            subagent_depth=1,
        )
        record = _last_record(captured)
        assert record["user_id"] == "user_42"
        assert record["role"] == "member"
        assert record["sandbox_backend"] == "srt"
        assert record["subagent_name"] == "oracle"
        assert record["subagent_depth"] == 1


class TestSpawnEventOutcomes:
    """The spawn event itself is emitted by SubAgentTool to a separate
    `unione.audit.subagent` logger. These cases verify the integration:
    timeout, depth_exceeded, and success outcomes are routed correctly.
    """

    @pytest.mark.asyncio
    async def test_timeout_outcome_uses_subagent_audit_channel(
        self, tmp_path, caplog: pytest.LogCaptureFixture
    ) -> None:
        from unione.core.agent.subagent.executor import SubAgentRunResult
        from unione.core.agent.subagent import (
            AgentManifest,
            SubAgentRegistry,
            SubAgentTool,
        )
        from unione.core.agent.tools.registry import ToolContext
        from unione.infra.settings import SubAgentSettings
        from unione.models import TextBlock, ToolResult
        import asyncio
        from unittest.mock import MagicMock

        timeout_logger = logging.getLogger("unione.audit.subagent")
        timeout_logger.propagate = True

        md = tmp_path / "agents" / "oracle.md"
        md.parent.mkdir(parents=True)
        md.write_text(
            "---\nname: oracle\ndescription: x\n---\n", encoding="utf-8"
        )
        registry = SubAgentRegistry(
            SubAgentSettings(
                personal_subagents_dir=str(tmp_path / "no-personal"),
                managed_subagents_dir=str(tmp_path / "no-managed"),
            ),
            workspace_path=tmp_path,
        )

        class _StubExecutor:
            async def run(self, manifest, task, parent_ctx, *, call_id=""):
                return SubAgentRunResult(
                    tool_result=ToolResult(
                        tool_call_id=call_id,
                        content=[TextBlock(text="[Sub-agent timed out at 0.1s]")],
                        is_error=False,
                    ),
                    outcome="timeout",
                    turns=2,
                    tokens_input=10,
                    tokens_output=5,
                    duration_seconds=0.1,
                    model_used="test-model",
                )

        tool = SubAgentTool(
            executor=_StubExecutor(),
            registry=registry,
            settings=SubAgentSettings(),
            audit_logger=timeout_logger,
        )

        ctx = ToolContext(
            workspace_id="ws",
            workspace_path=tmp_path,
            session_id="ses_main",
            abort=asyncio.Event(),
        )

        with caplog.at_level(logging.INFO, logger="unione.audit.subagent"):
            await tool.execute(
                {"agent_name": "oracle", "task": "t", "_call_id": "c1"}, ctx
            )

        records = [r for r in caplog.records if r.name == "unione.audit.subagent"]
        assert len(records) == 1
        payload = json.loads(records[0].getMessage())
        assert payload["outcome"] == "timeout"
        assert payload["turns"] == 2
        assert payload["model_used"] == "test-model"

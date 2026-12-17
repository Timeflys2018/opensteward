"""`opensteward feishu`：让模型经 `bash` 就能主动发飞书消息、读群消息、探测身份。

引擎的飞书是**入站**通道，没有"主动发消息"的模型可调入口；`CONNECTOR.md` 却承诺了
这个能力。CLI 补的就是这一半。

九条测试覆盖三件最容易出错的事：缺凭据时不发请求、互斥参数不放行、命令传到 transport
时 `receive_id_type` 没被写反。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from opensteward.connectors.feishu.cli import run
from zeyi.infra.settings import FeishuSettings


class FakeTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    async def probe_bot_identity(self) -> str:
        self.calls.append(("probe",))
        return "OpenSteward Bot"

    async def send_text(self, to: str, to_type: str, text: str) -> str:
        self.calls.append(("send_text", to, to_type, text))
        return "om_msg_1"

    async def send_card(self, to: str, to_type: str, card_json: str) -> str:
        self.calls.append(("send_card", to, to_type, card_json))
        return "om_msg_2"

    async def recent_messages(self, chat_id: str, limit: int) -> list[dict[str, Any]]:
        self.calls.append(("recent_messages", chat_id, limit))
        return [
            {"message_id": "om_1", "sender": "ou_a", "text": "早上好", "create_time": "1700000000000"},
            {"message_id": "om_2", "sender": "ou_b", "text": "今天几点开会", "create_time": "1700000001000"},
        ]


def _settings(*, app_id: str = "cli_x", app_secret: str = "sec") -> FeishuSettings:
    return FeishuSettings(appId=app_id, appSecret=app_secret, enabled=True)


def _run(argv: list[str], transport: FakeTransport | None = None, settings: FeishuSettings | None = None):
    made: list[Any] = []

    def factory(_settings: FeishuSettings) -> FakeTransport:
        made.append(_settings)
        return transport if transport is not None else FakeTransport()

    code = run(argv, settings=settings or _settings(), transport_factory=factory)
    return code, made


def test_probe_prints_bot_identity(capsys: pytest.CaptureFixture[str]) -> None:
    transport = FakeTransport()

    code, _ = _run(["probe"], transport)

    assert code == 0
    assert "OpenSteward Bot" in capsys.readouterr().out
    assert transport.calls == [("probe",)]


def test_send_text_to_chat_id(capsys: pytest.CaptureFixture[str]) -> None:
    transport = FakeTransport()

    code, _ = _run(["send", "--to", "oc_abc", "--text", "你好"], transport)

    assert code == 0
    assert transport.calls == [("send_text", "oc_abc", "chat_id", "你好")]
    assert "om_msg_1" in capsys.readouterr().out


def test_send_text_with_open_id_type() -> None:
    transport = FakeTransport()

    _run(["send", "--to", "ou_abc", "--to-type", "open_id", "--text", "hi"], transport)

    assert transport.calls == [("send_text", "ou_abc", "open_id", "hi")]


def test_send_without_to_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    transport = FakeTransport()

    code, made = _run(["send", "--text", "hi"], transport)

    assert code == 2
    assert made == [], "用法错误时不该构造 transport（更不该发请求）"
    assert "--to" in capsys.readouterr().err


def test_send_text_and_card_are_mutually_exclusive(capsys: pytest.CaptureFixture[str], tmp_path) -> None:
    card = tmp_path / "card.json"
    card.write_text("{}", encoding="utf-8")
    transport = FakeTransport()

    code, made = _run(["send", "--to", "oc_x", "--text", "hi", "--card-file", str(card)], transport)

    assert code == 2
    assert made == []
    assert "互斥" in capsys.readouterr().err or "只能给一个" in capsys.readouterr().err


def test_send_without_body_is_usage_error() -> None:
    transport = FakeTransport()

    code, made = _run(["send", "--to", "oc_x"], transport)

    assert code == 2
    assert made == []


def test_missing_credentials_names_both_config_keys(capsys: pytest.CaptureFixture[str]) -> None:
    transport = FakeTransport()

    code, made = _run(
        ["probe"], transport, settings=_settings(app_id="", app_secret="")
    )

    assert code == 2
    assert made == [], "缺凭据时不该构造 transport"
    err = capsys.readouterr().err
    assert "channels.feishu.appId" in err
    assert "channels.feishu.appSecret" in err


def test_read_defaults_to_human_readable_output(capsys: pytest.CaptureFixture[str]) -> None:
    transport = FakeTransport()

    code, _ = _run(["read", "--chat", "oc_abc", "--limit", "3"], transport)

    assert code == 0
    assert transport.calls == [("recent_messages", "oc_abc", 3)]
    out = capsys.readouterr().out
    assert "早上好" in out
    assert not out.strip().startswith("["), "默认不该输出裸 JSON"


def test_read_json_is_parseable(capsys: pytest.CaptureFixture[str]) -> None:
    transport = FakeTransport()

    code, _ = _run(["read", "--chat", "oc_abc", "--json"], transport)

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["message_id"] == "om_1"

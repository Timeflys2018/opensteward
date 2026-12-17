"""飞书 CLI 的传输层：把 lark 的协议细节挡在命令解析之外。

为什么需要这一层：引擎的 `FeishuClient` 有 `probe_bot_identity`、`send_interactive_card`、
`get_recent_messages`，但**没有**"向会话主动发纯文本"——只有 `reply_text`（回复某条消息）。
设计 §11 要求连接器是"CLI + CONNECTOR.md"，所以缺的这一半补在本产品侧。

`send_text` 是照抄引擎 `reply_text` 的写法（同样的 body 构造与错误处理），
引擎一旦提供 `send_text`，这里改成直接调用即可，不保留第二套协议实现。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

import lark_oapi as lark
from lark_oapi.api.im.v1 import CreateMessageRequest, CreateMessageRequestBody

from zeyi.channels.feishu.client import FeishuClient
from zeyi.infra.settings import FeishuSettings

logger = logging.getLogger(__name__)


class FeishuError(RuntimeError):
    """飞书接口返回失败。保留原始 code/msg，不翻译成"网络错误"。"""


class FeishuTransport(Protocol):
    async def probe_bot_identity(self) -> str: ...

    async def send_text(self, to: str, to_type: str, text: str) -> str: ...

    async def send_card(self, to: str, to_type: str, card_json: str) -> str: ...

    async def recent_messages(self, chat_id: str, limit: int) -> list[dict[str, Any]]: ...


class LarkTransport:
    """真实实现：读/探测/卡片复用引擎客户端，纯文本发送用独立 lark 客户端。

    两个客户端只是共享同一组凭据，初始化不发请求；这样避免去访问引擎客户端的私有字段。
    """

    def __init__(self, settings: FeishuSettings) -> None:
        self._client = FeishuClient(settings)
        self._lark = (
            lark.Client.builder()
            .app_id(settings.app_id)
            .app_secret(settings.app_secret)
            .build()
        )

    async def probe_bot_identity(self) -> str:
        return await self._client.probe_bot_identity()

    async def send_text(self, to: str, to_type: str, text: str) -> str:
        body = (
            CreateMessageRequestBody.builder()
            .receive_id(to)
            .msg_type("text")
            .content(json.dumps({"text": text}, ensure_ascii=False))
            .build()
        )
        req = (
            CreateMessageRequest.builder()
            .receive_id_type(to_type)
            .request_body(body)
            .build()
        )
        resp = await self._lark.im.v1.message.acreate(req)
        if not resp.success():
            raise FeishuError(f"{resp.code} {resp.msg}")
        return resp.data.message_id if resp.data else ""

    async def send_card(self, to: str, to_type: str, card_json: str) -> str:
        message_id = await self._client.send_interactive_card(
            receive_id=to, receive_id_type=to_type, card_json=card_json
        )
        if not message_id:
            raise FeishuError("卡片发送失败（飞书未返回 message_id）")
        return message_id

    async def recent_messages(self, chat_id: str, limit: int) -> list[dict[str, Any]]:
        return await self._client.get_recent_messages(chat_id, limit)

"""飞书通道启动失败不许拖垮整个应用。

真机事故：在设置界面填了错误的 appId/appSecret 并开启入站，重启后
`probe_bot_identity()` 抛出 `ObtainAccessTokenException`，**整个应用起不来**。
用户于是打不开设置界面，也就无法把凭据改回去——只能手改配置文件才能救。

凭据错误与网络不可达都属于"运行期可恢复"，正确处理是这条通道自己停用并把
原因写进日志，产品继续可用。
"""

from __future__ import annotations

from typing import Any

import pytest

from zeyi.channels.feishu.webhook import FeishuChannelPlugin


class _SessionStore:
    """满足 `SessionStoreProtocol` 的最小实现，让 `start()` 走过类型校验。"""

    def load(self, *a: Any, **k: Any) -> Any: ...
    def save_header(self, *a: Any, **k: Any) -> Any: ...
    def append_entry(self, *a: Any, **k: Any) -> Any: ...
    def get_current_session_id(self, *a: Any, **k: Any) -> Any: ...
    def set_current_session_id(self, *a: Any, **k: Any) -> Any: ...
    def create_new_session(self, *a: Any, **k: Any) -> Any: ...
    def list_session_history(self, *a: Any, **k: Any) -> Any: ...
    def delete_session(self, *a: Any, **k: Any) -> Any: ...


class _BadCredentialClient:
    async def probe_bot_identity(self) -> str:
        raise RuntimeError("obtain self tenant access token failed")


def _plugin(client: Any) -> FeishuChannelPlugin:
    plugin = object.__new__(FeishuChannelPlugin)
    plugin._feishu_client = client
    plugin._deps = type("D", (), {"session_store": _SessionStore()})()
    plugin._status = "disconnected"
    plugin._memory_store = None
    plugin._evolution_settings = None
    return plugin


@pytest.mark.asyncio
async def test_bad_credentials_do_not_raise_out_of_start() -> None:
    plugin = _plugin(_BadCredentialClient())

    await plugin.start()

    assert plugin.status == "disconnected", "启动失败必须如实标为未连接，不能假装连上了"

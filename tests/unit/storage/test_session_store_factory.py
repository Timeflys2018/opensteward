from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from zeyi.infra.settings import Settings, StorageSettings
from zeyi.storage.session.base import InMemorySessionStore
from zeyi.storage.session.factory import create_session_store
from zeyi.storage.session.redis import RedisSessionStore
from zeyi.storage.session.sqlite import SqliteSessionStore


def _redis_deps():
    client = AsyncMock()
    lock = AsyncMock()
    return client, lock


def test_factory_returns_in_memory_for_memory_backend() -> None:
    settings = StorageSettings(session_backend="memory")
    store = create_session_store(settings)
    assert isinstance(store, InMemorySessionStore)


def test_factory_returns_redis_store_for_redis_backend() -> None:
    settings = StorageSettings(session_backend="redis")
    client, lock = _redis_deps()
    store = create_session_store(settings, client, lock)
    assert isinstance(store, RedisSessionStore)


def test_factory_redis_requires_client() -> None:
    settings = StorageSettings(session_backend="redis")
    with pytest.raises(ValueError, match="redis_client"):
        create_session_store(settings)


def test_factory_raises_for_unknown_backend() -> None:
    settings = StorageSettings(session_backend="postgres")
    with pytest.raises(ValueError, match="unknown session_backend"):
        create_session_store(settings)


def test_factory_threads_ttl_to_redis_store() -> None:
    settings = StorageSettings(session_backend="redis")
    client, lock = _redis_deps()
    store = create_session_store(settings, client, lock, ttl_seconds=999)
    assert isinstance(store, RedisSessionStore)
    assert store._ttl == 999


def test_default_backend_persists_sessions() -> None:
    """默认必须落盘。

    默认是内存时，服务一重启所有对话历史消失——对一个以"长期记住你"为卖点的产品，
    这是数据丢失而不只是配置口味问题。SDK 侧（zeyi._client）的默认本来就是 sqlite。
    """
    assert Settings().storage.session_backend == "sqlite"


def test_default_factory_returns_sqlite_store(tmp_path: Path) -> None:
    store = create_session_store(StorageSettings(), base_dir=str(tmp_path))

    assert isinstance(store, SqliteSessionStore)


async def test_sessions_survive_store_recreation(tmp_path: Path) -> None:
    """重启不变式的直接断言：换一个 store 实例指向同一目录，会话还在。"""
    first = create_session_store(StorageSettings(), base_dir=str(tmp_path))
    tree = await first.create_new_session("web:me", "me", "default")
    session_id = tree.header.id

    # 另一个实例读同一目录，就是"重启后历史还在吗"的最小等价物。
    # 不依赖 close()：内存实现根本没有这个方法，否则失败会变成 AttributeError
    # 而不是"历史丢了"这条断言。
    second = create_session_store(StorageSettings(), base_dir=str(tmp_path))
    history = await second.list_session_history("web:me")

    assert [h.session_id for h in history] == [session_id], (
        "重新创建 store 后会话消失了——重启会丢历史"
    )
    assert await second.load(session_id) is not None

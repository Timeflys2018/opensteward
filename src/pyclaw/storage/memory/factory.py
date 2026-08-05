from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from pyclaw.infra.settings import EmbeddingSettings, MemorySettings, StorageSettings
from pyclaw.storage.memory.base import MemoryStore

if TYPE_CHECKING:
    import redis.asyncio as aioredis


def create_memory_store(
    settings: StorageSettings,
    memory_settings: MemorySettings,
    embedding_settings: EmbeddingSettings,
    redis_client: aioredis.Redis | None = None,
    *,
    key_prefix: str = "pyclaw:",
) -> MemoryStore:
    backend = settings.memory_backend
    if backend == "sqlite":
        from pyclaw.storage.memory.composite import CompositeMemoryStore
        from pyclaw.storage.memory.embedding import EmbeddingClient
        from pyclaw.storage.memory.naming import HashOnlyNaming, HumanReadableNaming
        from pyclaw.storage.memory.sqlite import SqliteMemoryBackend

        base_dir = Path(memory_settings.base_dir).expanduser()
        base_dir.mkdir(parents=True, exist_ok=True)

        embedding = EmbeddingClient(
            model=embedding_settings.model,
            api_key=embedding_settings.api_key,
            api_base=embedding_settings.base_url,
            dimensions=embedding_settings.dimensions,
        )
        naming = (
            HashOnlyNaming() if memory_settings.naming_policy == "hash" else HumanReadableNaming()
        )
        sqlite_backend = SqliteMemoryBackend(
            base_dir,
            embedding,
            fts_min_query_chars=memory_settings.search_fts_min_query_chars,
            naming=naming,
        )

        if redis_client is not None:
            from pyclaw.storage.memory.redis_index import RedisL1Index

            l1_index = RedisL1Index(
                redis_client,
                key_prefix=key_prefix,
                max_entries=memory_settings.l1_max_entries,
                max_chars=memory_settings.l1_max_chars,
                ttl_seconds=memory_settings.l1_ttl_seconds,
            )
        else:
            from pyclaw.storage.memory.inmemory_l1 import InMemoryL1Index

            l1_index = InMemoryL1Index(
                max_entries=memory_settings.l1_max_entries,
                max_chars=memory_settings.l1_max_chars,
            )

        return CompositeMemoryStore(l1=l1_index, sqlite=sqlite_backend)
    raise ValueError(f"unknown memory_backend: {backend!r}")

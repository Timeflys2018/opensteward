"""SDK resource classes — session, memory, tools, hooks management."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from pyclaw._client import AsyncPyClaw


class ToolRegistrar:
    """client.tools — register custom tools via decorator."""

    def __init__(self, client: AsyncPyClaw) -> None:
        self._client = client
        self._pending: list[Any] = []

    def register(
        self,
        name: str | None = None,
        *,
        description: str = "",
        tool_class: str = "read",
        parameters: dict[str, Any] | None = None,
    ) -> Any:
        from pyclaw.tools import FunctionTool

        def decorator(fn: Any) -> Any:
            tool = FunctionTool(
                name=name or fn.__name__,
                fn=fn,
                description=description,
                tool_class=tool_class,
                parameters=parameters,
            )
            self._pending.append(tool)
            if self._client._deps is not None:
                self._client._deps.tools.register(tool)
            return fn

        return decorator


class HookRegistrar:
    """client.hooks — register lifecycle hooks via decorator."""

    def __init__(self, client: AsyncPyClaw) -> None:
        self._client = client
        self._pending: list[Any] = []

    def on(self, event: str) -> Any:
        def decorator(fn: Any) -> Any:
            hook = _FunctionHook(event, fn)
            self._pending.append(hook)
            if self._client._deps is not None:
                self._client._deps.hooks.register(hook)
            return fn

        return decorator


class _FunctionHook:
    """Wraps a user function into an AgentHook for a specific lifecycle event."""

    _EVENT_MAP = {
        "before_prompt_build": "before_prompt_build",
        "after_response": "after_response",
        "before_compaction": "before_compaction",
        "after_compaction": "after_compaction",
    }

    def __init__(self, event: str, fn: Any) -> None:
        self._event = event
        self._fn = fn
        method_name = self._EVENT_MAP.get(event, event)
        setattr(self, method_name, self._invoke)

    async def _invoke(self, *args: Any, **kwargs: Any) -> Any:
        import asyncio

        result = self._fn(*args, **kwargs)
        if asyncio.iscoroutine(result):
            result = await result
        return result


class SessionResource:
    """client.session — session CRUD."""

    def __init__(self, client: AsyncPyClaw) -> None:
        self._client = client

    async def create(self, *, workspace_id: str = "default") -> Session:
        deps = await self._client._ensure_deps()
        session_key = f"sdk:{workspace_id}"
        tree = await deps.session_store.create_new_session(
            session_key=session_key,
            workspace_id=workspace_id,
            agent_id="default",
        )
        return Session(self._client, tree.header.id)

    async def load(self, session_id: str) -> Session | None:
        deps = await self._client._ensure_deps()
        tree = await deps.session_store.load(session_id)
        if tree is None:
            return None
        return Session(self._client, session_id)

    async def list(self, *, session_key: str, limit: int = 20) -> list[Any]:
        deps = await self._client._ensure_deps()
        return await deps.session_store.list_session_history(session_key, limit)

    async def delete(self, session_id: str) -> bool:
        deps = await self._client._ensure_deps()
        return await deps.session_store.delete_session(session_id)


@dataclass
class Session:
    """An ongoing session — chained run/stream."""

    _client: AsyncPyClaw
    id: str

    async def run(self, message: str, **kwargs: Any) -> Any:
        kwargs["session_id"] = self.id
        return await self._client.run(message, **kwargs)

    async def stream(self, message: str, **kwargs: Any) -> AsyncIterator[Any]:
        kwargs["session_id"] = self.id
        async for event in self._client.stream(message, **kwargs):
            yield event

    async def rotate(self) -> Session:
        return await self._client.session.create(
            workspace_id=getattr(self, "_workspace_id", "default")
        )


class MemoryResource:
    """client.memory — 4-layer memory operations."""

    def __init__(self, client: AsyncPyClaw) -> None:
        self._client = client

    async def memorize(
        self,
        *,
        session_key: str,
        content: str,
        layer: str = "L2",
        type: str = "fact",
    ) -> str:
        import time
        import uuid

        from pyclaw.storage.memory.base import MemoryEntry

        deps = await self._client._ensure_deps()
        if deps.session_store is None:
            raise RuntimeError("memory_store not available")
        memory_store = self._client._memory_store
        if memory_store is None:
            raise RuntimeError("memory_store not initialized")

        entry = MemoryEntry(
            id=str(uuid.uuid4()),
            layer=layer,
            type=type,
            content=content,
            source_session_id=None,
            created_at=time.time(),
            updated_at=time.time(),
        )
        await memory_store.store(session_key, entry)
        return entry.id

    async def search(
        self,
        *,
        session_key: str,
        query: str,
        layers: list[str] | None = None,
        limit: int = 10,
    ) -> list[Any]:
        deps = await self._client._ensure_deps()
        memory_store = self._client._memory_store
        if memory_store is None:
            return []
        return await memory_store.search(
            session_key, query, layers=layers, limit=limit
        )

    async def forget(self, *, session_key: str, entry_id: str) -> bool:
        deps = await self._client._ensure_deps()
        memory_store = self._client._memory_store
        if memory_store is None:
            return False
        return await memory_store.archive_entry(session_key, entry_id)

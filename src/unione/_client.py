"""Unione SDK client — AsyncUnione (primary) + Unione (sync wrapper).

Thin wrapper over create_agent_runner_deps + run_agent_stream.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from unione._exceptions import UnioneConfigError
from unione._resources import HookRegistrar, MemoryResource, SessionResource, ToolRegistrar
from unione._types import NOT_GIVEN, NotGiven
from unione.events import AgentEvent

logger = logging.getLogger(__name__)


@dataclass
class RunResponse:
    text: str
    iterations: int
    terminated_by: str
    session_id: str
    usage: dict[str, int] = field(default_factory=dict)


class AsyncUnione:
    """Async Unione client — the primary SDK entry point."""

    def __init__(
        self,
        *,
        config: str | Path | dict | Any | None = None,
        api_key: str | None = None,
        model: str | None = None,
        redis_url: str | None = None,
        workspace: str | Path | None = None,
        session_backend: str = "sqlite",
        **overrides: Any,
    ) -> None:
        from unione.infra.settings import Settings, load_settings

        if config is None:
            settings = Settings()
        elif isinstance(config, Settings):
            settings = config
        elif isinstance(config, dict):
            settings = Settings.model_validate(config)
        else:
            settings = load_settings(config)

        if api_key:
            if not settings.agent.providers:
                settings.agent.providers = {}
            openai_cfg = settings.agent.providers.setdefault("openai", type(settings.agent.providers.get("openai", object()))() if False else None)
            if openai_cfg is None:
                from unione.infra.settings import ProviderSettings

                openai_cfg = ProviderSettings(api_key=api_key)
                settings.agent.providers["openai"] = openai_cfg
            else:
                openai_cfg.api_key = api_key

        if model:
            settings.agent.default_model = model

        if workspace:
            settings.workspaces.default = str(workspace)

        if redis_url:
            settings.redis.url = redis_url
            settings.redis.enabled = True

        settings.storage.session_backend = session_backend

        self._settings = settings
        self._redis_url = redis_url
        self._deps: Any = None
        self._memory_store: Any = None
        self._redis_client: Any = None
        self._lock_manager: Any = None
        self._session_store: Any = None
        self._workspace_store: Any = None
        self._user_tools: list[Any] = []
        self._user_hooks: list[Any] = []
        self._closed = False

    @property
    def settings(self) -> Any:
        return self._settings

    @cached_property
    def session(self) -> SessionResource:
        return SessionResource(self)

    @cached_property
    def memory(self) -> MemoryResource:
        return MemoryResource(self)

    @cached_property
    def tools(self) -> ToolRegistrar:
        return ToolRegistrar(self)

    @cached_property
    def hooks(self) -> HookRegistrar:
        return HookRegistrar(self)

    async def _ensure_deps(self) -> Any:
        if self._deps is not None:
            return self._deps

        from unione.core.agent.factory import create_agent_runner_deps
        from unione.infra.task_manager import TaskManager
        from unione.storage.session.factory import create_session_store
        from unione.storage.workspace.factory import create_workspace_store

        if self._redis_url:
            from unione.infra.redis import get_client
            from unione.storage.lock.redis import RedisLockManager

            self._redis_client = await get_client(self._settings.redis)
            self._lock_manager = RedisLockManager(
                self._redis_client, key_prefix=self._settings.redis.key_prefix
            )
        else:
            from unione.storage.inmemory_redis import InMemoryRedis
            from unione.storage.lock.noop import NoOpLockManager

            self._redis_client = InMemoryRedis()
            self._lock_manager = NoOpLockManager()

        self._session_store = create_session_store(
            self._settings.storage,
            redis_client=self._redis_client if self._settings.storage.session_backend == "redis" else None,
            lock_manager=self._lock_manager if self._settings.storage.session_backend == "redis" else None,
            ttl_seconds=self._settings.redis.ttl_seconds,
        )

        self._workspace_store = create_workspace_store(
            self._settings, redis_client=self._redis_client if self._settings.storage.session_backend == "redis" else None
        )

        try:
            from unione.storage.memory.factory import create_memory_store

            self._memory_store = create_memory_store(
                self._settings.storage,
                self._settings.memory,
                self._settings.embedding,
                self._redis_client,
            )
        except Exception:
            logger.exception("failed to create memory_store; agent will run without memory")
            self._memory_store = None

        task_manager = TaskManager(
            default_shutdown_grace_s=float(self._settings.shutdown_grace_seconds),
        )

        self._deps = await create_agent_runner_deps(
            self._settings,
            self._session_store,
            workspace_store=self._workspace_store,
            task_manager=task_manager,
            memory_store=self._memory_store,
            redis_client=self._redis_client,
            lock_manager=self._lock_manager,
        )

        for tool in self.tools._pending:
            try:
                self._deps.tools.register(tool)
            except ValueError:
                pass
        for hook in self.hooks._pending:
            self._deps.hooks.register(hook)

        return self._deps

    async def run(
        self,
        message: str,
        *,
        session_id: str | None = None,
        model: str | NotGiven = NOT_GIVEN,
        tier: str | None = None,
    ) -> RunResponse:
        from unione.core.agent.runner import RunRequest, run_agent

        deps = await self._ensure_deps()

        if session_id is None:
            import secrets

            session_id = f"sdk:{secrets.token_hex(8)}"

        workspace_id = "default"
        tool_workspace_path = str(Path(self._settings.workspaces.default).expanduser())

        request = RunRequest(
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id="default",
            user_message=message,
            model=model if not isinstance(model, NotGiven) else None,
            permission_tier_override=tier,
        )

        try:
            await deps.session_store.load(session_id) is not None
        except Exception:
            pass

        from unione.core.agent.runner import ensure_session

        await ensure_session(deps, session_id=session_id, workspace_id=workspace_id, agent_id="default")

        result = await run_agent(request, deps, tool_workspace_path=tool_workspace_path)

        return RunResponse(
            text=result.final_text,
            iterations=result.iterations,
            terminated_by=result.terminated_by,
            session_id=session_id,
        )

    async def stream(
        self,
        message: str,
        *,
        session_id: str | None = None,
        model: str | NotGiven = NOT_GIVEN,
        tier: str | None = None,
    ) -> AsyncIterator[AgentEvent]:
        from unione.core.agent.runner import RunRequest, run_agent_stream

        deps = await self._ensure_deps()

        if session_id is None:
            import secrets

            session_id = f"sdk:{secrets.token_hex(8)}"

        workspace_id = "default"
        tool_workspace_path = str(Path(self._settings.workspaces.default).expanduser())

        request = RunRequest(
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id="default",
            user_message=message,
            model=model if not isinstance(model, NotGiven) else None,
            permission_tier_override=tier,
        )

        from unione.core.agent.runner import ensure_session

        await ensure_session(deps, session_id=session_id, workspace_id=workspace_id, agent_id="default")

        async for event in run_agent_stream(request, deps, tool_workspace_path=tool_workspace_path):
            yield event

    async def close(self) -> None:
        if self._closed:
            return
        if self._redis_client is not None and self._redis_url:
            from unione.infra.redis import close_client

            await close_client(self._redis_client)
        if self._memory_store is not None:
            try:
                await self._memory_store.close()
            except Exception:
                pass
        self._closed = True

    async def __aenter__(self) -> AsyncUnione:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()


class Unione:
    """Sync Unione client — wraps AsyncUnione for script usage."""

    def __init__(self, **kwargs: Any) -> None:
        try:
            asyncio.get_running_loop()
            raise UnioneConfigError(
                "Unione (sync) cannot be used inside an async context; use AsyncUnione instead"
            )
        except RuntimeError:
            pass

        self._async = AsyncUnione(**kwargs)
        self._loop = asyncio.new_event_loop()

    def run(self, message: str, **kwargs: Any) -> RunResponse:
        return self._loop.run_until_complete(self._async.run(message, **kwargs))

    def stream(self, message: str, **kwargs: Any) -> Iterator[AgentEvent]:
        aiter_obj = self._loop.run_until_complete(self._async.stream(message, **kwargs).__aiter__())
        while True:
            try:
                yield self._loop.run_until_complete(aiter_obj.__anext__())
            except StopAsyncIteration:
                break

    def close(self) -> None:
        self._loop.run_until_complete(self._async.close())
        self._loop.close()

    @property
    def settings(self) -> Any:
        return self._async.settings

    @cached_property
    def session(self) -> SessionResource:
        return self._async.session

    @cached_property
    def memory(self) -> MemoryResource:
        return self._async.memory

    @cached_property
    def tools(self) -> ToolRegistrar:
        return self._async.tools

    @cached_property
    def hooks(self) -> HookRegistrar:
        return self._async.hooks

    def __enter__(self) -> Unione:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

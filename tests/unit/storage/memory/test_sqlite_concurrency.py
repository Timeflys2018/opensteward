"""Concurrency tests for SqliteMemoryBackend._get_conn.

Per ``openspec/changes/fix-subagent-parallel-memory-search-race/specs/memory-store-concurrency/spec.md``
ADDED Requirement "SqliteMemoryBackend serializes per-session connection
initialization to prevent BusyError under concurrent access".

The race exposed by V1.5 Phase 1 sub-agent fan-out: when N>=2 sub-agents
in a parallel batch call ``_collect_memory_injection`` for the same
parent_session_id at the same instant, V1's TOCTOU pattern in
``_get_conn`` lets multiple ``to_thread`` workers race on the same
db file's schema-init DDL, raising ``apsw.BusyError``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import apsw
import pytest

from unione.storage.memory.sqlite import SqliteMemoryBackend


@pytest.mark.asyncio
async def test_concurrent_get_conn_returns_same_instance_no_busy_error(
    tmp_path: Path,
) -> None:
    """When 5 callers race for the same session_key, all 5 MUST get the same Connection and zero BusyError."""
    backend = SqliteMemoryBackend(tmp_path)
    session_key = "ses_concurrent"

    results = await asyncio.gather(
        backend._get_conn(session_key),
        backend._get_conn(session_key),
        backend._get_conn(session_key),
        backend._get_conn(session_key),
        backend._get_conn(session_key),
        return_exceptions=True,
    )

    assert all(isinstance(r, apsw.Connection) for r in results), (
        f"all 5 results MUST be Connection instances, got: "
        f"{[type(r).__name__ for r in results]}"
    )

    busy_errors = [r for r in results if isinstance(r, apsw.BusyError)]
    assert busy_errors == [], (
        f"zero apsw.BusyError MUST be raised, got {len(busy_errors)}: {busy_errors}"
    )

    first = results[0]
    for i, conn in enumerate(results[1:], start=1):
        assert conn is first, (
            f"all 5 callers MUST return the same Connection instance; "
            f"results[0] id={id(first)} but results[{i}] id={id(conn)}"
        )

    assert len(backend._migrated) == 1, (
        f"_ensure_schema_sync MUST run exactly once for the session_key, "
        f"but _migrated set is {backend._migrated}"
    )


@pytest.mark.asyncio
async def test_concurrent_callers_for_different_session_keys_do_not_block_each_other(
    tmp_path: Path,
) -> None:
    """When 2 callers race for DIFFERENT session_keys, they MUST proceed in parallel with distinct locks."""
    backend = SqliteMemoryBackend(tmp_path)

    conn_a, conn_b = await asyncio.gather(
        backend._get_conn("ses_user_a"),
        backend._get_conn("ses_user_b"),
    )

    assert isinstance(conn_a, apsw.Connection)
    assert isinstance(conn_b, apsw.Connection)
    assert conn_a is not conn_b, (
        "different session_keys MUST get different Connection instances"
    )

    assert backend._conn_locks["ses_user_a"] is not backend._conn_locks["ses_user_b"], (
        "per-session locks MUST be distinct instances"
    )


@pytest.mark.asyncio
async def test_cached_connection_bypasses_lock(tmp_path: Path) -> None:
    """When the connection is already cached, _get_conn MUST return it on the fast path WITHOUT touching the lock dict."""
    backend = SqliteMemoryBackend(tmp_path)
    session_key = "ses_warm"

    first_conn = await backend._get_conn(session_key)
    locks_after_first = dict(backend._conn_locks)

    cached_conn = await backend._get_conn(session_key)

    assert cached_conn is first_conn, "cached call MUST return the same instance"

    assert dict(backend._conn_locks) == locks_after_first, (
        "cache-hit path MUST NOT modify the lock dict"
    )

"""/memory slash command: list / search / stats (Phase C)."""

from __future__ import annotations

import logging

from zeyi.core.commands.context import CommandContext
from zeyi.memory_scope import OwnerSpec, memory_scope_of
from zeyi.storage.memory.base import MemoryEntry
from zeyi.storage.memory.inspection import (
    list_for_user,
    search_for_user,
    stats_for_user,
)

logger = logging.getLogger(__name__)

_DEFAULT_LIMIT = 50
_PREVIEW_CHARS = 120


def memory_command_key(ctx: CommandContext) -> tuple[str | None, str | None]:
    """(键, 拒绝原因)。键为 ``None`` 表示本会话不能使用记忆命令。

    三档分流：所有者读个人键；非所有者账号拒绝；作用域未覆盖的渠道（飞书等）
    维持改动前的行为——用会话自己的键原样查。
    """
    owner = getattr(ctx.deps, "owner", None)
    if not isinstance(owner, OwnerSpec):
        return ctx.session_key, None
    try:
        scope = memory_scope_of(ctx.session_id, owner=owner)
    except (TypeError, ValueError):
        return ctx.session_key, None
    if scope.kind == "guest":
        return None, "❌ 非所有者账号不能查看个人记忆；本会话的记忆是隔离的"
    if scope.kind == "legacy":
        return ctx.session_key, None
    return scope.key, None


def _format_ts(ts: float | None) -> str:
    if ts is None:
        return "—"
    import datetime

    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except (OSError, ValueError):
        return "—"


def _preview(content: str, n: int = _PREVIEW_CHARS) -> str:
    cleaned = content.replace("\n", " ").strip()
    if len(cleaned) <= n:
        return cleaned
    return cleaned[:n].rstrip() + "…"


def _format_entry(entry: MemoryEntry) -> str:
    eid = entry.id[:8]
    layer = entry.layer
    use_count = entry.use_count
    last_used = _format_ts(entry.last_used_at or entry.updated_at)
    return f"  [{layer}] {eid} u={use_count} {last_used} · {_preview(entry.content)}"


async def cmd_memory(args: str, ctx: CommandContext) -> None:
    parts = args.strip().split()
    if not parts:
        await ctx.reply(
            "用法: /memory list [--facts|--procedures|--all] [--limit N] | "
            "/memory search <query> | /memory stats"
        )
        return

    sub = parts[0]
    rest = parts[1:]

    if sub == "list":
        await _cmd_memory_list(rest, ctx)
    elif sub == "search":
        await _cmd_memory_search(rest, ctx)
    elif sub == "stats":
        await _cmd_memory_stats(ctx)
    else:
        await ctx.reply(f"❌ 未知子命令: {sub}；支持 list / search / stats")


def _parse_limit(rest: list[str], default: int = _DEFAULT_LIMIT) -> int:
    for i, tok in enumerate(rest):
        if tok == "--limit" and i + 1 < len(rest):
            try:
                n = int(rest[i + 1])
                if n > 0:
                    return min(n, 200)
            except ValueError:
                pass
    return default


def _parse_kind(rest: list[str]) -> str:
    if "--facts" in rest:
        return "facts"
    if "--procedures" in rest:
        return "procedures"
    return "all"


async def _cmd_memory_list(rest: list[str], ctx: CommandContext) -> None:
    if ctx.memory_store is None:
        await ctx.reply("❌ Memory store 未初始化（可能是配置问题）")
        return

    kind = _parse_kind(rest)
    limit = _parse_limit(rest)

    key, refusal = memory_command_key(ctx)
    if key is None:
        await ctx.reply(refusal or "❌ 当前会话不能查看记忆")
        return

    try:
        entries = await list_for_user(ctx.memory_store, key, kind=kind, limit=limit)
    except ValueError as exc:
        await ctx.reply(f"❌ {exc}")
        return

    if not entries:
        await ctx.reply(f"📭 当前会话无 {kind} 记忆")
        return

    lines = [f"📚 **{kind}** ({len(entries)} / 上限 {limit})"]
    for entry in entries:
        lines.append(_format_entry(entry))

    await ctx.reply("\n".join(lines))


async def _cmd_memory_search(rest: list[str], ctx: CommandContext) -> None:
    if ctx.memory_store is None:
        await ctx.reply("❌ Memory store 未初始化（可能是配置问题）")
        return

    query = " ".join(rest).strip()
    if not query:
        await ctx.reply("用法: /memory search <query>")
        return

    key, refusal = memory_command_key(ctx)
    if key is None:
        await ctx.reply(refusal or "❌ 当前会话不能查看记忆")
        return

    try:
        entries = await search_for_user(ctx.memory_store, key, query)
    except ValueError as exc:
        await ctx.reply(f"❌ {exc}")
        return

    if not entries:
        await ctx.reply(f"🔍 无匹配结果: `{query}`")
        return

    lines = [f"🔍 **搜索结果** (query=`{query}`, {len(entries)} 条)"]
    for entry in entries:
        lines.append(_format_entry(entry))

    await ctx.reply("\n".join(lines))


async def _cmd_memory_stats(ctx: CommandContext) -> None:
    if ctx.memory_store is None:
        await ctx.reply("❌ Memory store 未初始化（可能是配置问题）")
        return

    key, refusal = memory_command_key(ctx)
    if key is None:
        await ctx.reply(refusal or "❌ 当前会话不能查看记忆")
        return

    try:
        stats = await stats_for_user(ctx.memory_store, key)
    except ValueError as exc:
        await ctx.reply(f"❌ {exc}")
        return

    lines = [
        "📊 **Memory Stats (当前会话)**",
        f"  L1 (Redis hot index):   {stats.get('l1', 0)}",
        f"  L2 (Facts):             {stats.get('l2', 0)}",
        f"  L3 (Procedures):        {stats.get('l3', 0)}",
        f"  L4 (Session Archives):  {stats.get('l4', 0)}",
    ]

    await ctx.reply("\n".join(lines))

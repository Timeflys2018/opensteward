# Unione SDK Design — Public API Layer

> **Date**: 2026-08-05
> **Status**: Design complete, pending user review
> **Depends on**: `redis-free-local-mode` (shipped — InMemoryRedis, SqliteSessionStore, NoOpLockManager)
> **Approach**: Thin Wrapper (方案 A) — SDK wraps existing `create_agent_runner_deps` + `run_agent_stream`, zero kernel changes

---

## Context

Unione's `__init__.py` exports only `__version__`. Users must deep-import `create_agent_runner_deps` + `run_agent_stream` + manually assemble 6+ components. The README's "作为库使用" example references a non-existent `build_agent_runner`. The `redis-free-local-mode` change shipped all InMemory fallbacks — the kernel is ready for a public API layer.

**Reference SDKs studied**: `anthropic` (REST SDK — resource pattern, error hierarchy, NotGiven/Omit, `__module__` rewriting, py.typed) and `claude-agent-sdk` (Agent SDK — `query()` + `ClaudeSDKClient`, `@tool` decorator, `ClaudeAgentOptions` dataclass, hooks). Unione is an agent runtime (not a REST API client), so the Agent SDK's patterns are more directly relevant, but the REST SDK's packaging engineering is more mature.

---

## Goals / Non-Goals

**Goals:**
- `import unione; client = unione.AsyncUnione(api_key="sk-xxx")` → full agent with 4-layer memory, no Redis required
- Sync + async dual client (Unione wraps AsyncUnione)
- Resource pattern: `client.session`, `client.memory`, `client.tools`, `client.hooks`
- `@tool` decorator with auto JSON Schema inference from function signature + docstring
- Full error hierarchy with `UnioneError` root
- `NotGiven`/`Omit` sentinels for distinguishing "not passed" from "explicitly None"
- `py.typed` marker for PEP 561 type info distribution
- Zero kernel changes — SDK wraps existing factory + runner

**Non-Goals:**
- Server (`app.py`) migration to use SDK client internally — optional follow-up change
- Channel handler refactoring — `channels/web/` and `channels/feishu/` continue using `AgentRunnerDeps` directly
- Protocol extraction for `L1Index` / `WorkingMemoryStore` / `LockManager` — separate refactoring change
- PostgreSQL + pgvector backend — roadmap

---

## Decisions

### D1: Thin Wrapper — SDK wraps existing kernel, zero changes to `core/` or `storage/`

**Rationale:** §1.1 four-dimension analysis: Thin Wrapper (A) vs Deep Refactor (B). A wins on all dimensions — correctness (no foundation rewrite), maintenance (~645 new lines, 0 deleted), extibility (future-gradual internalization). B rewrites 1100-line runner + 47 call sites for zero user-visible benefit.

### D2: Dual client — `AsyncUnione` (primary) + `Unione` (sync wrapper)

**Rationale:** Matches `anthropic` SDK convention. Sync wrapper uses a dedicated `asyncio` event loop. ~60 lines of wrapper code. Users writing scripts get `client.run()` without `asyncio.run()`.

### D3: Resource pattern via `@cached_property` with lazy init

**Rationale:** Matches `anthropic` SDK's `client.messages` / `client.beta` pattern. Lazy import avoids circular dependencies. Resources take `self` (the client) and delegate to internal `AgentRunnerDeps`.

### D4: `@tool` decorator with auto schema inference

**Rationale:** Matches Anthropic's `@beta_tool`. Uses `pydantic.TypeAdapter` + `inspect.signature` to infer JSON Schema from function signature. Extracts param descriptions from docstring via `docstring-parser` (lightweight, ~30KB, pure Python, no transitive deps — to be added to core dependencies). Falls back to first-line description if parser unavailable.

### D5: `NotGiven`/`Omit` sentinels

**Rationale:** Solves the classic SDK problem: `model=None` could mean "use default" or "explicitly no model". With sentinels, `NOT_GIVEN` → use default; `None` → explicitly disable. Matches `anthropic` SDK exactly.

### D6: `__module__` rewriting for clean tracebacks

**Rationale:** Exported symbols get `__module__ = "unione"` so tracebacks show `unione.UnioneError` not `unione._exceptions.UnioneError`. ~5 lines, zero runtime cost, significant UX improvement.

### D7: Server migration is optional, not SDK blocker

**Rationale:** SDK and server can coexist — both call the same `create_agent_runner_deps`. Server migration (Phase 2-3) is superstructure, not foundation. SDK API contract is foundation — that's what this design locks down.

### D8: Default `session_backend="sqlite"` for SDK

**Rationale:** SDK users expect persistence by default. `InMemorySessionStore` loses sessions on restart. `SqliteSessionStore` (shipped in redis-free-local-mode) provides persistence with zero config. Server mode can still use `"redis"` or `"memory"`.

### D9: Dependency structure — server/mcp/office in core, extras simplified

**Rationale:** `pip install unione` should give full functionality (SDK + server + MCP + Office read). Only Redis (multi-worker) and Feishu (lark-oapi, 8MB) remain as optional extras. `apscheduler` removed (was declared but never imported). Extras reduced from 6 to 3 (redis/feishu/all). `pip install unione[all]` = core + redis + feishu = full production.

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│  PUBLIC API (new — what users import)                │
│  unione.AsyncUnione / unione.Unione                  │
│  unione.session / unione.memory / unione.tools       │
│  unione.errors / unione.events / unione.types        │
├─────────────────────────────────────────────────────┤
│  SERVER LAYER (existing, optional install)           │
│  unione.app (FastAPI) / unione.channels.*            │
│  → optional future: use AsyncUnione internally       │
├─────────────────────────────────────────────────────┤
│  KERNEL (existing, untouched)                        │
│  unione.core.agent.runner / factory                  │
│  unione.storage.* / unione.infra.*                   │
└─────────────────────────────────────────────────────┘
```

## Package Layout

```
src/unione/
├── __init__.py              # REWRITE: public exports + __module__ rewriting
├── _client.py               # NEW: AsyncUnione + Unione + RunResponse
├── _resources.py            # NEW: SessionResource, MemoryResource, ToolRegistrar, HookRegistrar, Session
├── _exceptions.py           # NEW: UnioneError hierarchy
├── _types.py                # NEW: NotGiven, Omit, NOT_GIVEN, omit, not_given
├── py.typed                 # NEW: empty PEP 561 marker
├── events.py                # NEW: re-export AgentEvent union from models/agent.py
├── tools.py                 # NEW: @tool decorator + FunctionTool + _infer_schema
└── ... (existing files unchanged)
```

`_` prefix = internal. Users only import from `unione` top-level.

---

## Client Class

### AsyncUnione

```python
class AsyncUnione:
    def __init__(
        self,
        *,
        config: str | Path | dict | Settings | None = None,
        api_key: str | None = None,
        model: str | None = None,
        redis_url: str | None = None,
        workspace: str | Path | None = None,
        session_backend: str = "sqlite",
        **overrides,  # e.g. max_turns=50, bash_approval_mode="smart", evolution_enabled=False
    ) -> None:
        # 1. Load Settings from config (file/dict/Settings/None=defaults)
        # 2. Apply quick-param overrides (api_key, model, redis_url, workspace)
        # 3. Apply **overrides to Settings fields (max_turns → agent.max_iterations, etc.)
        # 4. Determine redis_client: real Redis if redis_url, else InMemoryRedis
        # 5. Create session_store (sqlite/memory/redis based on session_backend)
        # 6. Create memory_store (always — L1 InMemory or Redis, L2-L4 SQLite)
        # 7. Call create_agent_runner_deps() → cache as self._deps
        # 8. Collect user tools/hooks (registered before first use via decorators)
```

**Core methods:**

```python
    async def run(self, message, *, session_id=None, model=None, tier=None) -> RunResponse
    async def stream(self, message, *, session_id=None, model=None, tier=None) -> AsyncIterator[AgentEvent]
    async def close(self) -> None
    async def __aenter__(self) -> AsyncUnione
    async def __aexit__(self, *exc) -> None
```

**Resource properties:**

```python
    @cached_property
    def session(self) -> SessionResource
    @cached_property
    def memory(self) -> MemoryResource
    @cached_property
    def tools(self) -> ToolRegistrar
    @cached_property
    def hooks(self) -> HookRegistrar
    @property
    def settings(self) -> Settings
```

### Unione (sync wrapper)

```python
class Unione:
    def __init__(self, **kwargs) -> None
    def run(self, message, **kwargs) -> RunResponse
    def stream(self, message, **kwargs) -> Iterator[AgentEvent]
    # delegates session/memory/tools/hooks/settings to self._async
```

### RunResponse

```python
@dataclass
class RunResponse:
    text: str
    iterations: int
    terminated_by: str
    session_id: str
    usage: dict[str, int] = field(default_factory=dict)
```

---

## Resource Pattern

### SessionResource

```python
class SessionResource:
    async def create(self, *, workspace_id="default") -> Session
    async def load(self, session_id: str) -> Session | None
    async def list(self, *, session_key: str, limit=20) -> list[SessionSummary]
    async def delete(self, session_id: str) -> bool

class Session:
    async def run(self, message, **kwargs) -> RunResponse
    async def stream(self, message, **kwargs) -> AsyncIterator[AgentEvent]
    async def rotate(self) -> Session
```

### MemoryResource

```python
class MemoryResource:
    async def memorize(self, *, session_key, content, layer="L2", type="fact") -> str
    async def search(self, *, session_key, query, layers=None, limit=10) -> list[MemoryEntry]
    async def forget(self, *, session_key, entry_id) -> bool
```

### ToolRegistrar

```python
class ToolRegistrar:
    def register(self, name=None, *, description="", tool_class="read", parameters=None):
        """Decorator: register a function as a tool.

        @client.tools.register(name="get_weather", description="Get weather")
        async def get_weather(city: str) -> str:
            return f"Weather in {city}: sunny"
        """
```

### HookRegistrar

```python
class HookRegistrar:
    def on(self, event: str):
        """Decorator: register a hook for a lifecycle event.

        @client.hooks.on("before_prompt_build")
        async def inject_context(ctx):
            ctx.append_dynamic("<custom>...</custom>")
        """
```

---

## Tool Decorator

```python
class FunctionTool:
    def __init__(self, name, fn, description="", tool_class="read", parameters=None)
    async def execute(self, args, context) -> ToolResult

def tool(name=None, *, description="", tool_class="read", parameters=None):
    def decorator(fn):
        return FunctionTool(name=name or fn.__name__, fn=fn, ...)
    return decorator
```

**Schema inference** (`_infer_schema`):
1. `inspect.signature(fn)` → param names, types, defaults
2. `pydantic.TypeAdapter` → JSON Schema for each param type
3. `docstring-parser` (optional) → param descriptions from docstring `Args:` section
4. Output: `{"type": "object", "properties": {...}, "required": [...]}`

---

## Error Hierarchy

```
UnioneError (Exception)
├── UnioneConfigError          # invalid configuration
├── UnioneProviderError        # LLM provider error (has .provider, .status)
├── UnioneTimeoutError         # operation timed out (has .kind, .limit_s)
├── UnioneToolError            # tool execution failed (has .tool_name)
├── UnioneMemoryError          # memory operation failed
└── UnioneSessionError         # session operation failed
```

---

## Public Exports (`__init__.py`)

```python
__all__ = [
    # Clients
    "AsyncUnione", "Unione",
    # Errors
    "UnioneError", "UnioneConfigError", "UnioneProviderError",
    "UnioneTimeoutError", "UnioneToolError", "UnioneMemoryError", "UnioneSessionError",
    # Sentinels
    "NotGiven", "NOT_GIVEN", "not_given", "Omit", "omit",
    # Events
    "AgentEvent", "TextChunk", "ToolCallStart", "ToolCallEnd",
    "Done", "ErrorEvent", "ToolApprovalRequest",
    # Tools
    "tool", "FunctionTool",
    # Types
    "ContentBlock", "TextBlock", "ImageBlock", "PermissionTier",
]

__version__ = "0.2.0"

# __module__ rewriting
_locals = locals()
for _name in __all__:
    if not _name.startswith("__"):
        try:
            _locals[_name].__module__ = "unione"
        except (TypeError, AttributeError):
            pass
```

---

## Server Integration (Optional, Not SDK Blocker)

**Phase 1 (SDK delivery):** SDK + server coexist. Both call `create_agent_runner_deps`. No conflict.

**Phase 2 (server uses SDK client):** `app.py` lifespan creates `AsyncUnione` internally, accesses `client._deps` for channel handlers. Reduces ~60 lines of assembly code. Channel handlers unchanged.

**Phase 3 (channel handlers use SDK resources):** `channels/web/chat.py` uses `client.session.create()` instead of `SessionRouter`. Larger refactor, deferred until SDK API is battle-tested.

**Why not migrate immediately:** §1.1.1 — server migration is superstructure (incremental, internal), not foundation (SDK API contract). SDK API shape is foundation — once users `import unione; unione.AsyncUnione()`, changing it is breaking. Server migration can happen anytime without breaking anyone.

---

## Testing Strategy

| Layer | What | Framework |
|---|---|---|
| Unit | `AsyncUnione.__init__` param overrides, `@tool` schema inference, error hierarchy, NotGiven/Omit | pytest |
| Unit | `SessionResource.create/load/list`, `MemoryResource.memorize/search` | pytest + InMemoryRedis |
| Integration | Full flow: `client.run("hello")` → LLM → `Done` event | pytest + mock LLM |
| Integration | Custom tool: `@tool` → register → LLM calls → tool executes → result | pytest + mock LLM |
| RED proof | Stash implementation → tests fail; pop → pass | git stash |

---

## Deliverables

| File | Lines | Content |
|---|---|---|
| `__init__.py` (rewrite) | ~50 | Public exports + `__module__` rewriting |
| `_client.py` (new) | ~250 | AsyncUnione + Unione + RunResponse |
| `_resources.py` (new) | ~150 | SessionResource + MemoryResource + ToolRegistrar + HookRegistrar + Session |
| `_exceptions.py` (new) | ~40 | UnioneError hierarchy |
| `_types.py` (new) | ~20 | NotGiven + Omit sentinels |
| `tools.py` (new) | ~100 | @tool decorator + FunctionTool + _infer_schema |
| `events.py` (new) | ~30 | Re-export from models/agent.py |
| `py.typed` (new) | 0 | Empty PEP 561 marker |
| `pyproject.toml` (edit) | ~0 | Already updated — server/mcp/office in core, extras simplified to redis/feishu/all |
| **Total** | **~645** | |

---

## Risks / Trade-offs

### R1: `AgentRunnerDeps` internal exposure
**Risk:** SDK client caches `AgentRunnerDeps` which has 13 fields — users don't see it but it's the internal bridge.
**Mitigation:** `AgentRunnerDeps` is not exported in `__all__`. Users interact via `client.run()` / `client.stream()` / resources. The deps object is an implementation detail.

### R2: Tool registration timing
**Risk:** User registers `@tool` before `client = AsyncUnione()`, but tools need to be registered on the client's `ToolRegistry`.
**Mitigation:** `ToolRegistrar` collects tools in a list. On first `run()`/`stream()` call, `AsyncUnione._ensure_deps()` registers them into the `ToolRegistry`. This is lazy init — same pattern as `cached_property`.

### R3: Sync wrapper event loop conflicts
**Risk:** `Unione` (sync) creates its own event loop. If user is already in an async context, this conflicts.
**Mitigation:** Document that `Unione` is for scripts only. If user has an event loop, they should use `AsyncUnione`. Detect running loop and raise `UnioneConfigError` with helpful message.

### R4: `docstring-parser` dependency
**Risk:** `@tool` schema inference uses `docstring-parser` for param descriptions. Adding it as a core dependency increases install size.
**Mitigation:** `docstring-parser` is ~30KB, pure Python, no transitive deps. Acceptable for core. Fallback: if not installed, use first line of docstring as description, skip per-param docs.

# Web Channel for PyClaw — Implementation Plan

## Context

### User Request Summary
Build a complete Web Channel for PyClaw: WebSocket-based real-time AI agent interaction, REST API for session management, OpenAI-compatible API endpoint, disconnect/resume, cluster observation, React frontend, and Docker deployment. Total: ~55 tasks across 11 groups (expanded from original 48 after gap analysis).

### Codebase State (Verified)
- **Existing**: FastAPI app (`app.py`), Redis sessions, Feishu channel (full implementation), 495 tests
- **Scaffolded**: `src/pyclaw/channels/web/` exists with empty `__init__.py`, `routes.py`, `websocket.py`
- **`WebSettings`**: Already at `settings.py:97-101` with `enabled`/`auth_token` fields
- **`SessionRouter`**: Fully functional at `channels/session_router.py`
- **`dispatch_message`**: Bridge to `run_agent_stream` at `channels/dispatch.py`
- **`AgentEvent`**: `TextChunk | ToolCallStart | ToolCallEnd | Done | ErrorEvent` at `models/agent.py`
- **`run_agent_stream`**: Supports `abort: asyncio.Event` but NO tool approval hook
- **`RedisLockManager`**: At `storage/lock/redis.py` — usable for per-session locks
- **`ChannelPlugin` Protocol**: `start()/stop()` at `channels/base.py`
- **No**: WorkerRegistry, cluster concepts, frontend, Docker files, CORS config

### Key Design Decisions
- **Transport**: Per-user multiplexed WebSocket with JSON messages + sequence numbers
- **Auth**: Bearer shared token (user) + admin token (cluster endpoints)
- **Tool Approval**: Requires core agent layer hook (new `AgentEvent` variant + runner pause/resume)
- **Session Keys**: `web:{token_hash}:{workspace_id}` scheme for web users
- **OpenAI Compat**: SSE streaming with `AgentEvent` → OpenAI delta mapping

---

## Task Dependency Graph

| Task | Depends On | Reason |
|------|------------|--------|
| 1.1 Extend WebSettings | None | Foundation — config fields |
| 1.2 WebSocket Protocol Types | None | Foundation — message schemas |
| 1.3 Auth Module | 1.1 | Reads auth_token from settings |
| 1.4 Tests: Settings + Protocol + Auth | 1.1, 1.2, 1.3 | Validates foundation |
| 2.1 Core: Tool Approval Agent Event | None | New AgentEvent variant in models |
| 2.2 Core: Tool Approval Hook in Runner | 2.1 | Modify run_agent_stream to pause before tool exec |
| 2.3 Core: Tests for Tool Approval Hook | 2.1, 2.2 | Verify core layer changes don't break existing 495 tests |
| 3.1 WS Endpoint + Connection Manager | 1.2, 1.3 | Uses protocol types + auth |
| 3.2 Connection Lifecycle (hello→identify→ready) | 3.1 | Runs on the endpoint |
| 3.3 Heartbeat (ping/pong with timeout) | 3.1 | Runs on the endpoint |
| 3.4 Message Dispatch Loop | 3.1, 3.2 | Receives messages after ready state |
| 3.5 Connection Registry (per-user, max N) | 3.1 | Tracks connections |
| 3.6 Seq Assignment | 3.1 | Shared by all outbound messages |
| 3.7 Tests: WS Core | 3.1–3.6 | Validates WebSocket layer |
| 4.1 Chat.send Handler | 3.4, 1.2 | Uses dispatch loop + protocol |
| 4.2 Event Streaming Serialization | 4.1, 1.2 | Maps AgentEvent → WS messages |
| 4.3 Per-session Lock | 4.1 | Uses RedisLockManager for concurrency |
| 4.4 Chat.abort Handler | 4.1, 3.4 | Sets abort event on running agent |
| 4.5 Tool Approval WS Flow | 4.1, 4.2, 2.2 | Connects core hook to WS messages |
| 4.6 Tests: Chat Flow | 4.1–4.5 | Validates chat pipeline |
| 5.1 Redis Replay Buffer (sorted set) | None | Independent data structure |
| 5.2 Wire Buffer into Send Path | 5.1, 3.6 | Intercepts outbound WS sends |
| 5.3 Resume Handler | 5.1, 5.2, 3.2 | Client sends last_seq, gets buffered msgs |
| 5.4 Reconnect Full Fallback | 5.3 | When buffer is expired, send full state |
| 5.5 Buffer Cleanup Background Task | 5.1 | Periodic TTL cleanup |
| 5.6 Tests: Disconnect/Resume | 5.1–5.5 | Validates resume flow |
| 6.1 REST Router + Auth Dependency | 1.3 | Shares auth module |
| 6.2 GET/POST/DELETE Sessions | 6.1 | CRUD endpoints |
| 6.3 GET Messages (paginated) | 6.1 | Read endpoint |
| 6.4 Tests: REST API | 6.1–6.3 | Validates REST layer |
| 7.1 OpenAI Request Mapping | 1.2 | Maps OpenAI → InboundMessage |
| 7.2 OpenAI Response Mapping | 1.2 | Maps AgentEvent → OpenAI delta format |
| 7.3 POST /v1/chat/completions (SSE) | 7.1, 7.2, 4.2 | Streaming endpoint |
| 7.4 POST /v1/chat/completions (non-stream) | 7.3 | Buffered variant |
| 7.5 GET /v1/models | None | Simple metadata endpoint |
| 7.6 Tests: OpenAI Compat | 7.1–7.5 | Validates OpenAI layer |
| 8.1 WorkerRegistry | None | Independent subsystem |
| 8.2 GET /api/admin/cluster | 8.1, 1.3 | Admin-authenticated endpoint |
| 8.3 WS Push cluster.status | 8.1, 3.1 | Push via existing WS |
| 8.4 Wire into App Lifespan | 8.1 | Register/deregister on startup/shutdown |
| 8.5 Tests: Cluster | 8.1–8.4 | Validates cluster observation |
| 9.1 Mount Routers + CORS | 3.1, 6.1, 7.3 | Wire all routers into app.py |
| 9.2 Update Config Example | 1.1 | Add web channel fields to example json |
| 9.3 Integration Tests (WS + REST + OpenAI) | 9.1 | Full pipeline tests |
| 9.4 Baseline Regression | 9.1 | Existing 495 tests still pass |
| 10.1–10.10 Frontend (10 tasks) | 3.7, 6.4 | Needs stable WS + REST APIs |
| 11.1–11.4 Docker (4 tasks) | 9.4, 10.x | Needs working backend + frontend |

---

## Parallel Execution Graph

```
Wave 1 (Start Immediately — No Dependencies):
├── 1.1: Extend WebSettings
├── 1.2: WebSocket Protocol Types (protocol.py)
├── 2.1: Core: Tool Approval AgentEvent variant
├── 5.1: Redis Replay Buffer
├── 7.5: GET /v1/models
└── 8.1: WorkerRegistry

Wave 2 (After Wave 1):
├── 1.3: Auth Module (depends: 1.1)
├── 2.2: Core: Tool Approval Hook in Runner (depends: 2.1)
├── 7.1: OpenAI Request Mapping (depends: 1.2)
├── 7.2: OpenAI Response Mapping (depends: 1.2)
└── 9.2: Update Config Example (depends: 1.1)

Wave 3 (After Wave 2):
├── 1.4: Tests: Settings + Protocol + Auth (depends: 1.1, 1.2, 1.3)
├── 2.3: Core: Tests for Tool Approval Hook (depends: 2.1, 2.2)
├── 3.1: WS Endpoint + Connection Manager (depends: 1.2, 1.3)
├── 6.1: REST Router + Auth Dependency (depends: 1.3)
└── 8.2: GET /api/admin/cluster (depends: 8.1, 1.3)

Wave 4 (After Wave 3):
├── 3.2: Connection Lifecycle (depends: 3.1)
├── 3.3: Heartbeat (depends: 3.1)
├── 3.4: Message Dispatch Loop (depends: 3.1, 3.2)
├── 3.5: Connection Registry (depends: 3.1)
├── 3.6: Seq Assignment (depends: 3.1)
├── 6.2: GET/POST/DELETE Sessions (depends: 6.1)
├── 6.3: GET Messages paginated (depends: 6.1)
├── 8.3: WS Push cluster.status (depends: 8.1, 3.1)
└── 8.4: Wire into App Lifespan (depends: 8.1)

Wave 5 (After Wave 4):
├── 3.7: Tests: WS Core (depends: 3.1–3.6)
├── 4.1: Chat.send Handler (depends: 3.4, 1.2)
├── 5.2: Wire Buffer into Send Path (depends: 5.1, 3.6)
├── 6.4: Tests: REST API (depends: 6.1–6.3)
└── 8.5: Tests: Cluster (depends: 8.1–8.4)

Wave 6 (After Wave 5):
├── 4.2: Event Streaming Serialization (depends: 4.1, 1.2)
├── 4.3: Per-session Lock (depends: 4.1)
├── 4.4: Chat.abort Handler (depends: 4.1, 3.4)
├── 5.3: Resume Handler (depends: 5.1, 5.2, 3.2)
└── 5.5: Buffer Cleanup Background Task (depends: 5.1)

Wave 7 (After Wave 6):
├── 4.5: Tool Approval WS Flow (depends: 4.1, 4.2, 2.2)
├── 5.4: Reconnect Full Fallback (depends: 5.3)
├── 7.3: POST /v1/chat/completions SSE (depends: 7.1, 7.2, 4.2)
└── 5.6: Tests: Disconnect/Resume (depends: 5.1–5.5)

Wave 8 (After Wave 7):
├── 4.6: Tests: Chat Flow (depends: 4.1–4.5)
├── 7.4: POST /v1/chat/completions non-stream (depends: 7.3)
└── 7.6: Tests: OpenAI Compat (depends: 7.1–7.5)

Wave 9 (After Wave 8):
├── 9.1: Mount Routers + CORS (depends: 3.1, 6.1, 7.3)
└── 9.2 already done in Wave 2

Wave 10 (After Wave 9):
├── 9.3: Integration Tests (depends: 9.1)
└── 9.4: Baseline Regression (depends: 9.1)

Wave 11 (After Wave 10):
└── 10.1–10.10: Frontend (depends: 3.7, 6.4)

Wave 12 (After Wave 11):
└── 11.1–11.4: Docker (depends: 9.4, 10.x)

Critical Path: 1.2 → 3.1 → 3.4 → 4.1 → 4.2 → 7.3 → 9.1 → 9.3 → 10.x → 11.x
```

---

## Tasks

### Group 1: Settings, Protocol & Auth (Foundation)

#### Task 1.1: Extend WebSettings

**Description**: Add fields to `WebSettings` in `src/pyclaw/infra/settings.py:97-101`.

**Current** (verified):
```python
class WebSettings(BaseSettings):
    enabled: bool = False
    auth_token: str = Field("", alias="authToken")
```

**Add**:
```python
class WebSettings(BaseSettings):
    enabled: bool = False
    auth_token: str = Field("", alias="authToken")
    admin_token: str = Field("", alias="adminToken")
    max_connections_per_user: int = Field(3, alias="maxConnectionsPerUser")
    heartbeat_interval_s: int = Field(30, alias="heartbeatIntervalS")
    heartbeat_timeout_s: int = Field(90, alias="heartbeatTimeoutS")
    replay_buffer_ttl_s: int = Field(300, alias="replayBufferTtlS")
    cors_origins: list[str] = Field(default_factory=lambda: ["*"], alias="corsOrigins")
```

**Files**: `src/pyclaw/infra/settings.py`
**Depends On**: None
**QA**: `python -c "from pyclaw.infra.settings import WebSettings; s = WebSettings(authToken='t', adminToken='a'); assert s.max_connections_per_user == 3; print('OK')"`

**Delegation Recommendation**:
- Category: `quick` — single file, trivial Pydantic field additions
- Skills: [`test-driven-development`] — write test first, then add fields

**Skills Evaluation**:
- INCLUDED `test-driven-development`: ensures fields validate correctly
- OMITTED `brainstorming`: requirements are fully specified
- OMITTED `frontend-ui-ux`: backend config only

---

#### Task 1.2: WebSocket Protocol Types (protocol.py)

**Description**: Create `src/pyclaw/channels/web/protocol.py` defining all WS message types as Pydantic models with a discriminated union.

**Message Types** (client → server):
- `identify` — `{op: "identify", d: {token: str, resume_seq?: int}}`
- `heartbeat` — `{op: "heartbeat", d: {seq: int}}`
- `chat.send` — `{op: "chat.send", d: {session_id: str, content: str, workspace_id?: str}}`
- `chat.abort` — `{op: "chat.abort", d: {session_id: str}}`
- `tool.approve` — `{op: "tool.approve", d: {session_id: str, tool_call_id: str, approved: bool}}`

**Message Types** (server → client):
- `hello` — `{op: "hello", d: {heartbeat_interval: int}}`
- `ready` — `{op: "ready", d: {user: str, session_ids: list[str]}}`
- `heartbeat_ack` — `{op: "heartbeat_ack"}`
- `chat.text` — `{op: "chat.text", d: {session_id: str, text: str}, seq: int}`
- `chat.tool_call` — `{op: "chat.tool_call", d: {session_id: str, tool_call_id: str, name: str, arguments: dict}, seq: int}`
- `chat.tool_result` — `{op: "chat.tool_result", d: {session_id: str, tool_call_id: str, content: str, is_error: bool}, seq: int}`
- `chat.tool_approval_request` — `{op: "chat.tool_approval_request", d: {session_id: str, tool_call_id: str, name: str, arguments: dict}, seq: int}`
- `chat.done` — `{op: "chat.done", d: {session_id: str, final_message: str, usage: dict}, seq: int}`
- `chat.error` — `{op: "chat.error", d: {session_id: str, error_code: str, message: str}, seq: int}`
- `cluster.status` — `{op: "cluster.status", d: {workers: list[WorkerInfo]}}`
- `error` — `{op: "error", d: {code: str, message: str}}`

**Implementation Pattern**: Use Pydantic `Literal` discriminator on `op` field. Provide `parse_client_message(raw: dict) -> ClientMessage` and `serialize_server_message(msg: ServerMessage) -> dict` functions.

**Files**: `src/pyclaw/channels/web/protocol.py`
**Depends On**: None
**QA**: `pytest tests/unit/channels/web/test_protocol.py -v` — round-trip serialize/deserialize for every message type

**Delegation Recommendation**:
- Category: `quick` — pure data modeling, no business logic
- Skills: [`test-driven-development`] — write parse/serialize tests first

**Skills Evaluation**:
- INCLUDED `test-driven-development`: message schema correctness is critical
- OMITTED `brainstorming`: schema fully specified above

---

#### Task 1.3: Auth Module (auth.py)

**Description**: Create `src/pyclaw/channels/web/auth.py` with:
1. `verify_bearer_token(token: str, settings: WebSettings) -> bool` — compares against `auth_token`
2. `verify_admin_token(token: str, settings: WebSettings) -> bool` — compares against `admin_token`
3. FastAPI `Depends` functions: `require_auth(request: Request) -> str` and `require_admin(request: Request) -> str`
4. Use `secrets.compare_digest` for timing-safe comparison

**Pattern Reference**: Follow FastAPI's `HTTPBearer` security scheme.

**Files**: `src/pyclaw/channels/web/auth.py`
**Depends On**: 1.1 (needs WebSettings fields)
**QA**: `pytest tests/unit/channels/web/test_auth.py -v` — valid token passes, invalid rejects with 401, timing-safe comparison used

**Delegation Recommendation**:
- Category: `quick` — small utility module
- Skills: [`test-driven-development`]

---

#### Task 1.4: Tests: Settings + Protocol + Auth

**Description**: Comprehensive unit tests for Group 1 outputs.

**Test Files**:
- `tests/unit/channels/web/test_settings.py` — WebSettings defaults, JSON loading, env var override
- `tests/unit/channels/web/test_protocol.py` — all message types parse/serialize, invalid messages raise ValueError
- `tests/unit/channels/web/test_auth.py` — token verification, FastAPI dependency injection

**Files**: `tests/unit/channels/web/__init__.py`, `tests/unit/channels/web/test_settings.py`, `tests/unit/channels/web/test_protocol.py`, `tests/unit/channels/web/test_auth.py`
**Depends On**: 1.1, 1.2, 1.3
**QA**: `pytest tests/unit/channels/web/ -v --tb=short` — all pass, ≥90% coverage of protocol.py and auth.py

**Delegation Recommendation**:
- Category: `quick` — straightforward test writing
- Skills: [`test-driven-development`]

---

### Group 2: Core Agent — Tool Approval Hook

#### Task 2.1: Core: Tool Approval AgentEvent Variant

**Description**: Add `ToolApprovalRequest` and `ToolApprovalResponse` to `src/pyclaw/models/agent.py`.

```python
class ToolApprovalRequest(BaseModel):
    type: Literal["tool_approval_request"] = "tool_approval_request"
    tool_call_id: str
    name: str
    arguments: dict[str, Any]

class ToolApprovalResponse(BaseModel):
    type: Literal["tool_approval_response"] = "tool_approval_response"
    tool_call_id: str
    approved: bool
```

Update `AgentEvent` union to include `ToolApprovalRequest`.

Also add an `ApprovalCallback` Protocol:
```python
class ApprovalCallback(Protocol):
    async def request_approval(self, request: ToolApprovalRequest) -> ToolApprovalResponse: ...
```

**Files**: `src/pyclaw/models/agent.py`, `src/pyclaw/models/__init__.py`
**Depends On**: None
**QA**: `python -c "from pyclaw.models import ToolApprovalRequest; print('OK')"` + existing tests still pass

**Delegation Recommendation**:
- Category: `quick` — adding Pydantic models
- Skills: [`test-driven-development`]

---

#### Task 2.2: Core: Tool Approval Hook in Runner

**Description**: Modify `run_agent_stream` in `src/pyclaw/core/agent/runner.py` to support an optional `approval_callback: ApprovalCallback | None` parameter.

**Change Location**: Between line 505 (ToolCallStart yield) and line 511 (execute_tool_calls call).

**Logic**:
1. If `approval_callback` is not None and tool requires approval (check a new `requires_approval` flag on Tool or a configurable tool name list):
   - Yield `ToolApprovalRequest` event
   - `await approval_callback.request_approval(request)` — this blocks the stream until the callback resolves
   - If `approved=False`, yield a `ToolCallEnd` with error result and skip execution
   - If `approved=True`, proceed to `execute_tool_calls`
2. If `approval_callback` is None, behavior is unchanged (backward compatible)

**Key Constraint**: Must NOT break the existing Feishu channel or any of the 495 tests. The `approval_callback` parameter defaults to `None`.

**Files**: `src/pyclaw/core/agent/runner.py`, `src/pyclaw/core/agent/tools/registry.py` (add `requires_approval: bool = False` to Tool)
**Depends On**: 2.1
**QA**: `pytest tests/ --ignore=tests/e2e -x -q` — all 495+ tests pass. Manual verification: `grep "approval_callback" src/pyclaw/core/agent/runner.py` shows the new parameter.

**Delegation Recommendation**:
- Category: `deep` — modifying the core agent loop requires careful understanding
- Skills: [`test-driven-development`, `systematic-debugging`] — must not break existing tests

**Skills Evaluation**:
- INCLUDED `test-driven-development`: write approval tests before modifying runner
- INCLUDED `systematic-debugging`: if existing tests break, need systematic approach
- OMITTED `brainstorming`: approach is specified

---

#### Task 2.3: Core: Tests for Tool Approval Hook

**Description**: Unit tests for the new approval flow in `run_agent_stream`.

**Test Cases**:
1. `approval_callback=None` → existing behavior, tools execute immediately
2. `approval_callback` provided, `approved=True` → tool executes normally
3. `approval_callback` provided, `approved=False` → tool skipped, error result yielded
4. Approval callback timeout → treated as rejection
5. Existing 495 tests regression check

**Files**: `tests/unit/core/agent/test_tool_approval.py`
**Depends On**: 2.1, 2.2
**QA**: `pytest tests/unit/core/agent/test_tool_approval.py -v` — all pass. `pytest tests/ --ignore=tests/e2e -x -q` — no regressions.

**Delegation Recommendation**:
- Category: `unspecified-high` — test writing for complex async flow
- Skills: [`test-driven-development`]

---

### Group 3: WebSocket Core

#### Task 3.1: WS Endpoint + Connection Manager

**Description**: Create WebSocket endpoint at `/api/ws` in `src/pyclaw/channels/web/websocket.py`.

**Components**:
1. `WebSocketConnection` dataclass — wraps Starlette WebSocket, holds state (user_id, seq counter, authenticated, session subscriptions)
2. `ConnectionManager` class — manages active connections, provides `send_to_user(user_id, message)` and `broadcast(message)` methods
3. FastAPI WebSocket route that:
   - Accepts connection
   - Sends `hello` message with heartbeat_interval
   - Enters message receive loop
   - On disconnect, cleans up

**Pattern Reference**: Follow Starlette WebSocket pattern with `websocket.accept()`, `websocket.receive_json()`, `websocket.send_json()`.

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 1.2 (protocol types), 1.3 (auth)
**QA**: `pytest tests/unit/channels/web/test_websocket.py -v` — connection established, hello message received, disconnect handled

**Delegation Recommendation**:
- Category: `unspecified-high` — core infrastructure with async patterns
- Skills: [`test-driven-development`]

---

#### Task 3.2: Connection Lifecycle (hello → identify → ready)

**Description**: Implement the 3-phase connection lifecycle in `websocket.py`.

**Flow**:
1. Server sends `hello` immediately after accept
2. Client must send `identify` within 10s (configurable), otherwise server closes with 4001
3. Server verifies token via `auth.verify_bearer_token`
4. If valid, server sends `ready` with user's existing session IDs (from SessionStore)
5. Connection state transitions: `CONNECTED → IDENTIFYING → READY`

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 3.1
**QA**: Test: connect → receive hello → send identify with valid token → receive ready. Test: connect → send identify with bad token → connection closed with 4003.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 3.3: Heartbeat (ping/pong with timeout)

**Description**: Implement heartbeat mechanism.

**Logic**:
1. After `ready`, server expects `heartbeat` from client every `heartbeat_interval_s` seconds
2. Server responds with `heartbeat_ack`
3. If no heartbeat received within `heartbeat_timeout_s`, server closes connection with 4004
4. Use `asyncio.wait_for` or a background task per connection

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 3.1
**QA**: Test: mock time, verify heartbeat_ack sent. Test: no heartbeat within timeout → connection closed.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 3.4: Message Dispatch Loop

**Description**: Route incoming client messages to appropriate handlers.

**Implementation**:
```python
async def _dispatch(conn: WebSocketConnection, msg: ClientMessage):
    match msg.op:
        case "heartbeat": await _handle_heartbeat(conn, msg)
        case "chat.send": await _handle_chat_send(conn, msg)
        case "chat.abort": await _handle_chat_abort(conn, msg)
        case "tool.approve": await _handle_tool_approve(conn, msg)
        case _: await conn.send_error("unknown_op", f"Unknown op: {msg.op}")
```

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 3.1, 3.2
**QA**: Test: send known op → handler called. Send unknown op → error message returned.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 3.5: Connection Registry (per-user tracking, max N)

**Description**: Track connections per user with configurable max.

**Logic**:
1. On `identify` success, register connection under user_id
2. If user already has `max_connections_per_user` connections, close oldest with 4005
3. On disconnect, remove from registry
4. Provide `get_connections(user_id) -> list[WebSocketConnection]`

**Files**: `src/pyclaw/channels/web/websocket.py` (or extract to `connection_registry.py`)
**Depends On**: 3.1
**QA**: Test: connect 4 times with max=3, verify first connection closed with 4005.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 3.6: Seq Assignment

**Description**: Every server→client message gets an incrementing `seq` number per connection.

**Implementation**: Atomic counter on `WebSocketConnection`. All `send_message` calls auto-assign seq. Store `{seq: message}` in a bounded dict for replay buffer integration.

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 3.1
**QA**: Test: send 3 messages, verify seq is 1, 2, 3. Test: two connections have independent seq counters.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 3.7: Tests: WS Core

**Description**: Integration-level tests for the WebSocket layer using `httpx` + `websockets` test client.

**Test Cases**:
1. Full lifecycle: connect → hello → identify → ready → heartbeat → disconnect
2. Invalid token → reject
3. Max connections enforcement
4. Heartbeat timeout → disconnect
5. Unknown message op → error response
6. Seq monotonically increasing

**Files**: `tests/unit/channels/web/test_websocket.py`
**Depends On**: 3.1–3.6
**QA**: `pytest tests/unit/channels/web/test_websocket.py -v` — all pass

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

### Group 4: Chat Flow

#### Task 4.1: Chat.send Handler

**Description**: Handle `chat.send` messages by:
1. Build session key: `web:{user_hash}:{workspace_id}`
2. Call `SessionRouter.resolve_or_create(session_key, workspace_id)`
3. Acquire per-session lock (Task 4.3)
4. Build `InboundMessage`
5. Call `dispatch_message(inbound, deps, workspace_path)` — returns `AsyncIterator[AgentEvent]`
6. Stream events via Task 4.2

**Pattern Reference**: Follow `handle_feishu_message` at `channels/feishu/handler.py:117-217` but adapted for WS.

**Files**: `src/pyclaw/channels/web/handlers.py` (new)
**Depends On**: 3.4, 1.2
**QA**: Test: send `chat.send` → receive `chat.text` events → receive `chat.done`.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 4.2: Event Streaming Serialization

**Description**: Map `AgentEvent` variants to WS protocol messages.

**Mapping**:
| AgentEvent | WS Message |
|------------|------------|
| `TextChunk` | `chat.text` |
| `ToolCallStart` | `chat.tool_call` |
| `ToolCallEnd` | `chat.tool_result` |
| `ToolApprovalRequest` | `chat.tool_approval_request` |
| `Done` | `chat.done` |
| `ErrorEvent` | `chat.error` |

**Implementation**: `async def stream_to_ws(conn, session_id, events: AsyncIterator[AgentEvent])` — iterate events, serialize, send with seq.

**Files**: `src/pyclaw/channels/web/handlers.py`
**Depends On**: 4.1, 1.2
**QA**: Test: mock AgentEvent stream → verify correct WS messages produced for each event type.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 4.3: Per-session Lock

**Description**: Prevent concurrent agent runs on the same session.

**Implementation**:
1. Before `dispatch_message`, acquire `RedisLockManager.acquire(f"session:{session_id}:run")`
2. If lock fails, send `chat.error` with `code: "session_busy"`
3. Release lock on completion (Done/Error) or connection close
4. For memory backend, use `asyncio.Lock` keyed by session_id

**Pattern Reference**: `storage/lock/redis.py` already provides `acquire/release/renew`.

**Files**: `src/pyclaw/channels/web/handlers.py`
**Depends On**: 4.1
**QA**: Test: two concurrent `chat.send` on same session → second gets `session_busy` error.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 4.4: Chat.abort Handler

**Description**: Handle `chat.abort` by setting the abort event on the running agent.

**Implementation**:
1. Track `{session_id: asyncio.Event}` abort events in handler state
2. Pass abort event to `run_agent_stream(request, deps, abort=abort_event)`
3. On `chat.abort`, call `abort_events[session_id].set()`
4. Runner will yield `ErrorEvent(error_code="aborted")` and terminate

**Pattern Reference**: `run_agent_stream` already accepts `abort: asyncio.Event` at `runner.py:156`.

**Files**: `src/pyclaw/channels/web/handlers.py`
**Depends On**: 4.1, 3.4
**QA**: Test: start `chat.send` → send `chat.abort` → receive `chat.error` with `error_code="aborted"`.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 4.5: Tool Approval WS Flow

**Description**: Connect the core tool approval hook (Task 2.2) to WebSocket messages.

**Implementation**:
1. Create `WebSocketApprovalCallback` implementing `ApprovalCallback` Protocol
2. On `ToolApprovalRequest` event → send `chat.tool_approval_request` WS message
3. Wait for client's `tool.approve` message (with timeout, e.g., 120s)
4. Return `ToolApprovalResponse` to the runner
5. If client disconnects during approval wait → treat as rejection
6. If timeout → treat as rejection
7. Pass `WebSocketApprovalCallback` as `approval_callback` to `run_agent_stream`

**Files**: `src/pyclaw/channels/web/handlers.py`
**Depends On**: 4.1, 4.2, 2.2
**QA**: Test: agent requests tool approval → WS client receives request → client sends approve → tool executes. Test: client sends reject → tool skipped.

**Delegation Recommendation**:
- Category: `deep` — complex async coordination between WS and agent loop
- Skills: [`test-driven-development`, `systematic-debugging`]

---

#### Task 4.6: Tests: Chat Flow

**Description**: End-to-end tests for the chat pipeline over WebSocket.

**Test Cases**:
1. Send message → receive streaming text → done
2. Send message → tool call start → tool result → done
3. Concurrent sends on same session → session_busy
4. Abort mid-stream
5. Tool approval: approve → execute
6. Tool approval: reject → skip
7. Tool approval: disconnect → reject
8. Tool approval: timeout → reject

**Files**: `tests/unit/channels/web/test_chat_flow.py`
**Depends On**: 4.1–4.5
**QA**: `pytest tests/unit/channels/web/test_chat_flow.py -v` — all pass

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

### Group 5: Disconnect/Resume

#### Task 5.1: Redis Replay Buffer

**Description**: Create `src/pyclaw/channels/web/replay_buffer.py` using Redis sorted sets.

**Implementation**:
```python
class ReplayBuffer:
    async def append(self, connection_id: str, seq: int, message: dict) -> None:
        # ZADD connection_id:{conn_id}:replay seq json.dumps(message)
        # EXPIRE with replay_buffer_ttl_s

    async def get_since(self, connection_id: str, since_seq: int) -> list[dict]:
        # ZRANGEBYSCORE connection_id:{conn_id}:replay (since_seq +inf

    async def cleanup(self, connection_id: str) -> None:
        # DEL connection_id:{conn_id}:replay
```

**Files**: `src/pyclaw/channels/web/replay_buffer.py`
**Depends On**: None
**QA**: Test: append 5 messages, get_since(3) returns messages 4,5. Test: cleanup removes all.

**Delegation Recommendation**:
- Category: `quick` — simple Redis data structure wrapper
- Skills: [`test-driven-development`]

---

#### Task 5.2: Wire Buffer into Send Path

**Description**: Every outbound WS message goes through the replay buffer before sending.

**Implementation**: Modify `WebSocketConnection.send_message()` to:
1. Assign seq
2. Store in replay buffer (async, don't block send)
3. Send to client

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 5.1, 3.6
**QA**: Test: send message → verify it appears in replay buffer with correct seq.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 5.3: Resume Handler

**Description**: On reconnect, client sends `identify` with `resume_seq`. Server replays buffered messages.

**Implementation**:
1. In `identify` handler, if `resume_seq` is present:
   - Look up previous connection_id for this user
   - Fetch messages from replay buffer since `resume_seq`
   - Send all buffered messages
   - Then send `ready`
2. If buffer is expired (empty), fall through to Task 5.4

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 5.1, 5.2, 3.2
**QA**: Test: connect → receive messages → disconnect → reconnect with resume_seq → receive missed messages.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 5.4: Reconnect Full Fallback

**Description**: When replay buffer is expired, send full session state.

**Implementation**:
1. If `get_since` returns empty and `resume_seq > 0`, the buffer has expired
2. Send `ready` message with a `resumed: false` flag
3. Client knows to request full state via REST API (GET /api/sessions/{id}/messages)

**Files**: `src/pyclaw/channels/web/websocket.py`
**Depends On**: 5.3
**QA**: Test: reconnect after buffer TTL expires → receive ready with `resumed: false`.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 5.5: Buffer Cleanup Background Task

**Description**: Periodic cleanup of expired replay buffers.

**Implementation**:
1. Background asyncio task that runs every `replay_buffer_ttl_s` seconds
2. Scan for expired connection buffers and delete them
3. Start in app lifespan, cancel on shutdown

**Files**: `src/pyclaw/channels/web/replay_buffer.py`
**Depends On**: 5.1
**QA**: Test: create buffers, advance time past TTL, run cleanup, verify buffers deleted.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 5.6: Tests: Disconnect/Resume

**Test Cases**:
1. Normal resume: messages replayed correctly
2. Partial resume: only missed messages sent
3. Expired buffer: fallback to full reconnect
4. Buffer cleanup removes expired entries
5. Concurrent disconnect+reconnect race condition

**Files**: `tests/unit/channels/web/test_resume.py`
**Depends On**: 5.1–5.5
**QA**: `pytest tests/unit/channels/web/test_resume.py -v` — all pass

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

### Group 6: REST API

#### Task 6.1: REST Router + Auth Dependency

**Description**: Create `src/pyclaw/channels/web/rest.py` with an `APIRouter(prefix="/api")` and auth dependency.

**Implementation**:
```python
router = APIRouter(prefix="/api", tags=["web"])

async def get_deps(request: Request) -> tuple[SessionStore, AgentRunnerDeps, WebSettings]:
    ...

# All routes require Bearer auth via require_auth dependency
```

**Files**: `src/pyclaw/channels/web/rest.py`
**Depends On**: 1.3
**QA**: Test: request without auth → 401. Request with valid auth → 200.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 6.2: GET/POST/DELETE Sessions

**Description**: Session CRUD endpoints.

**Endpoints**:
- `POST /api/sessions` — create new session (body: `{workspace_id}`) → returns `{session_id, created_at}`
- `GET /api/sessions` — list user's sessions → `[{session_id, workspace_id, created_at, last_interaction_at}]`
- `DELETE /api/sessions/{session_id}` — archive/delete session

**Implementation**: Use `SessionRouter.resolve_or_create` for POST, `SessionStore.load` for GET, `SessionStore` for DELETE (archive pattern from Feishu `/new` command).

**Files**: `src/pyclaw/channels/web/rest.py`
**Depends On**: 6.1
**QA**: Test: POST creates session, GET lists it, DELETE removes it. Test: DELETE non-existent → 404.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 6.3: GET Messages (paginated)

**Description**: `GET /api/sessions/{session_id}/messages?before={entry_id}&limit=50`

**Implementation**: Load session tree, walk `order` list backward from `before`, return message entries as JSON. Include role, content, timestamp, tool_calls if present.

**Files**: `src/pyclaw/channels/web/rest.py`
**Depends On**: 6.1
**QA**: Test: create session with 10 messages, paginate with limit=3, verify 4 pages.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 6.4: Tests: REST API

**Test Cases**:
1. Auth: missing → 401, invalid → 401, valid → 200
2. Sessions: POST/GET/DELETE lifecycle
3. Messages: pagination, empty session, non-existent session → 404
4. Admin token for admin endpoints

**Files**: `tests/unit/channels/web/test_rest.py`
**Depends On**: 6.1–6.3
**QA**: `pytest tests/unit/channels/web/test_rest.py -v` — all pass

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

### Group 7: OpenAI Compatible API

#### Task 7.1: OpenAI Request Mapping

**Description**: Create `src/pyclaw/channels/web/openai_compat.py` with request mapping.

**Mapping**:
```python
def openai_to_inbound(request: ChatCompletionRequest) -> tuple[InboundMessage, str]:
    # Extract last user message as user_message
    # Map model to workspace_id (or use default)
    # Map messages history to session context (or create new session per request)
    # Return (InboundMessage, session_key)
```

**OpenAI Request Schema** (subset):
```python
class ChatCompletionRequest(BaseModel):
    model: str
    messages: list[dict]  # [{role, content}]
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None
```

**Files**: `src/pyclaw/channels/web/openai_compat.py`
**Depends On**: 1.2
**QA**: Test: OpenAI request with 3 messages → InboundMessage with last user message. Test: stream flag preserved.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 7.2: OpenAI Response Mapping

**Description**: Map `AgentEvent` → OpenAI `chat.completion.chunk` SSE format.

**Mapping**:
| AgentEvent | OpenAI SSE |
|------------|-----------|
| `TextChunk(text)` | `{"choices": [{"delta": {"content": text}, "index": 0}]}` |
| `ToolCallStart(id, name, args)` | `{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": id, "function": {"name": name, "arguments": json(args)}}]}}]}` |
| `Done(final_message, usage)` | `{"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {...}}` then `data: [DONE]` |
| `ErrorEvent` | Close stream (SSE doesn't have error frames, use HTTP status for non-streaming) |

**Implementation**: `def agent_event_to_sse_chunk(event: AgentEvent, model: str, request_id: str) -> str | None`

**Files**: `src/pyclaw/channels/web/openai_compat.py`
**Depends On**: 1.2
**QA**: Test: each AgentEvent variant → valid OpenAI SSE JSON. Verify with OpenAI Python client parsing.

**Delegation Recommendation**:
- Category: `unspecified-high` — SSE format must be exact for client compatibility
- Skills: [`test-driven-development`]

---

#### Task 7.3: POST /v1/chat/completions (SSE Streaming)

**Description**: SSE streaming endpoint compatible with OpenAI API.

**Implementation**:
1. Parse `ChatCompletionRequest`
2. Map to `InboundMessage` via Task 7.1
3. Call `dispatch_message` → get `AsyncIterator[AgentEvent]`
4. Return `StreamingResponse(media_type="text/event-stream")` with `agent_event_to_sse_chunk` mapping

**Headers**: `Cache-Control: no-cache`, `Connection: keep-alive`, `Content-Type: text/event-stream`

**Files**: `src/pyclaw/channels/web/openai_compat.py`
**Depends On**: 7.1, 7.2, 4.2
**QA**: Test: `curl -N -H "Authorization: Bearer ..." -d '{"model":"gpt-4o","messages":[{"role":"user","content":"hi"}],"stream":true}' /v1/chat/completions` → valid SSE stream.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 7.4: POST /v1/chat/completions (Non-Streaming)

**Description**: Buffer all events and return a single JSON response.

**Implementation**: Consume the full `AgentEvent` stream, accumulate text, return standard OpenAI `ChatCompletion` response.

**Files**: `src/pyclaw/channels/web/openai_compat.py`
**Depends On**: 7.3
**QA**: Test: request with `stream: false` → single JSON response with `choices[0].message.content`.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 7.5: GET /v1/models

**Description**: Return available models from agent settings.

**Response**:
```json
{
  "object": "list",
  "data": [{"id": "gpt-4o", "object": "model", "created": 0, "owned_by": "pyclaw"}]
}
```

**Files**: `src/pyclaw/channels/web/openai_compat.py`
**Depends On**: None
**QA**: Test: GET /v1/models → valid response with at least default_model listed.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 7.6: Tests: OpenAI Compat

**Test Cases**:
1. Request mapping: various message formats
2. Response mapping: all AgentEvent variants → valid SSE
3. Streaming endpoint: receives valid SSE stream
4. Non-streaming: receives valid JSON
5. GET /v1/models: returns model list
6. Auth: missing token → 401

**Files**: `tests/unit/channels/web/test_openai_compat.py`
**Depends On**: 7.1–7.5
**QA**: `pytest tests/unit/channels/web/test_openai_compat.py -v` — all pass

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

### Group 8: Cluster Observation

#### Task 8.1: WorkerRegistry

**Description**: Create `src/pyclaw/channels/web/cluster.py` with in-memory worker tracking.

**Implementation**:
```python
@dataclass
class WorkerInfo:
    worker_id: str
    hostname: str
    started_at: str
    active_sessions: int
    active_connections: int

class WorkerRegistry:
    async def register(self, info: WorkerInfo) -> None: ...
    async def deregister(self, worker_id: str) -> None: ...
    async def heartbeat(self, worker_id: str, sessions: int, conns: int) -> None: ...
    async def list_workers(self) -> list[WorkerInfo]: ...
```

For single-instance, this is in-memory. For multi-instance (future), this would use Redis pub/sub.

**Files**: `src/pyclaw/channels/web/cluster.py`
**Depends On**: None
**QA**: Test: register → list → deregister → list empty.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 8.2: GET /api/admin/cluster

**Description**: Admin endpoint returning cluster status.

**Implementation**: Requires admin token auth. Returns `WorkerRegistry.list_workers()` as JSON.

**Files**: `src/pyclaw/channels/web/rest.py`
**Depends On**: 8.1, 1.3
**QA**: Test: with admin token → 200 + worker list. Without admin token → 403.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 8.3: WS Push cluster.status

**Description**: Push `cluster.status` message to admin-authenticated WS connections when cluster state changes.

**Implementation**: WorkerRegistry emits change events, WebSocket handler forwards to admin connections.

**Files**: `src/pyclaw/channels/web/websocket.py`, `src/pyclaw/channels/web/cluster.py`
**Depends On**: 8.1, 3.1
**QA**: Test: register worker → admin WS receives cluster.status message.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 8.4: Wire into App Lifespan

**Description**: Register worker on startup, deregister on shutdown in `app.py`.

**Implementation**: In `_lifespan`, create `WorkerRegistry`, register current worker, store on `app.state`. On shutdown, deregister.

**Files**: `src/pyclaw/app.py`
**Depends On**: 8.1
**QA**: Test: app startup → worker registered. App shutdown → worker deregistered.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`test-driven-development`]

---

#### Task 8.5: Tests: Cluster

**Test Cases**:
1. WorkerRegistry CRUD
2. Admin endpoint auth
3. WS push on change
4. Lifespan integration

**Files**: `tests/unit/channels/web/test_cluster.py`
**Depends On**: 8.1–8.4
**QA**: `pytest tests/unit/channels/web/test_cluster.py -v` — all pass

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

### Group 9: App Integration

#### Task 9.1: Mount Routers + CORS

**Description**: Wire all web channel routers into `app.py`.

**Implementation**:
1. Add `CORSMiddleware` with `WebSettings.cors_origins`
2. If `settings.channels.web.enabled`:
   - Mount REST router (`/api`)
   - Mount OpenAI compat router (`/v1`)
   - Mount WS endpoint (`/api/ws`)
   - Store ConnectionManager on `app.state`
3. Update health endpoint to include web channel status

**Files**: `src/pyclaw/app.py`
**Depends On**: 3.1, 6.1, 7.3
**QA**: Test: with web enabled, all endpoints accessible. Health endpoint shows web status.

**Delegation Recommendation**:
- Category: `unspecified-high`
- Skills: [`test-driven-development`]

---

#### Task 9.2: Update Config Example

**Description**: Update `configs/pyclaw.example.json` with new web channel fields.

**Current** (verified at line 61): `"web": { "enabled": false, "authToken": "" }`

**Updated**:
```json
"web": {
  "enabled": false,
  "authToken": "",
  "adminToken": "",
  "maxConnectionsPerUser": 3,
  "heartbeatIntervalS": 30,
  "heartbeatTimeoutS": 90,
  "replayBufferTtlS": 300,
  "corsOrigins": ["*"]
}
```

**Files**: `configs/pyclaw.example.json`
**Depends On**: 1.1
**QA**: `python -c "import json; d=json.load(open('configs/pyclaw.example.json')); assert 'adminToken' in d['channels']['web']; print('OK')"`

**Delegation Recommendation**:
- Category: `quick`
- Skills: [] — trivial JSON edit

---

#### Task 9.3: Integration Tests

**Description**: End-to-end integration tests using FastAPI TestClient.

**Test Cases**:
1. WS: connect → chat.send → receive streaming → done
2. REST: create session → GET messages → DELETE session
3. OpenAI: POST /v1/chat/completions stream → valid SSE
4. OpenAI: POST /v1/chat/completions non-stream → valid JSON
5. Cross-channel: session created via REST visible in WS ready message

**Files**: `tests/integration/test_web_channel.py`
**Depends On**: 9.1
**QA**: `pytest tests/integration/test_web_channel.py -v` — all pass

**Delegation Recommendation**:
- Category: `deep` — complex async integration testing
- Skills: [`test-driven-development`, `verification-before-completion`]

---

#### Task 9.4: Baseline Regression

**Description**: Verify all existing 495 tests still pass after web channel integration.

**Implementation**: Run full test suite, fix any regressions.

**Files**: No new files
**Depends On**: 9.1
**QA**: `pytest tests/ --ignore=tests/e2e -x -q` — 495+ tests pass (original + new)

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`verification-before-completion`, `systematic-debugging`]

---

### Group 10: Frontend

#### Task 10.1: Init Vite Project

**Description**: Create `frontend/` directory with Vite + React + TypeScript.

```bash
npm create vite@latest frontend -- --template react-ts
cd frontend && npm install
```

**Additional deps**: `npm install zustand` (state management, lightweight)

**Files**: `frontend/` (new directory)
**Depends On**: None (but practically after 3.7 and 6.4 for API stability)
**QA**: `cd frontend && npm run build` — builds successfully

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.2: WS Client Hook

**Description**: Create `frontend/src/hooks/useWebSocket.ts`.

**Implementation**: Custom React hook managing WS lifecycle:
- Connect with token
- Handle hello/identify/ready flow
- Auto-reconnect with resume_seq
- Heartbeat management
- Message event emitter
- Return `{connected, send, messages, sessionIds}`

**Files**: `frontend/src/hooks/useWebSocket.ts`
**Depends On**: 10.1
**QA**: Manual: connect to running backend, verify ready message received in browser console.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.3: Session Sidebar

**Description**: `frontend/src/components/SessionSidebar.tsx` — list sessions, create new, select active.

**Files**: `frontend/src/components/SessionSidebar.tsx`
**Depends On**: 10.1, 10.2
**QA**: Visual: sidebar shows sessions, clicking selects, "New Session" button creates session via REST API.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.4: Chat Area (Streaming)

**Description**: `frontend/src/components/ChatArea.tsx` — message input, streaming display, auto-scroll.

**Implementation**: Render WS messages as they arrive. Show markdown. Auto-scroll to bottom. Input box with Enter-to-send.

**Files**: `frontend/src/components/ChatArea.tsx`
**Depends On**: 10.1, 10.2
**QA**: Visual: type message → see streaming response appear character by character.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.5: Tool Call Display

**Description**: `frontend/src/components/ToolCallDisplay.tsx` — show tool executions inline.

**Implementation**: Collapsible section showing tool name, arguments (as code block), result (as code block), timing.

**Files**: `frontend/src/components/ToolCallDisplay.tsx`
**Depends On**: 10.4
**QA**: Visual: tool call shows name + args, expandable result.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.6: Tool Approval Modal

**Description**: `frontend/src/components/ToolApprovalModal.tsx` — modal requesting user approval for dangerous tools.

**Implementation**: Modal shows tool name, arguments, Approve/Reject buttons. Sends `tool.approve` WS message.

**Files**: `frontend/src/components/ToolApprovalModal.tsx`
**Depends On**: 10.4, 10.2
**QA**: Visual: modal appears on tool_approval_request, approve sends approval, reject sends rejection.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.7: Abort Button

**Description**: Abort button that appears during agent processing.

**Implementation**: Show "Stop" button when agent is running. On click, send `chat.abort` WS message. Hide when done.

**Files**: `frontend/src/components/ChatArea.tsx` (modify)
**Depends On**: 10.4
**QA**: Visual: button appears during streaming, click stops the stream.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.8: Cluster Panel

**Description**: Admin panel showing cluster status.

**Implementation**: Show worker list from `cluster.status` WS messages. Display worker_id, hostname, active sessions/connections.

**Files**: `frontend/src/components/ClusterPanel.tsx`
**Depends On**: 10.2
**QA**: Visual: panel shows worker info, updates on change.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.9: Theme Toggle

**Description**: Dark/light mode toggle with CSS variables.

**Files**: `frontend/src/components/ThemeToggle.tsx`, `frontend/src/styles/`
**Depends On**: 10.1
**QA**: Visual: toggle switches between dark and light themes.

**Delegation Recommendation**:
- Category: `visual-engineering`
- Skills: [`frontend-ui-ux`]

---

#### Task 10.10: Vite Config

**Description**: Configure Vite for proxying to backend in dev, production build output.

**Implementation**:
```typescript
// vite.config.ts
export default defineConfig({
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
      '/v1': 'http://localhost:8000',
      '/api/ws': { target: 'ws://localhost:8000', ws: true }
    }
  },
  build: { outDir: '../static' }
})
```

**Files**: `frontend/vite.config.ts`
**Depends On**: 10.1
**QA**: `cd frontend && npm run dev` — proxy works, API calls reach backend.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`frontend-ui-ux`]

---

### Group 11: Docker

#### Task 11.1: Dockerfile (multi-stage)

**Description**: Multi-stage Dockerfile: (1) frontend build, (2) Python production image.

```dockerfile
# Stage 1: Frontend
FROM node:20-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/ .
RUN npm ci && npm run build

# Stage 2: Backend
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml .
RUN pip install --no-cache-dir .
COPY src/ src/
COPY --from=frontend /app/static static/
CMD ["uvicorn", "pyclaw.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
```

**Files**: `Dockerfile`
**Depends On**: 9.4, 10.x
**QA**: `docker build -t pyclaw .` — builds successfully.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [] — standard Dockerfile

---

#### Task 11.2: docker-compose.yml

**Description**: Docker Compose with pyclaw + Redis.

```yaml
services:
  pyclaw:
    build: .
    ports: ["8000:8000"]
    environment:
      PYCLAW_STORAGE_SESSION_BACKEND: redis
      PYCLAW_REDIS_HOST: redis
      PYCLAW_CHANNELS_WEB_ENABLED: "true"
      PYCLAW_CHANNELS_WEB_AUTH_TOKEN: "${AUTH_TOKEN}"
    depends_on: [redis]
  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
```

**Files**: `docker-compose.yml`
**Depends On**: 11.1
**QA**: `docker compose up -d && curl localhost:8000/health` → `{"status":"ok",...}`

**Delegation Recommendation**:
- Category: `quick`
- Skills: []

---

#### Task 11.3: nginx.conf Example

**Description**: Example nginx config for WebSocket proxying.

**Files**: `configs/nginx.example.conf`
**Depends On**: None
**QA**: Config includes `proxy_set_header Upgrade`, `proxy_http_version 1.1`, `proxy_set_header Connection "upgrade"`.

**Delegation Recommendation**:
- Category: `quick`
- Skills: []

---

#### Task 11.4: Smoke Test

**Description**: Automated smoke test for Docker deployment.

**Implementation**: Script that:
1. `docker compose up -d`
2. Wait for health check
3. `curl /health` → verify ok
4. WS connect + identify (using `websocat` or Python script)
5. `docker compose down`

**Files**: `scripts/smoke_test.sh`
**Depends On**: 11.1, 11.2
**QA**: `bash scripts/smoke_test.sh` → exits 0.

**Delegation Recommendation**:
- Category: `quick`
- Skills: [`verification-before-completion`]

---

## Commit Strategy

Atomic commits per group completion:

1. **After Group 1**: `feat(web): add WebSocket protocol types, settings, and auth module`
2. **After Group 2**: `feat(core): add tool approval hook to agent runner`
3. **After Group 3**: `feat(web): implement WebSocket endpoint with lifecycle and heartbeat`
4. **After Group 4**: `feat(web): implement chat flow with streaming, abort, and tool approval`
5. **After Group 5**: `feat(web): implement disconnect/resume with Redis replay buffer`
6. **After Group 6**: `feat(web): add REST API for session management`
7. **After Group 7**: `feat(web): add OpenAI-compatible API endpoint`
8. **After Group 8**: `feat(web): add cluster observation endpoints`
9. **After Group 9**: `feat(web): integrate all routers and verify baseline`
10. **After Group 10**: `feat(web): add React frontend with WebSocket client`
11. **After Group 11**: `feat(web): add Docker deployment configuration`

Each commit must pass: `pytest tests/ --ignore=tests/e2e -x -q`

---

## Success Criteria

1. ✅ All existing 495 tests pass (baseline regression)
2. ✅ New unit tests for every group pass
3. ✅ Integration test: WS connect → chat → stream → done
4. ✅ Integration test: OpenAI SSE streaming works with `openai` Python client
5. ✅ Integration test: tool approval flow works end-to-end
6. ✅ Integration test: disconnect → reconnect → resume works
7. ✅ Frontend builds and runs
8. ✅ Docker builds and smoke test passes
9. ✅ `ruff check src/ tests/` — no lint errors
10. ✅ `mypy src/pyclaw/` — no type errors

---

## Final Verification Wave

After all tasks complete:
```bash
# Full test suite
pytest tests/ --ignore=tests/e2e -x -q

# Lint
ruff check src/ tests/

# Type check
mypy src/pyclaw/

# Frontend build
cd frontend && npm run build

# Docker smoke test
bash scripts/smoke_test.sh
```

---

## TODO List (ADD THESE)

> CALLER: Add these TODOs using TodoWrite and execute by wave.

### Wave 1 (Start Immediately — No Dependencies)

- [ ] **1.1 Extend WebSettings**
  - What: Add admin_token, max_connections_per_user, heartbeat_interval_s, heartbeat_timeout_s, replay_buffer_ttl_s, cors_origins fields to WebSettings in settings.py
  - Depends: None
  - Blocks: 1.3, 1.4, 9.2
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: `python -c "from pyclaw.infra.settings import WebSettings; s = WebSettings(authToken='t', adminToken='a'); assert s.max_connections_per_user == 3"`

- [ ] **1.2 WebSocket Protocol Types**
  - What: Create src/pyclaw/channels/web/protocol.py with all client→server and server→client message types as Pydantic models with discriminated union on `op` field
  - Depends: None
  - Blocks: 3.1, 4.1, 4.2, 7.1, 7.2
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_protocol.py -v`

- [ ] **2.1 Core: Tool Approval AgentEvent**
  - What: Add ToolApprovalRequest, ToolApprovalResponse models to models/agent.py. Add ApprovalCallback Protocol. Update AgentEvent union.
  - Depends: None
  - Blocks: 2.2, 2.3
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: `python -c "from pyclaw.models import ToolApprovalRequest; print('OK')"` + existing tests pass

- [ ] **5.1 Redis Replay Buffer**
  - What: Create src/pyclaw/channels/web/replay_buffer.py with ReplayBuffer class using Redis sorted sets (ZADD/ZRANGEBYSCORE)
  - Depends: None
  - Blocks: 5.2, 5.3, 5.5
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Unit test: append + get_since + cleanup

- [ ] **7.5 GET /v1/models**
  - What: Simple endpoint returning available models from agent settings in OpenAI format
  - Depends: None
  - Blocks: 7.6
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_openai_compat.py::test_models_endpoint -v`

- [ ] **8.1 WorkerRegistry**
  - What: Create src/pyclaw/channels/web/cluster.py with WorkerInfo dataclass and WorkerRegistry class (register/deregister/heartbeat/list)
  - Depends: None
  - Blocks: 8.2, 8.3, 8.4
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Unit test: register → list → deregister → empty

### Wave 2 (After Wave 1)

- [ ] **1.3 Auth Module**
  - What: Create src/pyclaw/channels/web/auth.py with verify_bearer_token, verify_admin_token, FastAPI Depends (require_auth, require_admin) using secrets.compare_digest
  - Depends: 1.1
  - Blocks: 1.4, 3.1, 6.1, 8.2
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_auth.py -v`

- [ ] **2.2 Core: Tool Approval Hook in Runner**
  - What: Add optional approval_callback param to run_agent_stream. Between ToolCallStart yield and execute_tool_calls, if callback present, yield ToolApprovalRequest and await response. Must not break existing 495 tests.
  - Depends: 2.1
  - Blocks: 4.5, 2.3
  - Category: `deep`
  - Skills: [`test-driven-development`, `systematic-debugging`]
  - QA: `pytest tests/ --ignore=tests/e2e -x -q` — all 495+ pass

- [ ] **7.1 OpenAI Request Mapping**
  - What: ChatCompletionRequest model + openai_to_inbound() function in openai_compat.py
  - Depends: 1.2
  - Blocks: 7.3
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Unit test for mapping various OpenAI request formats

- [ ] **7.2 OpenAI Response Mapping**
  - What: agent_event_to_sse_chunk() function mapping AgentEvent → OpenAI SSE delta format
  - Depends: 1.2
  - Blocks: 7.3
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Unit test for each AgentEvent variant → valid SSE JSON

- [ ] **9.2 Update Config Example**
  - What: Add new web channel fields to configs/pyclaw.example.json
  - Depends: 1.1
  - Blocks: None
  - Category: `quick`
  - Skills: []
  - QA: JSON parse succeeds, new fields present

### Wave 3 (After Wave 2)

- [ ] **1.4 Tests: Settings + Protocol + Auth**
  - What: Write tests for all Group 1 outputs in tests/unit/channels/web/
  - Depends: 1.1, 1.2, 1.3
  - Blocks: None
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/ -v`

- [ ] **2.3 Core: Tool Approval Tests**
  - What: Test approval_callback=None (unchanged), approved=True (executes), approved=False (skips), timeout (rejects). Regression test all existing tests.
  - Depends: 2.1, 2.2
  - Blocks: None
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/core/agent/test_tool_approval.py -v`

- [ ] **3.1 WS Endpoint + Connection Manager**
  - What: Implement WebSocket endpoint /api/ws in websocket.py with WebSocketConnection dataclass and ConnectionManager class
  - Depends: 1.2, 1.3
  - Blocks: 3.2–3.7, 8.3, 9.1
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: WS connect → receive hello message

- [ ] **6.1 REST Router + Auth Dependency**
  - What: Create APIRouter(prefix="/api") in rest.py with auth dependency injection
  - Depends: 1.3
  - Blocks: 6.2, 6.3, 8.2, 9.1
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: unauthenticated → 401

- [ ] **8.2 GET /api/admin/cluster**
  - What: Admin-authenticated endpoint returning WorkerRegistry.list_workers() as JSON
  - Depends: 8.1, 1.3
  - Blocks: 8.5
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: admin token → 200, user token → 403

### Wave 4 (After Wave 3)

- [ ] **3.2 Connection Lifecycle**
  - What: hello→identify→ready state machine with 10s identify timeout, token verification
  - Depends: 3.1
  - Blocks: 3.4, 5.3
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: valid token → ready. Invalid → closed 4003. Timeout → closed 4001.

- [ ] **3.3 Heartbeat**
  - What: Heartbeat ping/pong with configurable interval and timeout, auto-disconnect
  - Depends: 3.1
  - Blocks: 3.7
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: heartbeat → ack. No heartbeat → disconnect.

- [ ] **3.4 Message Dispatch Loop**
  - What: Match on op field to route to handlers (heartbeat, chat.send, chat.abort, tool.approve, unknown)
  - Depends: 3.1, 3.2
  - Blocks: 4.1, 4.4
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: known ops dispatched, unknown → error

- [ ] **3.5 Connection Registry**
  - What: Per-user connection tracking with max N enforcement (close oldest on overflow)
  - Depends: 3.1
  - Blocks: 3.7
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: 4 connections with max=3 → first closed with 4005

- [ ] **3.6 Seq Assignment**
  - What: Atomic per-connection sequence counter for outbound messages
  - Depends: 3.1
  - Blocks: 3.7, 5.2
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: 3 messages → seq 1,2,3

- [ ] **6.2 GET/POST/DELETE Sessions**
  - What: Session CRUD using SessionRouter + SessionStore
  - Depends: 6.1
  - Blocks: 6.4
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: POST→GET→DELETE lifecycle

- [ ] **6.3 GET Messages (paginated)**
  - What: GET /api/sessions/{id}/messages with before+limit pagination
  - Depends: 6.1
  - Blocks: 6.4
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: pagination with limit=3 over 10 messages

- [ ] **8.3 WS Push cluster.status**
  - What: Push cluster.status to admin WS connections on worker registry changes
  - Depends: 8.1, 3.1
  - Blocks: 8.5
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: register worker → admin WS receives update

- [ ] **8.4 Wire into App Lifespan**
  - What: Register/deregister worker in app.py lifespan, store WorkerRegistry on app.state
  - Depends: 8.1
  - Blocks: 8.5
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: startup → registered, shutdown → deregistered

### Wave 5 (After Wave 4)

- [ ] **3.7 Tests: WS Core**
  - What: Full lifecycle test, auth rejection, max connections, heartbeat timeout, seq ordering
  - Depends: 3.1–3.6
  - Blocks: 10.x
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_websocket.py -v`

- [ ] **4.1 Chat.send Handler**
  - What: Handle chat.send → build session key → SessionRouter → InboundMessage → dispatch_message → stream events
  - Depends: 3.4, 1.2
  - Blocks: 4.2–4.5
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: chat.send → receive chat.text + chat.done

- [ ] **5.2 Wire Buffer into Send Path**
  - What: Modify send_message() to store in replay buffer before sending
  - Depends: 5.1, 3.6
  - Blocks: 5.3
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: message sent → appears in buffer

- [ ] **6.4 Tests: REST API**
  - What: Auth, session CRUD, pagination, 404 handling
  - Depends: 6.1–6.3
  - Blocks: 10.x
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_rest.py -v`

- [ ] **8.5 Tests: Cluster**
  - What: WorkerRegistry CRUD, admin auth, WS push, lifespan
  - Depends: 8.1–8.4
  - Blocks: None
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_cluster.py -v`

### Wave 6 (After Wave 5)

- [ ] **4.2 Event Streaming Serialization**
  - What: Map AgentEvent variants to WS protocol messages via stream_to_ws() function
  - Depends: 4.1, 1.2
  - Blocks: 4.5, 7.3
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: each AgentEvent → correct WS message

- [ ] **4.3 Per-session Lock**
  - What: RedisLockManager.acquire before dispatch, release on completion. session_busy error on conflict.
  - Depends: 4.1
  - Blocks: 4.6
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: concurrent chat.send → second gets session_busy

- [ ] **4.4 Chat.abort Handler**
  - What: Track abort events per session, set on chat.abort, runner yields aborted ErrorEvent
  - Depends: 4.1, 3.4
  - Blocks: 4.6
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: start chat → abort → receive error with "aborted"

- [ ] **5.3 Resume Handler**
  - What: On identify with resume_seq, replay buffered messages, then send ready
  - Depends: 5.1, 5.2, 3.2
  - Blocks: 5.4, 5.6
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: disconnect → reconnect with resume_seq → missed messages replayed

- [ ] **5.5 Buffer Cleanup Background Task**
  - What: Periodic asyncio task to clean expired replay buffers
  - Depends: 5.1
  - Blocks: 5.6
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: buffers expire after TTL

### Wave 7 (After Wave 6)

- [ ] **4.5 Tool Approval WS Flow**
  - What: WebSocketApprovalCallback implementing ApprovalCallback Protocol. On ToolApprovalRequest → send WS message → await tool.approve from client → return response. Timeout/disconnect → reject.
  - Depends: 4.1, 4.2, 2.2
  - Blocks: 4.6
  - Category: `deep`
  - Skills: [`test-driven-development`, `systematic-debugging`]
  - QA: Test: approve → execute. Reject → skip. Timeout → reject. Disconnect → reject.

- [ ] **5.4 Reconnect Full Fallback**
  - What: When buffer expired, send ready with resumed:false, client fetches full state via REST
  - Depends: 5.3
  - Blocks: 5.6
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: reconnect after TTL → ready with resumed:false

- [ ] **7.3 POST /v1/chat/completions (SSE)**
  - What: Streaming endpoint using dispatch_message + agent_event_to_sse_chunk + StreamingResponse
  - Depends: 7.1, 7.2, 4.2
  - Blocks: 7.4, 7.6, 9.1
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Test: valid SSE stream received with correct format

- [ ] **5.6 Tests: Disconnect/Resume**
  - What: Normal resume, partial resume, expired fallback, cleanup, race conditions
  - Depends: 5.1–5.5
  - Blocks: None
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_resume.py -v`

### Wave 8 (After Wave 7)

- [ ] **4.6 Tests: Chat Flow**
  - What: Full chat pipeline tests: streaming, tool calls, concurrent lock, abort, tool approval (approve/reject/timeout/disconnect)
  - Depends: 4.1–4.5
  - Blocks: None
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_chat_flow.py -v`

- [ ] **7.4 POST /v1/chat/completions (non-stream)**
  - What: Buffer all events, return single ChatCompletion JSON response
  - Depends: 7.3
  - Blocks: 7.6
  - Category: `quick`
  - Skills: [`test-driven-development`]
  - QA: Test: stream:false → single JSON with choices[0].message.content

- [ ] **7.6 Tests: OpenAI Compat**
  - What: Request mapping, response mapping, streaming endpoint, non-streaming, models, auth
  - Depends: 7.1–7.5
  - Blocks: None
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: `pytest tests/unit/channels/web/test_openai_compat.py -v`

### Wave 9 (After Wave 8)

- [ ] **9.1 Mount Routers + CORS**
  - What: Wire REST/OpenAI/WS routers into app.py. Add CORSMiddleware. Update health endpoint.
  - Depends: 3.1, 6.1, 7.3
  - Blocks: 9.3, 9.4
  - Category: `unspecified-high`
  - Skills: [`test-driven-development`]
  - QA: Health endpoint shows web status. All endpoints accessible.

### Wave 10 (After Wave 9)

- [ ] **9.3 Integration Tests**
  - What: Full pipeline tests: WS chat, REST CRUD, OpenAI streaming+non-streaming, cross-channel session visibility
  - Depends: 9.1
  - Blocks: None
  - Category: `deep`
  - Skills: [`test-driven-development`, `verification-before-completion`]
  - QA: `pytest tests/integration/test_web_channel.py -v`

- [ ] **9.4 Baseline Regression**
  - What: Run full test suite, verify all 495+ tests pass
  - Depends: 9.1
  - Blocks: 11.x
  - Category: `quick`
  - Skills: [`verification-before-completion`, `systematic-debugging`]
  - QA: `pytest tests/ --ignore=tests/e2e -x -q` → 495+ pass

### Wave 11 (After Wave 10 — Frontend, can parallelize all)

- [ ] **10.1 Init Vite Project** — Category: `quick`, Skills: [`frontend-ui-ux`]
- [ ] **10.2 WS Client Hook** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.3 Session Sidebar** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.4 Chat Area** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.5 Tool Call Display** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.6 Tool Approval Modal** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.7 Abort Button** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.8 Cluster Panel** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.9 Theme Toggle** — Category: `visual-engineering`, Skills: [`frontend-ui-ux`]
- [ ] **10.10 Vite Config** — Category: `quick`, Skills: [`frontend-ui-ux`]

### Wave 12 (After Wave 11 — Docker)

- [ ] **11.1 Dockerfile** — Category: `quick`, Skills: []
- [ ] **11.2 docker-compose.yml** — Category: `quick`, Skills: []
- [ ] **11.3 nginx.conf example** — Category: `quick`, Skills: []
- [ ] **11.4 Smoke Test** — Category: `quick`, Skills: [`verification-before-completion`]

## Execution Instructions

1. **Wave 1** (6 tasks in parallel):
   ```
   task(category="quick", load_skills=["test-driven-development"], prompt="Task 1.1: ...")
   task(category="quick", load_skills=["test-driven-development"], prompt="Task 1.2: ...")
   task(category="quick", load_skills=["test-driven-development"], prompt="Task 2.1: ...")
   task(category="quick", load_skills=["test-driven-development"], prompt="Task 5.1: ...")
   task(category="quick", load_skills=["test-driven-development"], prompt="Task 7.5: ...")
   task(category="quick", load_skills=["test-driven-development"], prompt="Task 8.1: ...")
   ```

2. **Wave 2** (5 tasks in parallel):
   ```
   task(category="quick", load_skills=["test-driven-development"], prompt="Task 1.3: ...")
   task(category="deep", load_skills=["test-driven-development", "systematic-debugging"], prompt="Task 2.2: ...")
   task(category="unspecified-high", load_skills=["test-driven-development"], prompt="Task 7.1: ...")
   task(category="unspecified-high", load_skills=["test-driven-development"], prompt="Task 7.2: ...")
   task(category="quick", prompt="Task 9.2: ...")
   ```

3. **Continue per wave until Wave 12 completes**

4. **Final QA**: Run full verification suite
   ```bash
   pytest tests/ --ignore=tests/e2e -x -q
   ruff check src/ tests/
   mypy src/pyclaw/
   cd frontend && npm run build
   bash scripts/smoke_test.sh
   ```

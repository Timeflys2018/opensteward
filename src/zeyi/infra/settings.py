from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from zeyi.models import (
    CompactionConfig,
    PromptBudgetConfig,
    RetryConfig,
    TimeoutConfig,
    ToolsConfig,
)

from zeyi.integrations.mcp.settings import McpSettings


def _default_mcp_settings() -> McpSettings:
    return McpSettings()

CONFIG_SEARCH_PATHS = [
    "zeyi.json",
    "configs/zeyi.json",
]

DEFAULT_DATA_ROOT = "~/.opensteward"

DATA_ROOT_ENV_VAR = "ZEYI_DATA_ROOT"


def default_data_root() -> Path:
    """不构造整个 ``Settings`` 就能拿到的数据根，供各处兜底默认值使用。"""
    raw = os.environ.get(DATA_ROOT_ENV_VAR) or DEFAULT_DATA_ROOT
    return Path(raw).expanduser()


_DEPRECATION_WARNING_FIRED: dict[str, bool] = {}


def _maybe_warn_legacy_home_dir(
    *,
    setting_name: str,
    effective_path: str,
    default_path: str,
    legacy_path: str,
) -> None:
    if _DEPRECATION_WARNING_FIRED.get(setting_name):
        return
    if effective_path != default_path:
        return
    try:
        legacy = Path(legacy_path).expanduser()
        new = Path(default_path).expanduser()
        legacy_populated = legacy.is_dir() and any(legacy.iterdir())
        new_populated = new.is_dir() and any(new.iterdir())
        if legacy_populated and not new_populated:
            count = sum(1 for _ in legacy.iterdir())
            logger = logging.getLogger("zeyi.settings")
            logger.warning(
                "legacy %s detected (%d items) but %s is empty. "
                "Migrate with: mv %s %s   "
                "(or: ln -s %s %s)   "
                "Or override %s in zeyi.json to suppress this warning.",
                legacy_path,
                count,
                default_path,
                legacy_path,
                default_path,
                legacy_path,
                default_path,
                setting_name,
            )
            _DEPRECATION_WARNING_FIRED[setting_name] = True
    except Exception:
        pass


class RedisSettings(BaseSettings):
    enabled: bool = False
    host: str = "localhost"
    port: int = 6379
    password: str | None = None
    url: str = ""
    key_prefix: str = Field("zeyi:", alias="keyPrefix")
    transcript_retention_days: int = Field(7, alias="transcriptRetentionDays")

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_REDIS_",
        populate_by_name=True,
    )

    @property
    def ttl_seconds(self) -> int:
        return self.transcript_retention_days * 86_400

    def build_url(self) -> str:
        if self.url:
            return self.url
        if self.password:
            return f"redis://:{self.password}@{self.host}:{self.port}"
        return f"redis://{self.host}:{self.port}"


class DatabaseSettings(BaseSettings):
    url: str = ""

    model_config = SettingsConfigDict(env_prefix="ZEYI_DATABASE_")


class StorageSettings(BaseSettings):
    #: 会话必须落盘。默认内存意味着服务重启就丢光对话历史——对"长期记住你"的产品
    #: 是数据丢失，不是配置口味。SDK 侧（zeyi._client）的默认本来就是 sqlite。
    session_backend: str = "sqlite"
    memory_backend: str = "sqlite"
    lock_backend: str = "file"

    model_config = SettingsConfigDict(env_prefix="ZEYI_STORAGE_")


class MemorySettings(BaseSettings):
    base_dir: str = Field("~/.opensteward/memory", alias="baseDir")
    l1_max_entries: int = 30
    l1_max_chars: int = 3000
    l1_ttl_seconds: int = 2_592_000  # 30 days
    search_l2_quota: int = 3
    search_l3_quota: int = 2
    search_fts_min_query_chars: int = 3
    archive_max_results: int = 5
    archive_min_similarity: float = 0.5
    archive_min_results: int = 1
    archive_enabled: bool = True
    naming_policy: Literal["human", "hash"] = Field("human", alias="namingPolicy")

    model_config = SettingsConfigDict(env_prefix="ZEYI_MEMORY_", populate_by_name=True)


class CuratorSettings(BaseSettings):
    """Curator 生命周期管理配置。"""

    enabled: bool = True
    check_interval_seconds: int = Field(3600, alias="checkIntervalSeconds")
    interval_seconds: int = Field(604800, alias="intervalSeconds")
    stale_after_days: int = Field(30, alias="staleAfterDays")
    archive_after_days: int = Field(90, alias="archiveAfterDays")

    graduation_enabled: bool = Field(True, alias="graduationEnabled")
    graduation_mode: str = Field("template", alias="graduationMode")
    graduation_model: str | None = Field(None, alias="graduationModel")
    promotion_min_use_count: int = Field(5, alias="promotionMinUseCount")
    promotion_min_days: int = Field(7, alias="promotionMinDays")

    llm_review_enabled: bool = Field(False, alias="llmReviewEnabled")
    llm_review_model: str | None = Field(None, alias="llmReviewModel")
    llm_review_interval_seconds: int = Field(1209600, alias="llmReviewIntervalSeconds")
    llm_review_actions: list[str] = Field(
        default_factory=lambda: ["promote"], alias="llmReviewActions"
    )
    llm_review_max_batch: int = Field(20, alias="llmReviewMaxBatch")

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_CURATOR_",
        populate_by_name=True,
        extra="ignore",
    )


class EvolutionSettings(BaseSettings):
    """Self-evolution SOP extraction configuration."""

    enabled: bool = True
    extraction_model: str | None = None
    max_candidates: int = 100
    min_tool_calls_for_extraction: int = Field(2, alias="minToolCallsForExtraction")
    dedup_overlap_threshold: float = Field(0.6, alias="dedupOverlapThreshold")
    max_sops_per_extraction: int = Field(5, alias="maxSopsPerExtraction")
    description_max_chars: int = Field(150, alias="descriptionMaxChars")
    procedure_max_chars: int = Field(5000, alias="procedureMaxChars")
    curator: CuratorSettings = Field(default_factory=lambda: CuratorSettings())

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_EVOLUTION_",
        populate_by_name=True,
        extra="ignore",
    )


class EmbeddingSettings(BaseSettings):
    model: str = ""
    api_key: str = Field("", alias="apiKey")
    base_url: str = Field("", alias="baseURL")
    dimensions: int = 4096

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_EMBEDDING_",
        populate_by_name=True,
    )


class ModelModalities(BaseModel):
    input: set[str] = Field(default_factory=lambda: {"text"})
    output: set[str] = Field(default_factory=lambda: {"text"})

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class ModelEntry(BaseModel):
    modalities: ModelModalities = Field(default_factory=ModelModalities)

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class ProviderSettings(BaseSettings):
    api_key: str | None = Field(default=None, alias="apiKey")
    base_url: str | None = Field(default=None, alias="baseURL")
    models: dict[str, ModelEntry] = Field(default_factory=dict)
    prefixes: list[str] = Field(default_factory=list)
    litellm_provider: str | None = Field(default=None, alias="litellmProvider")

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("models", mode="before")
    @classmethod
    def _reject_legacy_list_form(cls, value):
        if isinstance(value, list):
            raise ValueError(
                "ProviderSettings.models must be a dict {model_id: ModelEntry}, got list. "
                'Migration: change "models": [...] to '
                '"models": {model_id: {"modalities": {"input": [...], "output": [...]}}}. '
                "See configs/zeyi.example.json."
            )
        return value


class AgentSettings(BaseSettings):
    default_model: str = "gpt-4o"
    max_context_tokens: int = 128000
    compaction_threshold: float = 0.8
    providers: dict[str, ProviderSettings] = Field(default_factory=dict)
    default_provider: str | None = None
    unknown_prefix_policy: Literal["fail", "default"] = "fail"
    max_iterations: int = 50
    timeouts: TimeoutConfig = Field(default_factory=TimeoutConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    compaction: CompactionConfig = Field(default_factory=CompactionConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    prompt_budget: PromptBudgetConfig = Field(
        default_factory=PromptBudgetConfig, alias="promptBudget"
    )

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_AGENT_", extra="ignore", populate_by_name=True
    )


class ServerSettings(BaseSettings):
    host: str = "127.0.0.1"
    port: int = 8000

    model_config = SettingsConfigDict(env_prefix="ZEYI_SERVER_")


class FeishuStreamingConfig(BaseModel):
    """Streaming card configuration — passed directly to Feishu CardKit API."""

    print_frequency_ms: int = Field(50, alias="printFrequencyMs")
    print_step: int = Field(2, alias="printStep")
    print_strategy: str = Field("fast", alias="printStrategy")
    summary: str = Field("", alias="summary")
    throttle_ms: int = Field(100, alias="throttleMs")

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class FeishuSettings(BaseSettings):
    enabled: bool = False
    app_id: str = Field("", alias="appId")
    app_secret: str = Field("", alias="appSecret")
    session_scope: str = Field("chat", alias="sessionScope")
    group_context: str = Field("recent", alias="groupContext")
    group_context_size: int = Field(20, alias="groupContextSize")
    idle_minutes: int = Field(0, alias="idleMinutes")
    streaming: FeishuStreamingConfig = Field(default_factory=lambda: FeishuStreamingConfig())
    default_permission_tier: Literal["read-only", "approval", "yolo"] = Field(
        "approval", alias="defaultPermissionTier"
    )
    """Default tier for Feishu turns. Mirrors :attr:`WebSettings.default_permission_tier`."""

    tool_approval_timeout_seconds: int = Field(60, alias="toolApprovalTimeoutSeconds")
    """Seconds the Feishu CardKit countdown runs before auto-denying."""

    tools_requiring_approval: list[str] = Field(
        default_factory=lambda: ["bash", "write", "edit"],
        alias="toolsRequiringApproval",
    )
    """Tools that trigger Feishu CardKit approval card under ``approval`` tier."""

    users: list["FeishuUserConfig"] = Field(default_factory=list)

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class WebUserConfig(BaseModel):
    id: str
    password: str
    role: Literal["admin", "member"] = "member"
    tier_default: Literal["read-only", "approval", "yolo"] | None = Field(
        None, alias="tierDefault"
    )
    tools_requiring_approval: list[str] | None = Field(
        None, alias="toolsRequiringApproval"
    )
    env_allowlist: list[str] | None = Field(None, alias="envAllowlist")
    sandbox_overrides: dict | None = Field(None, alias="sandboxOverrides")

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class FeishuUserConfig(BaseModel):
    open_id: str = Field(..., alias="openId")
    role: Literal["admin", "member"] = "member"
    tier_default: Literal["read-only", "approval", "yolo"] | None = Field(
        None, alias="tierDefault"
    )
    tools_requiring_approval: list[str] | None = Field(
        None, alias="toolsRequiringApproval"
    )
    env_allowlist: list[str] | None = Field(None, alias="envAllowlist")
    sandbox_overrides: dict | None = Field(None, alias="sandboxOverrides")

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class WebSettings(BaseSettings):
    enabled: bool = False
    auth_token: str = Field("", alias="authToken")
    jwt_secret: str = Field("change-me-in-production", alias="jwtSecret")
    admin_token: str = Field("", alias="adminToken")
    heartbeat_interval: int = Field(30, alias="heartbeatInterval")
    pong_timeout: int = Field(10, alias="pongTimeout")
    max_connections_per_user: int = Field(3, alias="maxConnectionsPerUser")
    default_permission_tier: Literal["read-only", "approval", "yolo"] = Field(
        "approval", alias="defaultPermissionTier"
    )
    """Default tier when ``chat.send`` arrives without an explicit ``tier`` field."""

    tool_approval_timeout_seconds: int = Field(60, alias="toolApprovalTimeoutSeconds")
    """Seconds the runner waits for an approval decision before auto-denying."""

    tools_requiring_approval: list[str] = Field(
        default_factory=lambda: ["bash", "write", "edit"],
        alias="toolsRequiringApproval",
    )
    """Tools that trigger approval flow under ``approval`` tier.

    Read by ``WebToolApprovalHook`` to decide which tool calls require user
    prompt. Was dead code prior to Sprint 1 (no runtime readers); now LIVE.
    """

    allowed_tools: list[str] = Field(default_factory=lambda: ["read"], alias="allowedTools")
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173"], alias="corsOrigins"
    )
    users: list[WebUserConfig] = Field(
        default_factory=lambda: [
            WebUserConfig(id="admin", password="changeme", role="admin", tier_default="approval")
        ]
    )

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class ChannelsSettings(BaseSettings):
    feishu: FeishuSettings = Field(default_factory=lambda: FeishuSettings())
    web: WebSettings = Field(default_factory=lambda: WebSettings())

    model_config = SettingsConfigDict(extra="ignore")


class WorkspaceSettings(BaseSettings):
    default: str = "~/.opensteward/workspaces"
    backend: str = Field("file", alias="backend")
    bootstrap_files: list[str] = Field(
        default_factory=lambda: ["AGENTS.md"], alias="bootstrapFiles"
    )

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class SkillSettings(BaseSettings):
    workspace_skills_dir: str = "skills"
    project_agents_skills_dir: str = ".agents/skills"
    project_claude_skills_dir: str = ".claude/skills"
    managed_skills_dir: str = "~/.opensteward/skills"
    personal_agents_skills_dir: str = "~/.agents/skills"
    personal_claude_skills_dir: str = "~/.claude/skills"
    bundled_skills_dir: str | None = None
    clawhub_base_url: str = "https://clawhub.ai"
    max_skills_in_prompt: int = 150
    max_skills_prompt_chars: int = 18000
    max_skill_file_bytes: int = 256_000
    max_candidates_per_root: int = 300
    max_skills_loaded_per_source: int = 200
    progressive_disclosure: bool = Field(
        default=True,
        alias="progressiveDisclosure",
    )

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")

    def model_post_init(self, __context) -> None:
        _maybe_warn_legacy_home_dir(
            setting_name="managedSkillsDir",
            effective_path=self.managed_skills_dir,
            default_path="~/.opensteward/skills",
            legacy_path="~/.openclaw/skills",
        )


class BuiltinToolSettings(BaseSettings):
    """Per-tool feature flags for the Tier 2 builtin expansion (Sprint 4').

    All four tools default to enabled except ``fetch_mcp_resource`` and
    ``office_read`` which ship disabled: the code path is present and tested,
    but the tool is not registered with ``ToolRegistry`` until operators light
    it up. ``office_read`` requires the ``[office]`` extras (MarkItDown + 73 MB
    ONNX from magika), so it is opt-in.
    """

    web_fetch_enabled: bool = Field(default=True, alias="webFetchEnabled")
    grep_enabled: bool = Field(default=True, alias="grepEnabled")
    glob_enabled: bool = Field(default=True, alias="globEnabled")
    fetch_mcp_resource_enabled: bool = Field(
        default=False, alias="fetchMcpResourceEnabled"
    )
    office_read_enabled: bool = Field(default=False, alias="officeReadEnabled")

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class OfficeReadSettings(BaseSettings):
    """Configuration for the in-process ``office_read`` builtin tool.

    Converts .docx/.xlsx/.pptx files to Markdown via MarkItDown. Requires the
    ``[office]`` extras (``pip install zeyi[office]``).
    """

    max_chars: int = Field(default=200_000, gt=0, alias="maxChars")
    allowed_extensions: list[str] = Field(
        default_factory=lambda: [".docx", ".xlsx", ".pptx"],
        alias="allowedExtensions",
    )

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class WebFetchSettings(BaseSettings):
    """Configuration for the in-process ``web_fetch`` builtin tool.

    See ``add-builtin-tool-expansion`` design.md BT-D2 / BT-D3 for the
    rationale behind the defaults (https-only schemes, optional domain
    allowlist, IMDS protected at the host process layer not here).
    """

    timeout_seconds: float = Field(default=30.0, gt=0.0, alias="timeoutSeconds")
    max_chars: int = Field(default=200_000, gt=0, alias="maxChars")
    allowed_schemes: list[str] = Field(
        default_factory=lambda: ["https"], alias="allowedSchemes"
    )
    allowed_domains: list[str] = Field(
        default_factory=list, alias="allowedDomains"
    )

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class AffinitySettings(BaseSettings):
    enabled: bool = False
    ttl_seconds: int = 300
    heartbeat_interval: int = 30
    stale_threshold: int = 90
    forward_prefix: str = "zeyi:forward:"
    renewal_interval: int = 60

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_AFFINITY_",
        populate_by_name=True,
        extra="ignore",
    )


class SandboxFilesystemConfig(BaseModel):
    allow_write: list[str] = Field(default_factory=list, alias="allowWrite")
    deny_read: list[str] = Field(default_factory=list, alias="denyRead")
    deny_write: list[str] = Field(default_factory=list, alias="denyWrite")

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class SandboxNetworkConfig(BaseModel):
    allowed_domains: list[str] = Field(default_factory=list, alias="allowedDomains")
    denied_domains: list[str] = Field(
        default_factory=lambda: ["169.254.169.254"],
        alias="deniedDomains",
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class SandboxSettings(BaseSettings):
    policy: Literal["none", "srt"] = "none"
    production_require_sandbox: bool = Field(
        False, alias="productionRequireSandbox"
    )
    default_filesystem: SandboxFilesystemConfig = Field(
        default_factory=lambda: SandboxFilesystemConfig(),
        alias="defaultFilesystem",
    )
    default_network: SandboxNetworkConfig = Field(
        default_factory=lambda: SandboxNetworkConfig(),
        alias="defaultNetwork",
    )
    default_env_allowlist: list[str] = Field(
        default_factory=list, alias="defaultEnvAllowlist"
    )

    @field_validator("default_env_allowlist")
    @classmethod
    def _reject_glob_in_default_allowlist(cls, value: list[str]) -> list[str]:
        from zeyi.sandbox.env_strip import validate_env_allowlist

        validate_env_allowlist(value)
        return value

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_SANDBOX_",
        populate_by_name=True,
        extra="ignore",
    )


class SubAgentSettings(BaseSettings):
    enabled: bool = True
    workspace_subagents_dir: str = Field("agents", alias="workspaceSubagentsDir")
    project_subagents_dir: str = Field(".agents/agents", alias="projectSubagentsDir")
    project_claude_subagents_dir: str = Field(
        ".claude/agents", alias="projectClaudeSubagentsDir"
    )
    personal_subagents_dir: str = Field(
        "~/.agents/agents", alias="personalSubagentsDir"
    )
    managed_subagents_dir: str = Field(
        "~/.opensteward/agents", alias="managedSubagentsDir"
    )
    model_routing: dict[str, str] = Field(
        default_factory=dict, alias="modelRouting"
    )
    default_max_turns: int = Field(30, alias="defaultMaxTurns")
    default_timeout_seconds: float = Field(300.0, alias="defaultTimeoutSeconds")
    max_depth: int = Field(1, alias="maxDepth")
    max_parallel_per_turn: int = Field(
        5, alias="maxParallelPerTurn", ge=1, le=20
    )
    max_handoff_chain_length: int = Field(
        5, alias="maxHandoffChainLength", ge=1, le=20
    )
    handoff_enabled: bool = Field(True, alias="handoffEnabled")
    pending_handoff_ttl_turns: int = Field(
        3, alias="pendingHandoffTtlTurns", ge=1, le=10
    )
    handoff_reverse_lookup_enabled: bool = Field(
        True, alias="handoffReverseLookupEnabled"
    )
    handoff_phase3_deploy_grace_window_s: int = Field(
        1800, alias="handoffPhase3DeployGraceWindowS", ge=0, le=86400
    )

    model_config = SettingsConfigDict(
        env_prefix="ZEYI_SUBAGENT_",
        populate_by_name=True,
        extra="ignore",
    )

    def model_post_init(self, __context) -> None:
        _maybe_warn_legacy_home_dir(
            setting_name="managedSubagentsDir",
            effective_path=self.managed_subagents_dir,
            default_path="~/.opensteward/agents",
            legacy_path="~/.openclaw/agents",
        )


class OwnerSettings(BaseSettings):
    """谁是"这个人"。

    留空 ``web_user_ids`` 时取唯一配置的网页账号；配了多个却不指定所有者，
    启动时拒绝而不是猜。
    """

    identity: str = "me"
    web_user_ids: list[str] = Field(default_factory=list, alias="webUserIds")

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")


class Settings(BaseSettings):
    server: ServerSettings = Field(default_factory=lambda: ServerSettings())
    redis: RedisSettings = Field(default_factory=lambda: RedisSettings())
    database: DatabaseSettings = Field(default_factory=lambda: DatabaseSettings())
    storage: StorageSettings = Field(default_factory=lambda: StorageSettings())
    memory: MemorySettings = Field(default_factory=lambda: MemorySettings())
    embedding: EmbeddingSettings = Field(default_factory=lambda: EmbeddingSettings())
    agent: AgentSettings = Field(default_factory=lambda: AgentSettings())
    channels: ChannelsSettings = Field(default_factory=lambda: ChannelsSettings())
    workspaces: WorkspaceSettings = Field(default_factory=lambda: WorkspaceSettings())
    skills: SkillSettings = Field(default_factory=lambda: SkillSettings())
    evolution: EvolutionSettings = Field(default_factory=lambda: EvolutionSettings())
    affinity: AffinitySettings = Field(default_factory=lambda: AffinitySettings())
    sandbox: SandboxSettings = Field(default_factory=lambda: SandboxSettings())
    subagent: SubAgentSettings = Field(default_factory=lambda: SubAgentSettings())
    mcp: McpSettings = Field(default_factory=_default_mcp_settings)
    builtin_tools: BuiltinToolSettings = Field(
        default_factory=lambda: BuiltinToolSettings(), alias="builtinTools"
    )
    web_fetch: WebFetchSettings = Field(
        default_factory=lambda: WebFetchSettings(), alias="webFetch"
    )
    office_read: OfficeReadSettings = Field(
        default_factory=lambda: OfficeReadSettings(), alias="officeRead"
    )
    admin_user_ids: list[str] = Field(default_factory=list)
    owner: OwnerSettings = Field(default_factory=lambda: OwnerSettings())
    data_root: str = Field("~/.opensteward", alias="dataRoot")
    # Graceful shutdown timeout in seconds.  Matches the default K8s
    # SIGTERM→SIGKILL window (30 s) so that TaskManager drain completes
    # before the orchestrator force-kills the process.
    shutdown_grace_seconds: int = Field(30, alias="shutdownGraceSeconds")

    model_config = SettingsConfigDict(env_prefix="ZEYI_")

    def model_post_init(self, __context: object) -> None:
        """把仍处于默认值的路径改由配置的 ``data_root`` 派生。

        只改"还是默认值"的字段：用户显式配过的路径必须保持原样。
        """
        root = Path(self.data_root).expanduser()
        for suffix, holder, attr in (
            ("memory", self.memory, "base_dir"),
            ("workspaces", self.workspaces, "default"),
            ("skills", self.skills, "managed_skills_dir"),
            ("agents", self.subagent, "managed_subagents_dir"),
        ):
            if getattr(holder, attr) == f"{DEFAULT_DATA_ROOT}/{suffix}":
                setattr(holder, attr, str(root / suffix))

    @model_validator(mode="before")
    @classmethod
    def _flatten_admin(cls, data):
        if isinstance(data, dict):
            data = {k: v for k, v in data.items() if not k.startswith("_comment")}
            if "admin" in data and isinstance(data["admin"], dict):
                admin_block = data.pop("admin")
                user_ids = admin_block.get("userIds") or admin_block.get("user_ids") or []
                if "admin_user_ids" not in data:
                    data["admin_user_ids"] = list(user_ids)
        return data


def find_config_file() -> Path | None:
    for candidate in CONFIG_SEARCH_PATHS:
        path = Path(candidate).expanduser()
        if path.is_file():
            return path
    return None


def _ensure_example_config(settings: Settings | None = None) -> Path:
    """把内置示例配置复制到数据根下的 configs/。

    返回示例配置路径（数据根内的副本，或内置的那份）。
    """
    import shutil

    import zeyi

    pkg_dir = Path(zeyi.__file__).parent
    bundled = pkg_dir / "configs" / "zeyi.example.json"

    if not bundled.is_file():
        dev_candidate = pkg_dir.parent.parent / "configs" / "zeyi.example.json"
        if dev_candidate.is_file():
            bundled = dev_candidate

    root = Path(settings.data_root).expanduser() if settings else default_data_root()
    user_example = root / "configs" / "zeyi.example.json"

    if not user_example.is_file() and bundled.is_file() and root.is_dir():
        user_example.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bundled, user_example)

    return user_example if user_example.is_file() else bundled


def load_settings(config_path: str | Path | None = None) -> Settings:
    if config_path is not None:
        path = Path(config_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Config file not found: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        return Settings.model_validate(data)

    config_file = find_config_file()
    if config_file is None:
        example_path = _ensure_example_config()
        logging.getLogger("zeyi.settings").info(
            "No config file found (searched: %s). Using defaults. "
            "To customize, copy the example to %s and fill in your API key. Example: %s",
            ", ".join(CONFIG_SEARCH_PATHS),
            default_data_root() / "configs" / "zeyi.json",
            example_path,
        )
        return Settings()
    data = json.loads(config_file.read_text(encoding="utf-8"))
    return Settings.model_validate(data)

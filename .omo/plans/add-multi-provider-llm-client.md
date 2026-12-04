# Multi-Provider LLM Client Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable LLMClient to route requests to multiple LLM providers based on model prefix, fixing the K20 bug where `/model azure_openai/gpt-5.4-pro` fails because credentials are locked to the first provider (anthropic).

**Architecture:** A pure function `resolve_provider_for_model()` implements a 6-layer routing algorithm (exact match → prefix match → first-segment → single-provider fallback → default-provider fallback → fail). `LLMClient` holds the full `providers` dict and resolves credentials per-call in `stream()`. The factory passes the full providers dict instead of collapsing to a single provider. `cmd_model` adds dry-run validation before persisting model changes.

**Tech Stack:** Python 3.12, pydantic-settings, LiteLLM (acompletion), pytest

**OpenSpec Change:** `openspec/changes/add-multi-provider-llm-client`

---

## File Structure

| File | Action | Responsibility |
|------|--------|---------------|
| `src/pyclaw/core/agent/llm.py` | Modify | Add `PROVIDER_NOT_FOUND` error code, `resolve_provider_for_model()` pure function, refactor `LLMClient` to accept `providers` dict and resolve credentials per-call |
| `src/pyclaw/infra/settings.py` | Modify | Add `ProviderSettings.prefixes`, `AgentSettings.default_provider`, `AgentSettings.unknown_prefix_policy` |
| `src/pyclaw/core/agent/factory.py` | Modify | Remove single-provider collapse loop, pass `providers=` to `LLMClient` |
| `src/pyclaw/core/commands/builtin.py` | Modify | Add dry-run validation in `cmd_model` using `resolve_provider_for_model` |
| `configs/pyclaw.example.json` | Modify | Add multi-provider 3-protocol sample with `prefixes` |
| `configs/pyclaw.json` | Modify | Add `prefixes` to existing anthropic + openai providers |
| `tests/unit/infra/test_settings_completeness.py` | Modify | Add tests for new settings fields |
| `tests/unit/core/agent/test_llm.py` | Modify | Add `TestResolveProviderForModel` and `TestLLMClientMultiProvider` test classes |
| `tests/unit/core/agent/test_factory_multi_provider.py` | Create | Test factory wiring with multi-provider config |
| `tests/unit/core/commands/test_builtin.py` | Modify | Add `cmd_model` dry-run validation tests |

---

## Task Dependency Graph

| Task | Depends On | Reason |
|------|------------|--------|
| Task 1: Settings Schema | None | Pure additions — new fields with defaults, no behavior change |
| Task 2: Router Function | Task 1 | Imports `ProviderSettings` from settings; uses `PROVIDER_NOT_FOUND` from llm.py |
| Task 3: LLMClient Refactor | Task 2 | Calls `resolve_provider_for_model` in `_resolve_credentials` |
| Task 4: Factory Wiring | Task 3 | Constructs `LLMClient(providers=...)` — needs new signature |
| Task 5: cmd_model Dry-Run | Task 2 | Uses `resolve_provider_for_model` — independent of Tasks 3 & 4 |
| Task 6: Config Files | Task 1 | Only needs `prefixes` schema to exist in settings |
| Task 7: Final Verification | Task 4, Task 5, Task 6 | All code paths must be in place |

## Parallel Execution Graph

```
Wave 1 (Start immediately — no dependencies):
└── Task 1: Settings Schema + PROVIDER_NOT_FOUND error code

Wave 2 (After Wave 1 completes):
├── Task 2: Pure router function + tests
└── Task 6: Config file updates

Wave 3 (After Wave 2 completes):
├── Task 3: LLMClient refactor + tests
└── Task 5: cmd_model dry-run + tests

Wave 4 (After Task 3 completes):
└── Task 4: Factory wiring + tests

Wave 5 (After all complete):
└── Task 7: Final verification

Critical Path: Task 1 → Task 2 → Task 3 → Task 4 → Task 7
Estimated Parallel Speedup: ~30% faster (Wave 2 parallelizes Task 2+6; Wave 3 parallelizes Task 3+5)
```

---

## Tasks

### Task 1: Settings Schema + Error Code (Phase 1 — pure additions)

**Files:**
- Modify: `src/pyclaw/core/agent/llm.py:9-14` (LLMErrorCode class)
- Modify: `src/pyclaw/infra/settings.py:139-163` (ProviderSettings + AgentSettings)
- Modify: `tests/unit/infra/test_settings_completeness.py`

**Delegation Recommendation:**
- Category: `quick` — Simple field additions to existing dataclasses, minimal logic
- Skills: [`test-driven-development`] — TDD for settings tests

**Skills Evaluation:**
- INCLUDED `test-driven-development`: New fields need test-first validation
- OMITTED `brainstorming`: Design is fully specified in OpenSpec
- OMITTED `systematic-debugging`: No debugging needed, pure addition
- OMITTED `frontend-ui-ux`: Backend-only change

- [ ] **Step 1: Write failing tests for new settings fields**

Add to `tests/unit/infra/test_settings_completeness.py`:

```python
from pyclaw.infra.settings import ProviderSettings, AgentSettings, Settings


class TestProviderSettingsPrefixes:
    def test_prefixes_default_empty_list(self) -> None:
        ps = ProviderSettings()
        assert ps.prefixes == []

    def test_prefixes_from_dict(self) -> None:
        ps = ProviderSettings.model_validate({"prefixes": ["openai", "azure_openai"]})
        assert ps.prefixes == ["openai", "azure_openai"]

    def test_prefixes_with_api_key_alias(self) -> None:
        ps = ProviderSettings.model_validate({
            "apiKey": "sk-test",
            "baseURL": "http://example.com",
            "prefixes": ["anthropic"],
        })
        assert ps.api_key == "sk-test"
        assert ps.base_url == "http://example.com"
        assert ps.prefixes == ["anthropic"]


class TestAgentSettingsMultiProvider:
    def test_default_provider_default_none(self) -> None:
        s = AgentSettings()
        assert s.default_provider is None

    def test_unknown_prefix_policy_default_fail(self) -> None:
        s = AgentSettings()
        assert s.unknown_prefix_policy == "fail"

    def test_default_provider_explicit(self) -> None:
        s = AgentSettings.model_validate({"default_provider": "openai"})
        assert s.default_provider == "openai"

    def test_unknown_prefix_policy_default_mode(self) -> None:
        s = AgentSettings.model_validate({"unknown_prefix_policy": "default"})
        assert s.unknown_prefix_policy == "default"

    def test_existing_config_still_loads_with_new_fields(self) -> None:
        """Existing configs without new fields must still load."""
        data = {
            "agent": {
                "default_model": "gpt-4o",
                "providers": {"openai": {"apiKey": None, "baseURL": None}},
            }
        }
        s = Settings.model_validate(data)
        assert s.agent.default_provider is None
        assert s.agent.unknown_prefix_policy == "fail"
        # Provider should have empty prefixes by default
        assert s.agent.providers["openai"].prefixes == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/unit/infra/test_settings_completeness.py::TestProviderSettingsPrefixes -v && pytest tests/unit/infra/test_settings_completeness.py::TestAgentSettingsMultiProvider -v`
Expected: FAIL — `prefixes` attribute doesn't exist, `default_provider` doesn't exist, `unknown_prefix_policy` doesn't exist

- [ ] **Step 3: Add PROVIDER_NOT_FOUND to LLMErrorCode**

In `src/pyclaw/core/agent/llm.py`, add to the `LLMErrorCode` class (after line 14):

```python
class LLMErrorCode:
    CONTEXT_OVERFLOW = "context_overflow"
    RATE_LIMIT = "rate_limit"
    AUTH_ERROR = "auth_error"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"
    PROVIDER_NOT_FOUND = "provider_not_found"
```

- [ ] **Step 4: Add `prefixes` to ProviderSettings**

In `src/pyclaw/infra/settings.py`, modify `ProviderSettings` (line 139):

```python
class ProviderSettings(BaseSettings):
    api_key: str | None = Field(default=None, alias="apiKey")
    base_url: str | None = Field(default=None, alias="baseURL")
    models: list[str] = Field(default_factory=list)
    prefixes: list[str] = Field(default_factory=list)

    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")
```

- [ ] **Step 5: Add `default_provider` and `unknown_prefix_policy` to AgentSettings**

In `src/pyclaw/infra/settings.py`, modify `AgentSettings` (line 147). Add the `Literal` import at the top of the file:

At line 1, the file already has `from __future__ import annotations`. Add `Literal` to imports:

```python
from typing import Literal
```

Then modify `AgentSettings`:

```python
class AgentSettings(BaseSettings):
    default_model: str = "gpt-4o"
    max_context_tokens: int = 128000
    compaction_threshold: float = 0.8
    providers: dict[str, ProviderSettings] = Field(default_factory=dict)
    max_iterations: int = 50
    timeouts: TimeoutConfig = Field(default_factory=TimeoutConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    compaction: CompactionConfig = Field(default_factory=CompactionConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    prompt_budget: PromptBudgetConfig = Field(
        default_factory=PromptBudgetConfig, alias="promptBudget"
    )
    default_provider: str | None = None
    unknown_prefix_policy: Literal["fail", "default"] = "fail"

    model_config = SettingsConfigDict(
        env_prefix="PYCLAW_AGENT_", extra="ignore", populate_by_name=True
    )
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `pytest tests/unit/infra/test_settings_completeness.py -v -W error::RuntimeWarning`
Expected: ALL PASS

- [ ] **Step 7: Run full existing test suite to confirm no regression**

Run: `pytest tests/unit/infra/ -v -W error::RuntimeWarning`
Expected: ALL PASS (existing tests + new tests)

- [ ] **Step 8: Commit**

```bash
git add src/pyclaw/core/agent/llm.py src/pyclaw/infra/settings.py tests/unit/infra/test_settings_completeness.py
git commit -m "feat(settings): add multi-provider routing fields

Add ProviderSettings.prefixes, AgentSettings.default_provider and
unknown_prefix_policy for model→provider routing. Add PROVIDER_NOT_FOUND
error code. All new fields have defaults — zero migration cost."
```

**QA Scenarios:**
- Tool: `pytest`
- Steps: `pytest tests/unit/infra/test_settings_completeness.py -v -W error::RuntimeWarning`
- Expected: All tests pass, including new `TestProviderSettingsPrefixes` and `TestAgentSettingsMultiProvider`
- Verify: `python -c "from pyclaw.core.agent.llm import LLMErrorCode; assert LLMErrorCode.PROVIDER_NOT_FOUND == 'provider_not_found'"` exits 0

---

### Task 2: Pure Router Function (Phase 2 — testable in isolation)

**Files:**
- Modify: `src/pyclaw/core/agent/llm.py` (add `resolve_provider_for_model` after `classify_error`)
- Modify: `tests/unit/core/agent/test_llm.py` (add `TestResolveProviderForModel`)

**Delegation Recommendation:**
- Category: `deep` — Core routing algorithm with 6 layers, needs careful edge case handling
- Skills: [`test-driven-development`] — TDD is critical for routing correctness

**Skills Evaluation:**
- INCLUDED `test-driven-development`: 10 test cases covering all 6 layers
- OMITTED `brainstorming`: Algorithm fully specified in design.md D2
- OMITTED `systematic-debugging`: New code, not debugging
- OMITTED `git-master`: Simple commit, no complex git ops

- [ ] **Step 1: Write failing tests for all 6 routing layers**

Add to `tests/unit/core/agent/test_llm.py`:

```python
import pytest

from pyclaw.core.agent.llm import (
    LLMError,
    LLMErrorCode,
    resolve_provider_for_model,
)
from pyclaw.infra.settings import ProviderSettings


def _ps(
    api_key: str = "k",
    base_url: str = "http://example.com",
    models: list[str] | None = None,
    prefixes: list[str] | None = None,
) -> ProviderSettings:
    return ProviderSettings.model_validate({
        "apiKey": api_key,
        "baseURL": base_url,
        "models": models or [],
        "prefixes": prefixes or [],
    })


class TestResolveProviderForModel:
    """Tests for the 6-layer model→provider routing algorithm."""

    def test_layer1_exact_match_in_models_list(self) -> None:
        providers = {
            "anthropic": _ps(models=["anthropic/ppio/pa/claude-sonnet-4-6"]),
            "openai": _ps(models=["azure_openai/gpt-5.4-pro"]),
        }
        name, ps = resolve_provider_for_model("azure_openai/gpt-5.4-pro", providers)
        assert name == "openai"

    def test_layer2_prefix_match_with_declared_prefixes(self) -> None:
        providers = {
            "anthropic": _ps(prefixes=["anthropic"]),
            "openai": _ps(prefixes=["openai", "azure_openai"]),
        }
        name, ps = resolve_provider_for_model("azure_openai/gpt-5.4-pro", providers)
        assert name == "openai"

    def test_layer2_prefix_match_model_equals_prefix(self) -> None:
        """Edge case: model string == prefix string (no subpath)."""
        providers = {"openai": _ps(prefixes=["openai"])}
        name, ps = resolve_provider_for_model("openai", providers)
        assert name == "openai"

    def test_layer2_default_prefixes_uses_provider_name(self) -> None:
        """When prefixes=[], default to [provider_name] for Layer 2."""
        providers = {
            "anthropic": _ps(),
            "openai": _ps(),
        }
        name, ps = resolve_provider_for_model("anthropic/claude-3", providers)
        assert name == "anthropic"

    def test_layer3_first_segment_fallback_to_dict_key(self) -> None:
        """First segment of model matches a dict key directly."""
        providers = {
            "anthropic": _ps(prefixes=["x"]),  # prefixes don't match
            "openai": _ps(prefixes=["y"]),
        }
        name, ps = resolve_provider_for_model("openai/gpt-5", providers)
        assert name == "openai"

    def test_layer4_single_provider_catch_all(self) -> None:
        providers = {"myproxy": _ps()}
        name, ps = resolve_provider_for_model("totally/random/model", providers)
        assert name == "myproxy"

    def test_layer5_unknown_prefix_policy_default(self) -> None:
        providers = {
            "anthropic": _ps(prefixes=["anthropic"]),
            "openai": _ps(prefixes=["openai"]),
        }
        name, ps = resolve_provider_for_model(
            "deepseek/v3",
            providers,
            default_provider="openai",
            unknown_prefix_policy="default",
        )
        assert name == "openai"

    def test_layer6_fail_raises_provider_not_found(self) -> None:
        providers = {
            "anthropic": _ps(prefixes=["anthropic"]),
            "openai": _ps(prefixes=["openai"]),
        }
        with pytest.raises(LLMError) as exc_info:
            resolve_provider_for_model("deepseek/v3", providers)
        assert exc_info.value.code == LLMErrorCode.PROVIDER_NOT_FOUND
        assert "deepseek/v3" in str(exc_info.value)
        assert "anthropic" in str(exc_info.value)
        assert "openai" in str(exc_info.value)

    def test_layer1_exact_beats_layer2_prefix(self) -> None:
        """Exact match should win even when another provider has matching prefix."""
        providers = {
            "special": _ps(models=["anthropic/custom-model"]),
            "anthropic": _ps(prefixes=["anthropic"]),
        }
        name, ps = resolve_provider_for_model("anthropic/custom-model", providers)
        assert name == "special"

    def test_three_segment_model_matches_prefix(self) -> None:
        """anthropic/ppio/pa/claude-sonnet-4-6 with prefixes=["anthropic"]."""
        providers = {
            "anthropic": _ps(prefixes=["anthropic"]),
            "openai": _ps(prefixes=["openai"]),
        }
        name, ps = resolve_provider_for_model(
            "anthropic/ppio/pa/claude-sonnet-4-6", providers
        )
        assert name == "anthropic"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/unit/core/agent/test_llm.py::TestResolveProviderForModel -v`
Expected: FAIL — `resolve_provider_for_model` does not exist

- [ ] **Step 3: Implement resolve_provider_for_model**

In `src/pyclaw/core/agent/llm.py`, add after the `classify_error` function (after line 59) and before the `LLMClient` class. Add the necessary import at the top of the file:

```python
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pyclaw.infra.settings import ProviderSettings
```

Then add the function after `classify_error`:

```python
def resolve_provider_for_model(
    model: str,
    providers: Mapping[str, ProviderSettings],
    *,
    default_provider: str | None = None,
    unknown_prefix_policy: str = "fail",
) -> tuple[str, ProviderSettings]:
    """Route a model string to the correct provider.

    6-layer algorithm (first match wins):
      1. Exact match in provider.models[]
      2. Prefix match against provider.prefixes[] (or [name] if empty)
      3. First-segment of model matches a provider dict key
      4. Single-provider config — always route to that one
      5. unknown_prefix_policy="default" → route to default_provider
      6. Fail with PROVIDER_NOT_FOUND
    """
    # Layer 1: exact match
    for name, ps in providers.items():
        if model in (ps.models or []):
            return name, ps

    # Layer 2: prefix match
    for name, ps in providers.items():
        prefixes = ps.prefixes or [name]
        for prefix in prefixes:
            if model == prefix or model.startswith(prefix + "/"):
                return name, ps

    # Layer 3: first-segment match
    first_segment = model.split("/", 1)[0]
    if first_segment in providers:
        return first_segment, providers[first_segment]

    # Layer 4: single-provider fallback
    if len(providers) == 1:
        name = next(iter(providers))
        return name, providers[name]

    # Layer 5: explicit default_provider
    if unknown_prefix_policy == "default" and default_provider and default_provider in providers:
        return default_provider, providers[default_provider]

    # Layer 6: fail
    raise LLMError(
        LLMErrorCode.PROVIDER_NOT_FOUND,
        f"No provider matches model '{model}'. "
        f"Configured providers: {list(providers)}. "
        f"Declare prefixes[] on a provider, or set agent.unknown_prefix_policy='default' "
        f"and agent.default_provider='<name>' to route unknowns.",
    )
```

Note: The `ProviderSettings` import uses `TYPE_CHECKING` to avoid circular imports. At runtime, `resolve_provider_for_model` receives the objects directly — duck typing on `.models`, `.prefixes` attributes works fine since pydantic models have these attributes. However, the `TYPE_CHECKING` guard ensures static analysis sees the correct types without circular import at runtime.

**Verify no circular import:**
Run: `python -c "from pyclaw.core.agent.llm import resolve_provider_for_model; print('OK')"`

If this fails with a circular import, change the type hint to use a string annotation:
```python
def resolve_provider_for_model(
    model: str,
    providers: Mapping[str, "ProviderSettings"],
    ...
```
This is safe because `from __future__ import annotations` is already at the top of `llm.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/unit/core/agent/test_llm.py::TestResolveProviderForModel -v -W error::RuntimeWarning`
Expected: ALL 10 tests PASS

- [ ] **Step 5: Run full llm test file to confirm no regression**

Run: `pytest tests/unit/core/agent/test_llm.py -v -W error::RuntimeWarning`
Expected: ALL PASS (existing + new)

- [ ] **Step 6: Commit**

```bash
git add src/pyclaw/core/agent/llm.py tests/unit/core/agent/test_llm.py
git commit -m "feat(llm): add resolve_provider_for_model 6-layer routing

Pure function that routes model strings to providers via:
exact match → prefix match → first-segment → single-provider →
default-provider → fail with PROVIDER_NOT_FOUND.

Ref: openspec/changes/add-multi-provider-llm-client design D2"
```

**QA Scenarios:**
- Tool: `pytest`
- Steps: `pytest tests/unit/core/agent/test_llm.py::TestResolveProviderForModel -v`
- Expected: 10 tests pass covering all 6 layers plus priority and edge cases
- Verify: `python -c "from pyclaw.core.agent.llm import resolve_provider_for_model; print('import OK')"` exits 0

---

### Task 3: LLMClient Refactor (Phase 3 — backward-compatible signature change)

**Files:**
- Modify: `src/pyclaw/core/agent/llm.py:62-111` (LLMClient class)
- Modify: `tests/unit/core/agent/test_llm.py` (add `TestLLMClientMultiProvider`)

**Delegation Recommendation:**
- Category: `deep` — Core refactor with backward compatibility constraints, per-call credential resolution
- Skills: [`test-driven-development`] — Must verify both new multi-provider path and old single-provider path

**Skills Evaluation:**
- INCLUDED `test-driven-development`: Critical to verify backward compatibility via tests
- OMITTED `brainstorming`: Design D7 fully specifies the approach
- OMITTED `systematic-debugging`: New refactored code, not debugging
- OMITTED `verification-before-completion`: Will be done in Task 7

- [ ] **Step 1: Write failing tests for LLMClient multi-provider behavior**

Add to `tests/unit/core/agent/test_llm.py`:

```python
from unittest.mock import AsyncMock, patch

from pyclaw.core.agent.llm import LLMClient, LLMError, LLMErrorCode
from pyclaw.infra.settings import ProviderSettings


class TestLLMClientMultiProvider:
    """Tests for LLMClient with providers dict."""

    @pytest.mark.asyncio
    async def test_stream_anthropic_model_gets_anthropic_creds(self) -> None:
        providers = {
            "anthropic": ProviderSettings.model_validate({
                "apiKey": "key-ant",
                "baseURL": "http://ant.example.com",
                "prefixes": ["anthropic"],
            }),
            "openai": ProviderSettings.model_validate({
                "apiKey": "key-oai",
                "baseURL": "http://oai.example.com",
                "prefixes": ["openai", "azure_openai"],
            }),
        }
        client = LLMClient(default_model="anthropic/claude", providers=providers)

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_acomp:
            # Make it return an async iterator that yields nothing
            mock_acomp.return_value = _empty_async_iter()
            chunks = []
            async for chunk in client.stream(
                messages=[{"role": "user", "content": "hi"}],
                model="anthropic/ppio/pa/claude-sonnet-4-6",
            ):
                chunks.append(chunk)

            mock_acomp.assert_awaited_once()
            call_kwargs = mock_acomp.call_args
            assert call_kwargs.kwargs.get("api_key") == "key-ant" or call_kwargs[1].get("api_key") == "key-ant"
            assert call_kwargs.kwargs.get("api_base") == "http://ant.example.com" or call_kwargs[1].get("api_base") == "http://ant.example.com"

    @pytest.mark.asyncio
    async def test_stream_openai_model_gets_openai_creds(self) -> None:
        providers = {
            "anthropic": ProviderSettings.model_validate({
                "apiKey": "key-ant",
                "baseURL": "http://ant.example.com",
                "prefixes": ["anthropic"],
            }),
            "openai": ProviderSettings.model_validate({
                "apiKey": "key-oai",
                "baseURL": "http://oai.example.com",
                "prefixes": ["openai", "azure_openai"],
            }),
        }
        client = LLMClient(default_model="anthropic/claude", providers=providers)

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_acomp:
            mock_acomp.return_value = _empty_async_iter()
            async for _ in client.stream(
                messages=[{"role": "user", "content": "hi"}],
                model="azure_openai/gpt-5.4-pro",
            ):
                pass

            call_kwargs = mock_acomp.call_args
            assert call_kwargs.kwargs.get("api_key") == "key-oai" or call_kwargs[1].get("api_key") == "key-oai"
            assert call_kwargs.kwargs.get("api_base") == "http://oai.example.com" or call_kwargs[1].get("api_base") == "http://oai.example.com"

    @pytest.mark.asyncio
    async def test_default_model_routing(self) -> None:
        providers = {
            "anthropic": ProviderSettings.model_validate({
                "apiKey": "key-ant",
                "baseURL": "http://ant.example.com",
                "prefixes": ["anthropic"],
            }),
        }
        client = LLMClient(default_model="anthropic/claude", providers=providers)

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_acomp:
            mock_acomp.return_value = _empty_async_iter()
            async for _ in client.stream(
                messages=[{"role": "user", "content": "hi"}],
            ):
                pass

            call_kwargs = mock_acomp.call_args
            assert call_kwargs.kwargs.get("api_key") == "key-ant" or call_kwargs[1].get("api_key") == "key-ant"

    @pytest.mark.asyncio
    async def test_old_signature_still_works(self) -> None:
        """Backward compat: LLMClient(api_key=, api_base=) without providers."""
        client = LLMClient(default_model="test-model", api_key="old-key", api_base="http://old.example.com")

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_acomp:
            mock_acomp.return_value = _empty_async_iter()
            async for _ in client.stream(
                messages=[{"role": "user", "content": "hi"}],
            ):
                pass

            call_kwargs = mock_acomp.call_args
            assert call_kwargs.kwargs.get("api_key") == "old-key" or call_kwargs[1].get("api_key") == "old-key"
            assert call_kwargs.kwargs.get("api_base") == "http://old.example.com" or call_kwargs[1].get("api_base") == "http://old.example.com"

    @pytest.mark.asyncio
    async def test_unknown_model_raises_provider_not_found(self) -> None:
        providers = {
            "anthropic": ProviderSettings.model_validate({
                "apiKey": "key-ant",
                "baseURL": "http://ant.example.com",
                "prefixes": ["anthropic"],
            }),
            "openai": ProviderSettings.model_validate({
                "apiKey": "key-oai",
                "baseURL": "http://oai.example.com",
                "prefixes": ["openai"],
            }),
        }
        client = LLMClient(default_model="anthropic/claude", providers=providers)

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_acomp:
            with pytest.raises(LLMError) as exc_info:
                async for _ in client.stream(
                    messages=[{"role": "user", "content": "hi"}],
                    model="deepseek/v3",
                ):
                    pass
            assert exc_info.value.code == LLMErrorCode.PROVIDER_NOT_FOUND
            mock_acomp.assert_not_awaited()

    def test_providers_keyword_only(self) -> None:
        """providers= must be keyword-only — positional should TypeError."""
        with pytest.raises(TypeError):
            LLMClient("model", "key", "base", {"providers": {}})


async def _empty_async_iter():
    """Helper: async iterator that yields nothing (simulates empty LLM stream)."""
    return
    yield  # makes this an async generator
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/unit/core/agent/test_llm.py::TestLLMClientMultiProvider -v`
Expected: FAIL — `providers` keyword not accepted, or credential logic doesn't route

- [ ] **Step 3: Refactor LLMClient.__init__ and add _resolve_credentials**

In `src/pyclaw/core/agent/llm.py`, replace the `LLMClient` class `__init__` and `stream` method. The full updated `LLMClient` class:

```python
class LLMClient:
    def __init__(
        self,
        default_model: str = "gpt-4o-mini",
        api_key: str | None = None,
        api_base: str | None = None,
        *,
        providers: Mapping[str, ProviderSettings] | None = None,
    ) -> None:
        self.default_model = default_model
        if providers:
            self._providers: dict[str, ProviderSettings] = dict(providers)
            self._fallback_key: str | None = None
            self._fallback_base: str | None = None
        else:
            self._providers = {}
            self._fallback_key = api_key
            self._fallback_base = api_base

    def _resolve_credentials(self, model: str) -> tuple[str | None, str | None]:
        """Resolve (api_key, api_base) for a given model string."""
        if self._providers:
            _name, ps = resolve_provider_for_model(model, self._providers)
            return ps.api_key, ps.base_url
        return self._fallback_key, self._fallback_base

    async def stream(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        system: str | list[dict[str, Any]] | None = None,
        idle_seconds: float = 0.0,
        abort_event: asyncio.Event | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        from litellm import acompletion

        from pyclaw.core.agent.runtime_util import (
            AgentAbortedError,
            AgentTimeoutError,
            iterate_with_idle_timeout,
        )

        effective_model = model or self.default_model
        payload_messages = _prepend_system(messages, system)

        api_key, api_base = self._resolve_credentials(effective_model)

        extra: dict[str, Any] = {}
        if api_key:
            extra["api_key"] = api_key
        if api_base:
            extra["api_base"] = api_base
        if temperature is not None:
            extra["temperature"] = temperature

        try:
            stream = await acompletion(
                model=effective_model,
                messages=payload_messages,
                tools=tools or None,
                stream=True,
                stream_options={"include_usage": True},
                **extra,
            )
        except LLMError:
            raise  # re-raise PROVIDER_NOT_FOUND from _resolve_credentials
        except Exception as exc:
            raise LLMError(classify_error(exc), str(exc), original=exc) from exc

        async def _raw_iter() -> AsyncIterator[LLMStreamChunk]:
            async for raw_chunk in stream:
                chunk = _convert_chunk(raw_chunk)
                if chunk is not None:
                    yield chunk

        if idle_seconds <= 0 and abort_event is None:
            async for chunk in _raw_iter():
                yield chunk
            return

        try:
            async for chunk in iterate_with_idle_timeout(
                _raw_iter(),
                idle_seconds=idle_seconds,
                abort_event=abort_event,
                kind="idle",
            ):
                yield chunk
        except AgentTimeoutError as te:
            raise LLMError(LLMErrorCode.TIMEOUT, f"idle timeout after {te.limit_seconds}s") from te
        except AgentAbortedError as ae:
            raise LLMError("aborted", "llm stream aborted") from ae
```

Key changes from original:
1. `__init__` accepts `providers` as keyword-only param
2. New `_resolve_credentials(model)` method
3. `stream()` uses `_resolve_credentials` instead of `self._api_key`/`self._api_base`
4. Added `except LLMError: raise` before the generic except to avoid wrapping `PROVIDER_NOT_FOUND` errors

Note: The `acompletion` import is inside `stream()` (lazy), which is the existing pattern. The `_resolve_credentials` call happens BEFORE `acompletion`, so `PROVIDER_NOT_FOUND` is raised before any network call.

Also note: because `from __future__ import annotations` is at the top, the `Mapping[str, ProviderSettings]` type hint in `__init__` is a string at runtime. But the actual import for `resolve_provider_for_model` is needed at runtime since `_resolve_credentials` calls it. The `ProviderSettings` class is imported via `TYPE_CHECKING` for type hints only, but `resolve_provider_for_model` is a module-level function in the same file — no import needed there.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/unit/core/agent/test_llm.py::TestLLMClientMultiProvider -v -W error::RuntimeWarning`
Expected: ALL 6 tests PASS

- [ ] **Step 5: Run full test suite for llm module to confirm no regression**

Run: `pytest tests/unit/core/agent/test_llm.py -v -W error::RuntimeWarning`
Expected: ALL PASS (existing + new)

- [ ] **Step 6: Verify backward compat callers still work**

Run: `grep -n "LLMClient(" tests/e2e/conftest.py tests/unit/core/agent/test_runner_deps_workspace.py`
Expected output shows both files use `LLMClient(api_key=, api_base=)` or `LLMClient(default_model="fake")` — both are backward-compatible with new signature.

Run: `pytest tests/unit/core/agent/test_runner_deps_workspace.py -v -W error::RuntimeWarning`
Expected: PASS (uses old signature, still works)

- [ ] **Step 7: Commit**

```bash
git add src/pyclaw/core/agent/llm.py tests/unit/core/agent/test_llm.py
git commit -m "feat(llm): LLMClient multi-provider per-call credential routing

LLMClient now accepts providers= dict and resolves (api_key, api_base)
per stream() call via resolve_provider_for_model. Old api_key=/api_base=
signature preserved for backward compatibility.

Ref: openspec/changes/add-multi-provider-llm-client design D1, D7"
```

**QA Scenarios:**
- Tool: `pytest`
- Steps: `pytest tests/unit/core/agent/test_llm.py -v -W error::RuntimeWarning`
- Expected: All tests pass. Multi-provider routing sends correct creds per model. Old signature still works. Unknown model raises PROVIDER_NOT_FOUND.
- Additional: `pytest tests/unit/core/agent/test_runner_deps_workspace.py -v` still passes (backward compat)

---

### Task 4: Factory Wiring (Phase 4 — behavior switch)

**Files:**
- Modify: `src/pyclaw/core/agent/factory.py:28-38`
- Create: `tests/unit/core/agent/test_factory_multi_provider.py`

**Delegation Recommendation:**
- Category: `quick` — Small change: delete 6 lines, add 1 line, write 2 tests
- Skills: [`test-driven-development`] — Verify factory passes providers dict correctly

**Skills Evaluation:**
- INCLUDED `test-driven-development`: Must verify factory output
- OMITTED `brainstorming`: Trivial change
- OMITTED `systematic-debugging`: Straightforward deletion + replacement

- [ ] **Step 1: Write failing tests for factory multi-provider wiring**

Create `tests/unit/core/agent/test_factory_multi_provider.py`:

```python
from __future__ import annotations

import pytest

from pyclaw.core.agent.factory import create_agent_runner_deps
from pyclaw.infra.settings import Settings
from pyclaw.storage.session.base import InMemorySessionStore


@pytest.mark.asyncio
async def test_factory_passes_providers_to_llm() -> None:
    """Factory should pass providers dict to LLMClient, not collapse to single."""
    data = {
        "agent": {
            "default_model": "anthropic/claude",
            "providers": {
                "anthropic": {
                    "apiKey": "key-ant",
                    "baseURL": "http://ant.example.com",
                    "models": [],
                    "prefixes": ["anthropic"],
                },
                "openai": {
                    "apiKey": "key-oai",
                    "baseURL": "http://oai.example.com",
                    "models": [],
                    "prefixes": ["openai", "azure_openai"],
                },
            },
        },
    }
    settings = Settings.model_validate(data)
    store = InMemorySessionStore()

    deps = await create_agent_runner_deps(settings, store)

    assert len(deps.llm._providers) == 2
    assert "anthropic" in deps.llm._providers
    assert "openai" in deps.llm._providers
    assert deps.llm._providers["anthropic"].api_key == "key-ant"
    assert deps.llm._providers["openai"].api_key == "key-oai"


@pytest.mark.asyncio
async def test_factory_single_provider_still_works() -> None:
    """Single-provider config should work equivalently to old behavior."""
    data = {
        "agent": {
            "default_model": "gpt-4o",
            "providers": {
                "openai": {"apiKey": "key-oai", "baseURL": "http://oai.example.com"},
            },
        },
    }
    settings = Settings.model_validate(data)
    store = InMemorySessionStore()

    deps = await create_agent_runner_deps(settings, store)

    assert len(deps.llm._providers) == 1
    assert "openai" in deps.llm._providers
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/unit/core/agent/test_factory_multi_provider.py -v`
Expected: FAIL — `deps.llm._providers` doesn't exist (old LLMClient uses `_api_key`/`_api_base`). Actually with Task 3 already done, this will fail because factory still uses old constructor and `_providers` will be `{}`.

- [ ] **Step 3: Update factory.py — delete collapse loop, pass providers**

In `src/pyclaw/core/agent/factory.py`, replace lines 28-38:

**Before (delete):**
```python
    api_key: str | None = None
    base_url: str | None = None
    default_model = settings.agent.default_model

    for _prefix, provider in settings.agent.providers.items():
        if provider.api_key:
            api_key = provider.api_key
            base_url = provider.base_url
            break

    llm = LLMClient(default_model=default_model, api_key=api_key, api_base=base_url)
```

**After (replace with):**
```python
    default_model = settings.agent.default_model
    llm = LLMClient(default_model=default_model, providers=settings.agent.providers)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/unit/core/agent/test_factory_multi_provider.py -v -W error::RuntimeWarning`
Expected: ALL 2 tests PASS

- [ ] **Step 5: Run broader test suite to confirm no regression**

Run: `pytest tests/unit/core/agent/ -v -W error::RuntimeWarning`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add src/pyclaw/core/agent/factory.py tests/unit/core/agent/test_factory_multi_provider.py
git commit -m "feat(factory): wire multi-provider dict to LLMClient

Delete single-provider collapse loop (for...break) and pass full
providers dict to LLMClient. This is the actual behavior switch that
fixes K20 — /model azure_openai/... now routes to the correct endpoint."
```

**QA Scenarios:**
- Tool: `pytest`
- Steps: `pytest tests/unit/core/agent/test_factory_multi_provider.py -v -W error::RuntimeWarning`
- Expected: Both tests pass — multi-provider factory creates LLMClient with all providers, single-provider still works
- Additional: `pytest tests/unit/core/agent/ -v -W error::RuntimeWarning` all pass (no regression in runner tests)

---

### Task 5: cmd_model Dry-Run Validation (Phase 5 — defensive UX)

**Files:**
- Modify: `src/pyclaw/core/commands/builtin.py:141-189` (cmd_model function)
- Modify: `tests/unit/core/commands/test_builtin.py`

**Delegation Recommendation:**
- Category: `quick` — Small addition: 10 lines of validation before existing save logic
- Skills: [`test-driven-development`] — Must test both pass and fail paths

**Skills Evaluation:**
- INCLUDED `test-driven-development`: Dry-run validation needs clear pass/fail test paths
- OMITTED `brainstorming`: Design D6 fully specifies behavior
- OMITTED `frontend-ui-ux`: Backend command handler, not UI

- [ ] **Step 1: Write failing tests for cmd_model dry-run**

Add to `tests/unit/core/commands/test_builtin.py`:

```python
from pyclaw.core.commands.builtin import cmd_model
from pyclaw.infra.settings import AgentSettings, ProviderSettings


def _make_agent_settings(**kwargs) -> AgentSettings:
    return AgentSettings.model_validate(kwargs)


@pytest.mark.asyncio
async def test_cmd_model_valid_prefix_passes_dryrun() -> None:
    """Model with matching provider prefix should set model_override."""
    store = InMemorySessionStore()
    router = SessionRouter(store=store)
    sid, _ = await router.resolve_or_create("k", "ws")
    deps = _mock_deps_with_store(store)
    agent_settings = _make_agent_settings(
        providers={
            "anthropic": {"apiKey": "k", "baseURL": "http://a", "prefixes": ["anthropic"]},
            "openai": {"apiKey": "k", "baseURL": "http://o", "prefixes": ["openai", "azure_openai"]},
        },
    )
    ctx, reply, _ = _build_ctx(
        session_id=sid, session_key="k", deps=deps, session_router=router
    )
    ctx.agent_settings = agent_settings

    await cmd_model("azure_openai/gpt-5.4-pro", ctx)

    msg = reply.await_args[0][0]
    assert "✓" in msg or "切换" in msg
    # Verify model_override was persisted
    tree = await store.load(sid)
    assert tree is not None
    assert tree.header.model_override == "azure_openai/gpt-5.4-pro"


@pytest.mark.asyncio
async def test_cmd_model_invalid_prefix_rejected() -> None:
    """Model with no matching provider should be rejected with error."""
    store = InMemorySessionStore()
    router = SessionRouter(store=store)
    sid, _ = await router.resolve_or_create("k", "ws")
    deps = _mock_deps_with_store(store)
    agent_settings = _make_agent_settings(
        providers={
            "anthropic": {"apiKey": "k", "baseURL": "http://a", "prefixes": ["anthropic"]},
            "openai": {"apiKey": "k", "baseURL": "http://o", "prefixes": ["openai"]},
        },
    )
    ctx, reply, _ = _build_ctx(
        session_id=sid, session_key="k", deps=deps, session_router=router
    )
    ctx.agent_settings = agent_settings

    await cmd_model("vertex_ai/gemini-pro", ctx)

    msg = reply.await_args[0][0]
    assert "❌" in msg
    # Verify model_override was NOT changed
    tree = await store.load(sid)
    assert tree is not None
    assert tree.header.model_override is None or tree.header.model_override != "vertex_ai/gemini-pro"


@pytest.mark.asyncio
async def test_cmd_model_dryrun_fail_does_not_pollute_state() -> None:
    """After failed dry-run, /model with no args should show original model."""
    store = InMemorySessionStore()
    router = SessionRouter(store=store)
    sid, _ = await router.resolve_or_create("k", "ws")
    deps = _mock_deps_with_store(store)
    agent_settings = _make_agent_settings(
        providers={
            "anthropic": {"apiKey": "k", "baseURL": "http://a", "prefixes": ["anthropic"]},
        },
    )
    ctx, reply, _ = _build_ctx(
        session_id=sid, session_key="k", deps=deps, session_router=router
    )
    ctx.agent_settings = agent_settings

    # Try invalid model
    await cmd_model("vertex_ai/gemini-pro", ctx)
    assert "❌" in reply.await_args[0][0]

    # Verify state not polluted
    tree = await store.load(sid)
    assert tree is not None
    assert tree.header.model_override is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/unit/core/commands/test_builtin.py::test_cmd_model_valid_prefix_passes_dryrun -v`
Expected: FAIL — `cmd_model` doesn't do dry-run validation yet (or `agent_settings` not used)

- [ ] **Step 3: Add dry-run validation to cmd_model**

In `src/pyclaw/core/commands/builtin.py`, modify the `cmd_model` function. Add the import at the top area (after existing imports):

```python
from pyclaw.core.agent.llm import LLMError, LLMErrorCode, resolve_provider_for_model
```

Then modify `cmd_model` (the section after `if not target:` ... `return`, before saving the header). Insert the dry-run block between the `if not target:` early return and the `tree = await ctx.deps.session_store.load(...)` line:

```python
async def cmd_model(args: str, ctx: CommandContext) -> None:
    from pyclaw.models import ModelChangeEntry, generate_entry_id, now_iso

    target = args.strip()
    available = list_available_models(ctx.agent_settings)

    if not target:
        tree = await ctx.deps.session_store.load(ctx.session_id)
        current = (
            tree.header.model_override if tree and tree.header.model_override else None
        ) or getattr(ctx.deps.llm, "default_model", "(unknown)")

        lines = [f"🤖 当前模型: `{current}`", ""]
        if available:
            lines.append("可用模型:")
            for provider, models in sorted(available.items()):
                lines.append(f"  📦 {provider}")
                for m in models:
                    lines.append(f"    • {m}")
        else:
            lines.append("⚠️ 配置中尚未声明可用模型列表 (agent.providers.<name>.models)。")
        await ctx.reply("\n".join(lines))
        return

    # NEW: dry-run validation — reject before persisting if no provider matches
    if ctx.agent_settings and getattr(ctx.agent_settings, "providers", None):
        try:
            resolve_provider_for_model(
                target,
                ctx.agent_settings.providers,
                default_provider=getattr(ctx.agent_settings, "default_provider", None),
                unknown_prefix_policy=getattr(ctx.agent_settings, "unknown_prefix_policy", "fail"),
            )
        except LLMError as exc:
            if exc.code == LLMErrorCode.PROVIDER_NOT_FOUND:
                await ctx.reply(f"❌ {exc}")
                return
            raise

    tree = await ctx.deps.session_store.load(ctx.session_id)
    if tree is None:
        await ctx.reply("❌ 会话不存在")
        return

    updated_header = tree.header.model_copy(update={"model_override": target})
    updated_tree = tree.model_copy(update={"header": updated_header})
    await ctx.deps.session_store.save_header(updated_tree)

    provider = "unknown"
    for prov, models in available.items():
        if target in models:
            provider = prov
            break

    entry = ModelChangeEntry(
        id=generate_entry_id(set(tree.entries.keys())),
        parent_id=tree.leaf_id,
        timestamp=now_iso(),
        provider=provider,
        model_id=target,
    )
    await ctx.deps.session_store.append_entry(ctx.session_id, entry, leaf_id=entry.id)

    await ctx.reply(f"✓ 模型已切换为 `{target}`（下次对话生效）")
```

Note: The `if ctx.agent_settings and getattr(...)` guard ensures backward compatibility when `agent_settings` is `None` (some test contexts don't set it). When `agent_settings` is not set or has no providers, the dry-run is skipped and old behavior applies.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/unit/core/commands/test_builtin.py::test_cmd_model_valid_prefix_passes_dryrun tests/unit/core/commands/test_builtin.py::test_cmd_model_invalid_prefix_rejected tests/unit/core/commands/test_builtin.py::test_cmd_model_dryrun_fail_does_not_pollute_state -v -W error::RuntimeWarning`
Expected: ALL 3 PASS

- [ ] **Step 5: Run full builtin command tests to confirm no regression**

Run: `pytest tests/unit/core/commands/test_builtin.py -v -W error::RuntimeWarning`
Expected: ALL PASS (existing + new)

- [ ] **Step 6: Commit**

```bash
git add src/pyclaw/core/commands/builtin.py tests/unit/core/commands/test_builtin.py
git commit -m "feat(commands): add dry-run validation to /model command

Before persisting model_override, validate that the model string can
be routed to a configured provider. Rejects with error message listing
available providers, preventing state pollution from bad model names.

Ref: openspec/changes/add-multi-provider-llm-client design D6"
```

**QA Scenarios:**
- Tool: `pytest`
- Steps: `pytest tests/unit/core/commands/test_builtin.py -v -W error::RuntimeWarning`
- Expected: All tests pass, including 3 new dry-run tests
- Verify: Invalid model prefix gets `❌` reply, valid prefix gets `✓`, failed dry-run doesn't save model_override

---

### Task 6: Config File Updates (Phase 6)

**Files:**
- Modify: `configs/pyclaw.example.json`
- Modify: `configs/pyclaw.json`

**Delegation Recommendation:**
- Category: `quick` — JSON edits only, no code logic
- Skills: [] — No specialized skills needed for config edits

**Skills Evaluation:**
- OMITTED all skills: Pure JSON config edits, no code, no tests, no debugging

- [ ] **Step 1: Update configs/pyclaw.example.json**

Replace the `agent.providers` section in `configs/pyclaw.example.json` with multi-provider 3-protocol sample:

```json
{
  "agent": {
    "default_model": "anthropic/claude-sonnet-4-20250514",
    "providers": {
      "anthropic": {
        "apiKey": "sk-your-key",
        "baseURL": "https://api.anthropic.com",
        "models": ["anthropic/claude-sonnet-4-20250514"],
        "prefixes": ["anthropic"]
      },
      "openai": {
        "apiKey": "sk-your-key",
        "baseURL": "https://api.openai.com/v1",
        "models": ["azure_openai/gpt-4o"],
        "prefixes": ["openai", "azure_openai", "minimax", "zhipuai", "deepseek"]
      },
      "gemini": {
        "apiKey": "sk-your-key",
        "baseURL": "https://generativelanguage.googleapis.com",
        "models": [],
        "prefixes": ["gemini", "vertex_ai"]
      }
    }
  }
}
```

Keep all other sections unchanged. The key change is:
1. `providers` now shows 3 providers instead of 1
2. Each provider has `prefixes` array
3. `default_model` updated to a reasonable anthropic model

- [ ] **Step 2: Update configs/pyclaw.json**

Add `prefixes` to the existing two providers in `configs/pyclaw.json`:

For `anthropic` provider, add: `"prefixes": ["anthropic"]`
For `openai` provider, add: `"prefixes": ["openai", "azure_openai", "minimax", "zhipuai", "xiaomi", "moonshot", "volcengine_maas", "deepseek"]`

Do NOT add a gemini provider (user isn't using it yet).
Do NOT change `apiKey` or `baseURL` values (they contain real credentials).

- [ ] **Step 3: Verify config loads without error**

Run: `python -c "from pyclaw.infra.settings import Settings; import json; d = json.loads(open('configs/pyclaw.example.json').read()); s = Settings.model_validate(d); print(f'Providers: {list(s.agent.providers.keys())}'); [print(f'  {n}: prefixes={p.prefixes}') for n, p in s.agent.providers.items()]"`

Expected output:
```
Providers: ['anthropic', 'openai', 'gemini']
  anthropic: prefixes=['anthropic']
  openai: prefixes=['openai', 'azure_openai', 'minimax', 'zhipuai', 'deepseek']
  gemini: prefixes=['gemini', 'vertex_ai']
```

- [ ] **Step 4: Commit**

```bash
git add configs/pyclaw.example.json configs/pyclaw.json
git commit -m "config: add multi-provider prefixes to example and production config

Example shows 3-protocol layout (anthropic+openai+gemini). Production
config adds prefixes to existing anthropic+openai providers so
azure_openai/* models route to the openai endpoint."
```

**QA Scenarios:**
- Tool: `python` inline
- Steps: Load both config files via `Settings.model_validate()` and verify no pydantic errors
- Expected: Both configs load successfully; prefixes are populated on providers
- Additional: `pytest tests/unit/infra/test_settings_completeness.py::test_existing_config_still_loads_with_new_fields -v` passes

---

### Task 7: Final Verification

**Files:** All modified files

**Delegation Recommendation:**
- Category: `unspecified-high` — Full suite verification, cross-cutting
- Skills: [`verification-before-completion`] — Must verify before claiming done

**Skills Evaluation:**
- INCLUDED `verification-before-completion`: Required before final commit/merge claim
- OMITTED all others: Verification only, no new code

- [ ] **Step 1: Run full test suite**

Run: `pytest tests/ --ignore=tests/e2e -v -W error::RuntimeWarning`
Expected: ≥1381 + ~20 new tests = ≥1401 passed, 0 failed, 0 RuntimeWarning

- [ ] **Step 2: Run LSP diagnostics on all modified files**

Run `lsp_diagnostics` on:
- `src/pyclaw/core/agent/llm.py`
- `src/pyclaw/core/agent/factory.py`
- `src/pyclaw/infra/settings.py`
- `src/pyclaw/core/commands/builtin.py`

Expected: No new errors or warnings

- [ ] **Step 3: Verify import chain works end-to-end**

Run: `python -c "
from pyclaw.core.agent.llm import LLMClient, resolve_provider_for_model, LLMErrorCode
from pyclaw.infra.settings import ProviderSettings, AgentSettings
ps = ProviderSettings.model_validate({'apiKey': 'k', 'baseURL': 'http://x', 'prefixes': ['anthropic']})
name, matched = resolve_provider_for_model('anthropic/claude', {'anthropic': ps})
assert name == 'anthropic'
client = LLMClient(default_model='test', providers={'anthropic': ps})
assert len(client._providers) == 1
print('All imports and basic wiring OK')
"`

Expected: "All imports and basic wiring OK"

- [ ] **Step 4: Verify backward compat — existing test files unchanged**

Run: `pytest tests/e2e/conftest.py --co -q 2>/dev/null; pytest tests/unit/core/agent/test_runner_deps_workspace.py -v -W error::RuntimeWarning`
Expected: PASS (old LLMClient signatures still work)

- [ ] **Step 5: Verify git status is clean and commit history is correct**

Run: `git log --oneline -6`
Expected: See the 5 commits from Tasks 1-6, each with clear feat/config messages

**QA Scenarios:**
- Tool: `pytest`
- Steps: `pytest tests/ --ignore=tests/e2e -W error::RuntimeWarning` full suite
- Expected: ≥1401 tests passed, 0 failed
- Additional: LSP diagnostics clean on all 4 modified source files

---

## Commit Strategy

| Commit # | Scope | Tasks | Message Pattern |
|----------|-------|-------|----------------|
| 1 | Pure additions | Task 1 | `feat(settings): add multi-provider routing fields` |
| 2 | Pure function + tests | Task 2 | `feat(llm): add resolve_provider_for_model 6-layer routing` |
| 3 | Refactor + compat | Task 3 | `feat(llm): LLMClient multi-provider per-call credential routing` |
| 4 | Behavior switch | Task 4 | `feat(factory): wire multi-provider dict to LLMClient` |
| 5 | Defensive UX | Task 5 | `feat(commands): add dry-run validation to /model command` |
| 6 | Config | Task 6 | `config: add multi-provider prefixes to example and production config` |

**Rollback safety:** Commits 1-3 are pure additions — they add new fields, functions, and paths without changing behavior. Commit 4 is the actual switch. If E2E fails, revert only commit 4; commits 1-3 remain harmlessly in place.

## Success Criteria

1. `pytest tests/ --ignore=tests/e2e -W error::RuntimeWarning` passes ≥1401 tests with 0 failures
2. `resolve_provider_for_model` correctly routes all 6 layers (verified by 10 unit tests)
3. `LLMClient(providers=...)` resolves per-call credentials (verified by 6 unit tests)
4. `LLMClient(api_key=, api_base=)` old signature still works (verified by existing + 1 new test)
5. `cmd_model` rejects unknown model prefixes with error message (verified by 3 unit tests)
6. `configs/pyclaw.example.json` and `configs/pyclaw.json` load without pydantic errors
7. LSP diagnostics clean on all modified source files


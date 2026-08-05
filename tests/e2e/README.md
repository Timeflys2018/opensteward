# E2E Tests

End-to-end tests that exercise Unione against a real LLM API. These tests are
**auto-skipped** when `UNIONE_LLM_API_KEY` is unset (see
[`conftest.py`](./conftest.py)) and never run as part of the default
`pytest tests/` invocation in CI.

## Required Environment

| Variable | Required | Notes |
|---|---|---|
| `UNIONE_LLM_API_KEY` | Yes | Provider API key. Tests skip when unset. |
| `UNIONE_LLM_MODEL` | No | Defaults to `anthropic/ppio/pa/claude-sonnet-4-6`. |
| `UNIONE_LLM_API_BASE` | No | Override for OpenAI-compatible proxies. |

## Run

```bash
UNIONE_LLM_API_KEY=sk-... .venv/bin/pytest tests/e2e/ -v
```

To run only sub-agent e2e tests:

```bash
UNIONE_LLM_API_KEY=sk-... .venv/bin/pytest tests/e2e/test_subagent_real_llm.py -v
```

## Test Suites

- [`test_agent_e2e.py`](./test_agent_e2e.py) — Main agent runner against real LLM.
- [`test_curator_e2e.py`](./test_curator_e2e.py) — Curator lifecycle + LLM extraction.
- [`test_subagent_real_llm.py`](./test_subagent_real_llm.py) — Sub-agent executor I/O
  contract (success path, isolated session_id, timeout truncation, multi-turn
  tool_call_id propagation regression — see commit 306a489).

## Marker

All e2e tests carry `@pytest.mark.e2e` and the conftest's
`pytest_collection_modifyitems` hook auto-skips them when the API key is
missing. Do **not** add e2e tests to `tests/unit/` or remove the `e2e`
marker — CI runs `pytest tests/ --ignore=tests/e2e` and would charge real
API tokens otherwise.

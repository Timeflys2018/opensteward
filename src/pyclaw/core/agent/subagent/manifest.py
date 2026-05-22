from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,63}$")


class AgentManifest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str = Field(..., min_length=1, max_length=64)
    description: str = Field(..., min_length=1, max_length=1024)

    model: str | None = None
    allowed_tools: list[str] | None = None
    max_turns: int | None = None
    timeout_seconds: float | None = None

    omit_memory_context: bool = False
    omit_skills_catalog: bool = False
    omit_working_memory: bool = False
    omit_streaming_progress: bool = False

    system_prompt: str = ""
    source: str = "user"

    @field_validator("name")
    @classmethod
    def _validate_name_format(cls, value: str) -> str:
        if not _NAME_PATTERN.match(value):
            raise ValueError(
                f"name must be lowercase letters/digits/hyphens, "
                f"start with a letter, 1-64 chars (got {value!r})"
            )
        return value

    @model_validator(mode="before")
    @classmethod
    def _normalize_tools_alias(cls, data):
        if not isinstance(data, dict) or "tools" not in data:
            return data
        data = dict(data)
        # Explicit allowed_tools always wins over the legacy `tools` alias.
        if "allowed_tools" in data:
            data.pop("tools")
        else:
            data["allowed_tools"] = data.pop("tools")
        return data

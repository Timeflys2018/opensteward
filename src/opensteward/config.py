"""模型配置：默认显式、导入用真解析、密钥只在内存。

三条硬要求写在下面每个函数旁边，理由都是实测踩过的：

- **JSONC 必须真解析**。真实 opencode 配置里每个供应商的 `baseURL` 都含 `http://`，
  用"逐行正则去 `//`"会把端点砍成 `http:`。这里按字符串状态机剥注释。
- **默认模型必须已被声明**。只"能被前缀规则路由"的模型会在首轮请求时才在 API 侧
  失败——把错误留在启动时，而不是留给用户的第一句话。
- **密钥不落盘、不进日志、不进异常**。导入到的密钥只在内存里；对外呈现统一掩码。
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from zeyi.core.agent.llm import (
    LLMError,
    provider_needs_api_key,
    resolve_provider_for_model,
)
from zeyi.infra.settings import AgentSettings, ModelEntry, ProviderSettings, Settings

logger = logging.getLogger(__name__)


class ConfigError(RuntimeError):
    """模型配置不可用。消息里只允许出现变量名、路径与供应商名，不得含密钥。"""


DEEPSEEK_PROVIDER = "deepseek"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_ENV_VAR = "DEEPSEEK_API_KEY"
DEEPSEEK_DEFAULT_MODEL = "deepseek-chat"
DEEPSEEK_MODELS = ("deepseek-chat", "deepseek-reasoner")

COMPATIBLE_NPM = frozenset({"@ai-sdk/openai-compatible", "@ai-sdk/openai"})

_ENV_PATTERN = re.compile(r"\{env:([^{}]+)\}")
_FILE_PATTERN = re.compile(r"\{file:([^{}]+)\}")


def parse_jsonc(text: str) -> dict[str, Any]:
    """解析带行注释、块注释与尾逗号的 JSON。"""
    stripped = _strip_trailing_commas(_strip_comments(text))
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON：{exc}") from exc
    if not isinstance(parsed, dict):
        raise ConfigError("配置文件顶层必须是对象")
    return parsed


def _strip_comments(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if nxt == "*":
                i += 2
                while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                    i += 1
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_commas(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def resolve_secret(spec: str) -> str:
    """明文 / ``{env:VAR}`` / ``{file:path}`` 三种写法统一取值，去掉首尾空白。

    首部也必须去：UTF-8 BOM 或前导空格会变成密钥的一部分，直到首轮请求才以 401 暴露。
    """
    if not isinstance(spec, str):
        raise ConfigError(f"密钥必须是字符串，收到 {type(spec).__name__}")

    env_match = _ENV_PATTERN.fullmatch(spec.strip())
    if env_match:
        name = env_match.group(1).strip()
        value = os.environ.get(name)
        if value is None or not value.strip():
            raise ConfigError(f"环境变量 {name} 未设置或为空，无法取得模型密钥")
        return value.strip()

    file_match = _FILE_PATTERN.fullmatch(spec.strip())
    if file_match:
        path = Path(file_match.group(1).strip()).expanduser()
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ConfigError(f"无法读取密钥文件 {path}：{exc.strerror or exc}") from exc
        value = raw.lstrip("\ufeff").strip()
        if not value:
            raise ConfigError(f"密钥文件 {path} 去掉空白后为空")
        return value

    return spec.strip()


def import_providers(
    config_path: str | Path,
    names: list[str],
    *,
    builtin_names: set[str] | frozenset[str],
) -> dict[str, ProviderSettings]:
    """从本机 opencode 配置按供应商名导入。密钥只留在返回值里。"""
    path = Path(config_path).expanduser()
    if not path.is_file():
        raise ConfigError(f"导入来源不存在：{path}")
    data = parse_jsonc(path.read_text(encoding="utf-8"))
    providers_raw = data.get("provider")
    if not isinstance(providers_raw, dict):
        raise ConfigError(f"{path} 里没有 provider 段")

    importable = sorted(
        name
        for name, body in providers_raw.items()
        if isinstance(body, dict) and body.get("npm") in COMPATIBLE_NPM
    )

    imported: dict[str, ProviderSettings] = {}
    for name in names:
        if name in builtin_names:
            raise ConfigError(f"导入名 {name!r} 与内置供应商同名，拒绝覆盖内置供应商")
        body = providers_raw.get(name)
        if not isinstance(body, dict):
            raise ConfigError(f"供应商 {name!r} 不在 {path} 中；可导入项：{importable}")
        npm = body.get("npm")
        if npm not in COMPATIBLE_NPM:
            raise ConfigError(
                f"供应商 {name!r} 的协议 {npm!r} 不受支持（仅 OpenAI 兼容）；"
                f"可导入项：{importable}"
            )
        raw_options = body.get("options")
        options: dict[str, Any] = raw_options if isinstance(raw_options, dict) else {}
        api_key_spec = options.get("apiKey")
        api_key = (
            resolve_secret(api_key_spec)
            if isinstance(api_key_spec, str) and api_key_spec.strip()
            else None
        )
        raw_models = body.get("models")
        declared_models: dict[str, Any] = raw_models if isinstance(raw_models, dict) else {}
        base_url = options.get("baseURL")
        imported[name] = ProviderSettings(
            api_key=api_key,
            base_url=base_url if isinstance(base_url, str) else None,
            models={model_id: ModelEntry() for model_id in declared_models},
            litellm_provider="openai",
        )

    _warn_about_duplicated_models(imported)
    return imported


def _warn_about_duplicated_models(imported: dict[str, ProviderSettings]) -> None:
    owners: dict[str, list[str]] = {}
    for name, provider in imported.items():
        for model_id in provider.models:
            owners.setdefault(model_id, []).append(name)
    for model_id, names in owners.items():
        if len(names) > 1:
            logger.warning(
                "模型 %s 在多个导入供应商下声明（%s）；按给定顺序取最靠前者 %s",
                model_id,
                "、".join(names),
                names[0],
            )


def validate_default_model(agent: AgentSettings) -> None:
    """默认模型必须被某个供应商显式声明过；前缀可路由不算。"""
    declared = sorted(
        model_id for provider in agent.providers.values() for model_id in provider.models
    )
    if agent.default_model in declared:
        return
    raise ConfigError(
        f"默认模型 {agent.default_model!r} 未被任何供应商声明；已声明的可用模型：{declared}"
    )


def mask_secret(value: str) -> str:
    """只留一个短前缀作为提示，长度与其余部分都不泄露。"""
    if not value:
        return ""
    if len(value) <= 6:
        return "*" * len(value)
    return value[:3] + "*" * 8


def deepseek_key_env_var() -> str:
    return DEEPSEEK_ENV_VAR


def require_default_key() -> str:
    raw = os.environ.get(DEEPSEEK_ENV_VAR)
    if raw is None or not raw.strip():
        raise ConfigError(
            f"缺少模型密钥：请设置环境变量 {DEEPSEEK_ENV_VAR}"
            f"（DeepSeek 官方端点的 API key）后重试"
        )
    return raw.strip()


def missing_model_key(settings: Settings) -> str | None:
    """模型密钥是否缺失：``None`` 表示已配置，否则返回给用户看的一句话。

    启动不再因为没密钥而失败——用户要靠这个界面进「设置 → 模型」填自己的 key，
    把服务挡在门外就等于把唯一的配置入口关掉了。密钥内容一律不进消息。

    看的是**默认模型所属的那个供应商**，不是"随便哪个供应商有 key"：另一个供应商
    有 key 而默认模型那家没配，服务端说"已就绪"、用户一说话仍然认证失败。
    """
    agent = settings.agent
    if not agent.providers:
        return _missing_key_message(DEEPSEEK_PROVIDER)
    try:
        name, ps = resolve_provider_for_model(
            agent.default_model,
            agent.providers,
            default_provider=agent.default_provider,
            unknown_prefix_policy=agent.unknown_prefix_policy,
        )
    except LLMError:
        # 模型解析不了（未声明）是另一类配置错误，这里不冒充"已就绪"。
        return None
    if not provider_needs_api_key(name, ps):
        return None
    return _missing_key_message(name)


def _missing_key_message(provider: str) -> str:
    hint = (
        f"，或设置环境变量 {DEEPSEEK_ENV_VAR}（DeepSeek 官方端点的 API key）"
        if provider == DEEPSEEK_PROVIDER
        else "，或检查配置文件里引用的环境变量/密钥文件"
    )
    return f"尚未配置模型密钥（供应商 {provider}）：请在「设置 → 模型」填写 API Key{hint}"


def default_agent_settings(*, api_key: str | None = None) -> AgentSettings:
    """默认供应商：DeepSeek 官方端点，默认模型显式声明并带模态。"""
    models = {
        model_id: ModelEntry() for model_id in DEEPSEEK_MODELS
    }
    return AgentSettings(
        default_model=DEEPSEEK_DEFAULT_MODEL,
        default_provider=DEEPSEEK_PROVIDER,
        providers={
            DEEPSEEK_PROVIDER: ProviderSettings(
                api_key=api_key,
                base_url=DEEPSEEK_BASE_URL,
                models=models,
                litellm_provider="openai",
            )
        },
    )


__all__ = [
    "COMPATIBLE_NPM",
    "ConfigError",
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_DEFAULT_MODEL",
    "DEEPSEEK_ENV_VAR",
    "DEEPSEEK_PROVIDER",
    "deepseek_key_env_var",
    "default_agent_settings",
    "import_providers",
    "mask_secret",
    "missing_model_key",
    "parse_jsonc",
    "require_default_key",
    "resolve_secret",
    "validate_default_model",
]

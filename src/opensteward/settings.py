"""产品层配置装载：唯一入口，位置固定。

配置位置是确定的——环境变量显式指定优先，否则是数据根旁的固定路径。
产品层不走引擎的配置搜索（``CONFIG_SEARCH_PATHS`` 里含工作目录相对路径），
因为那会让"在某个目录下启动"意外改变读到的配置。
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from opensteward.config import (
    DEEPSEEK_PROVIDER,
    ConfigError,
    deepseek_key_env_var,
    default_agent_settings,
    import_providers,
    resolve_secret,
    validate_default_model,
)
from opensteward.credentials import apply_credentials
from zeyi.infra.settings import Settings

logger = logging.getLogger(__name__)

CONFIG_ENV_VAR = "OPENSTEWARD_CONFIG"
SKILLS_DIRS_ENV_VAR = "OPENSTEWARD_SKILLS_DIRS"
SKILLS_DIRS_KEY = "skills_dirs"
DEFAULT_CONFIG_PATH = Path("~/.opensteward/opensteward.json")
LEGACY_HOME_NAME = "zeyi"


@dataclass(frozen=True)
class SkillsExport:
    """技能导出目录的解析结果。

    ``dirs`` 为空表示未配置导出，技能子系统应与未引入该能力的版本完全一致。
    ``warning`` 只在"用户设了环境变量但值为空"这类会被误认为已生效的情况出现。
    """

    dirs: list[Path]
    warning: str | None = None
    #: 浏览器可执行文件（配置里的 `browser.executable`）；空表示让产品自己找。
    browser_executable: str | None = None
    #: 主动记忆开关与阈值（配置里的 `proactive_memory`）。
    proactive_enabled: bool = True
    proactive_min_messages: int = 3
    #: 巡检间隔（秒）。默认 5 分钟：只在有新用户消息时才调模型。
    proactive_interval_seconds: int = 300

MINIMAL_CONFIG: dict[str, object] = {
    "channels": {"web": {"enabled": True}},
}


def default_config_path() -> Path:
    return DEFAULT_CONFIG_PATH.expanduser()


def active_config_path(*, default_config: Path | None = None) -> Path:
    """当前生效的配置文件路径：显式参数 > 环境变量 > 默认位置。

    `load`/`load_with_skills` 与配置写回必须认同一个文件，否则界面改一份、
    启动读另一份，用户会看到"保存了但没生效"且无从查起。
    """
    env_value = os.environ.get(CONFIG_ENV_VAR)
    if env_value:
        return Path(env_value).expanduser()
    return (default_config or default_config_path()).expanduser()


def load(
    config_path: str | Path | None = None,
    *,
    default_config: Path | None = None,
) -> Settings:
    """装载产品配置。

    :param config_path: 显式指定的配置文件；缺失即失败，不回落默认。
    :param default_config: 默认配置文件路径（测试用；生产走 ``~/.opensteward/opensteward.json``）。
    :raises FileNotFoundError: 显式指定的文件不存在。
    :raises RuntimeError: 首次启动时无法写出最小默认配置。
    """
    if config_path is not None:
        return _read(Path(config_path).expanduser())

    path = active_config_path(default_config=default_config)
    if not path.is_file():
        _write_minimal(path)
    return _read(path)


def load_with_skills(
    config_path: str | Path | None = None,
    *,
    default_config: Path | None = None,
) -> tuple[Settings, SkillsExport]:
    """装载配置，同时返回技能导出目录。

    返回二元组而不是往 ``Settings`` 上挂字段：引擎的 ``Settings`` 是 ``extra=forbid``，
    ``SkillSettings`` 是 ``extra=ignore``——挂错位置前者报错、后者被静默丢弃，两种都是坑。
    """
    if config_path is not None:
        return _read_with_skills(Path(config_path).expanduser())

    path = active_config_path(default_config=default_config)
    if not path.is_file():
        _write_minimal(path)
    return _read_with_skills(path)


def validate_engine(data: Mapping[str, object]) -> Settings:
    """按启动时的同一套规则校验一份原始配置，不读盘、不落盘、不碰凭据。

    配置写回时用它做前置校验：写坏一个键的后果是服务起不来，而用户点"保存"时
    应该立刻被告知，而不是下次启动才发现。

    `tests/unit/test_opensteward_config_write.py` 锁住了它与 `load_with_skills`
    的判定一致性——两边规则漂移会让校验变成安慰剂。
    """
    body = dict(data)
    for key in ("browser", "proactive_memory", SKILLS_DIRS_KEY):
        body.pop(key, None)
    agent = body.get("agent")
    if isinstance(agent, dict):
        # 必须拷贝：`_pop_provider_import` 是就地弹出，浅拷贝会让调用方传进来的
        # dict 被悄悄改掉——校验函数有副作用，调用方第二次用它就少了这个键。
        body["agent"] = dict(agent)
    provider_import = _pop_provider_import(body)
    settings = Settings.model_validate(body)
    # 与 `_read_with_skills` 走同一条流水线，只省掉会写盘的 `apply_credentials` 与
    # 只提示不判断的 `warn_about_legacy_data`。少做一步就是放过一个"保存时不说、
    # 启动时必炸"的配置：导入来源不存在、默认模型没被声明都属此类。密钥引用解不开
    # 不在其内——那按未配置处理，服务照样能起来让人在界面里填。
    _apply_provider_import(settings, provider_import)
    _resolve_provider_keys(settings)
    _apply_product_defaults(settings, body)
    _apply_agent_defaults(settings)
    _resolve_channel_secrets(settings)
    return settings


def load_channels(config_path: str | Path | None = None) -> Settings:
    """只为"主动调飞书"这类不需要模型的命令装载配置。

    `opensteward feishu probe|send|read` 用的是飞书自己的凭据，与模型无关；走 `load()`
    会因为没 export 模型密钥的**环境变量**直接抛 ConfigError，把一个本来能用的命令卡死。
    这里跳过供应商密钥解析与默认模型校验——它们只影响对话，不影响发消息。
    """
    path = (
        Path(config_path).expanduser()
        if config_path is not None
        else active_config_path()
    )
    if not path.is_file():
        raise FileNotFoundError(f"配置文件不存在: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("browser", "proactive_memory", SKILLS_DIRS_KEY):
        data.pop(key, None)
    agent = data.get("agent")
    if isinstance(agent, dict):
        data["agent"] = dict(agent)
    _pop_provider_import(data)
    settings = Settings.model_validate(data)
    _resolve_channel_secrets(settings)
    return settings


def _read(path: Path) -> Settings:
    return _read_with_skills(path)[0]


def _read_with_skills(path: Path) -> tuple[Settings, SkillsExport]:
    if not path.is_file():
        raise FileNotFoundError(f"配置文件不存在: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    # `browser` 也属于产品层：引擎 Settings 是 extra=forbid，不先剥离会启动失败。
    browser_section = data.pop("browser", None)
    proactive_section = data.pop("proactive_memory", None) or {}
    provider_import = _pop_provider_import(data)
    skills = _pop_skills_export(data, path)
    settings = Settings.model_validate(data)
    _apply_provider_import(settings, provider_import)
    _resolve_provider_keys(settings)
    _resolve_channel_secrets(settings)
    _apply_product_defaults(settings, data)
    _apply_agent_defaults(settings)
    apply_credentials(settings)
    warn_about_legacy_data(settings)
    skills = SkillsExport(
        dirs=skills.dirs,
        warning=skills.warning,
        browser_executable=_pop_browser_executable(browser_section),
        proactive_enabled=_flag(proactive_section, "enabled", True),
        proactive_min_messages=_positive_int(proactive_section, "min_messages", 3),
        proactive_interval_seconds=_positive_int(proactive_section, "interval_seconds", 300),
    )
    return settings, skills


def _pop_provider_import(data: dict[str, object]) -> dict[str, object] | None:
    """取出 ``agent.providers_from_opencode`` 并从待校验数据里删掉。

    引擎的 ``AgentSettings`` 是 ``extra="ignore"``：留着会被静默丢弃，用户以为导入了
    其实没有——比报错更糟。所以显式取出，由产品层自己应用。
    """
    agent = data.get("agent")
    if not isinstance(agent, dict):
        return None
    spec = agent.pop("providers_from_opencode", None)
    return spec if isinstance(spec, dict) else None


def _apply_provider_import(settings: Settings, spec: dict[str, object] | None) -> None:
    """把 opencode 的供应商转成引擎的 ProviderSettings。密钥只在内存里。"""
    if not spec:
        return
    path = spec.get("path")
    names_raw = spec.get("providers")
    if not isinstance(path, str) or not path.strip():
        raise ConfigError("providers_from_opencode 需要 `path`（opencode 配置路径）")
    if not isinstance(names_raw, list) or not names_raw:
        raise ConfigError("providers_from_opencode 需要非空的 `providers` 名单")
    imported = import_providers(
        path,
        [str(name) for name in names_raw],
        builtin_names=frozenset({DEEPSEEK_PROVIDER}),
    )
    settings.agent.providers.update(imported)


def _flag(section: object, key: str, default: bool) -> bool:
    if not isinstance(section, dict):
        return default
    value = section.get(key)
    return bool(value) if isinstance(value, bool) else default


def _positive_int(section: object, key: str, default: int) -> int:
    if not isinstance(section, dict):
        return default
    value = section.get(key)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return default


def _pop_browser_executable(section: object) -> str | None:
    if not isinstance(section, dict):
        return None
    value = section.get("executable")
    return str(value).strip() or None if isinstance(value, str) else None


def _pop_skills_export(data: dict[str, object], config_path: Path) -> SkillsExport:
    """取出 ``skills_dirs`` 并从待校验数据里删除它。

    必须先删：引擎 ``Settings`` 不接受未知键，留着会让启动直接失败。相对路径相对
    **配置文件所在目录**解析，不依赖工作目录，否则 ``cd /tmp && opensteward serve``
    会读到另一份导出。
    """
    raw = data.pop(SKILLS_DIRS_KEY, None)
    base = config_path.parent

    env_raw = os.environ.get(SKILLS_DIRS_ENV_VAR)
    if env_raw is not None:
        entries = [part.strip() for part in env_raw.split(":")]
        entries = [part for part in entries if part]
        if entries:
            return SkillsExport(dirs=[_resolve(part, base) for part in entries])
        return SkillsExport(
            dirs=_as_dirs(raw, base),
            warning=f"环境变量 {SKILLS_DIRS_ENV_VAR} 为空，已忽略",
        )

    return SkillsExport(dirs=_as_dirs(raw, base))


def _as_dirs(raw: object, base: Path) -> list[Path]:
    if not isinstance(raw, list):
        return []
    return [_resolve(str(entry), base) for entry in raw if str(entry).strip()]


def _resolve(entry: str, base: Path) -> Path:
    expanded = Path(entry).expanduser()
    if expanded.is_absolute():
        return expanded
    return (base / expanded).resolve()


def _apply_product_defaults(settings: Settings, data: dict[str, object]) -> None:
    """用户没显式写网页通道开关时默认启用。

    P0 的产品形态就是"网页通道里的个人助理"；默认关掉它等于发布一个没有界面的产品。
    显式写 ``channels.web.enabled=false`` 仍然被尊重。
    """
    channels = data.get("channels")
    web = channels.get("web") if isinstance(channels, dict) else None
    if isinstance(web, dict) and "enabled" in web:
        return
    settings.channels.web.enabled = True


def _resolve_provider_keys(settings: Settings) -> None:
    """配置文件里的 apiKey 接受 ``{env:VAR}`` / ``{file:path}``，不是只认明文。

    只让导入路径认这种写法的话，想用自己的端点的用户就只能把明文密钥写进数据根，
    正好与"密钥不落盘"冲突。明文写法仍然原样接受。

    解析失败**置空不抛**：抛就是 E14 那个"填错凭据连设置界面都打不开"复活——
    配置里写着 ``{env:VAR}`` 而当前 shell 没 export 时，用户连进来填密钥的界面都没有。
    缺失的密钥由 ``missing_model_key`` 报给界面、由 ``LLMClient.stream`` 在对话时报出。
    """
    for name, provider in settings.agent.providers.items():
        spec = provider.api_key
        if not isinstance(spec, str) or not spec.strip().startswith("{"):
            continue
        try:
            provider.api_key = resolve_secret(spec)
        except ConfigError as exc:
            logger.warning("供应商 %s 的密钥无法解析（%s），按未配置处理", name, exc)
            provider.api_key = None


def _resolve_channel_secrets(settings: Settings) -> None:
    """通道密钥与供应商密钥一样认 ``{env:}`` / ``{file:}``，必须在这里解析成真实值。

    不解析的后果是最坏的那种：连接器判定那一层解析了（于是显示"可用"），而引擎与
    `opensteward feishu` 拿到的是字面引用串，第一次换令牌就失败——用户看到可用却一条
    消息也发不出去。

    解析失败**不许抛**：抛就是 E14 那个"填错凭据连设置界面都打不开"复活。置空可以让
    它走同一条可恢复路径，`cli.py` 的凭据提示也照常生效。
    """
    feishu = settings.channels.feishu
    spec = feishu.app_secret
    if isinstance(spec, str) and spec.strip().startswith("{"):
        try:
            feishu.app_secret = resolve_secret(spec)
        except ConfigError as exc:
            logger.warning("channels.feishu.appSecret 无法解析（%s），按未配置处理", exc)
            feishu.app_secret = ""


def _apply_agent_defaults(settings: Settings) -> None:
    """用户没配供应商时用产品默认（DeepSeek），密钥取自声明的环境变量。

    密钥必须在这里接进 ``ProviderSettings.api_key``：引擎只在它非空时才把密钥交给
    litellm，否则 litellm 会按自己的规则去找 ``OPENAI_API_KEY``，报出的变量名与实际
    该设的那个不是同一个。用户在配置文件里显式配了供应商时不覆盖他。
    """
    if not settings.agent.providers:
        settings.agent = default_agent_settings(api_key=_env_model_key())
    validate_default_model(settings.agent)


def _env_model_key() -> str | None:
    """声明的环境变量里的密钥；未设置或只有空白时返回 None。

    首尾必须去：UTF-8 BOM 或前导空格会变成密钥的一部分，直到首轮请求才以 401 暴露。
    """
    raw = os.environ.get(deepseek_key_env_var())
    if raw is None:
        return None
    return raw.strip() or None


_LEGACY_SUBDIRS = ("memory", "sessions")


def warn_about_legacy_data(settings: Settings) -> None:
    """旧引擎数据目录存在、而新数据根为空时提示一次。只提示，不搬动任何东西。"""
    legacy_home = Path(f"~/.{LEGACY_HOME_NAME}").expanduser()
    if not legacy_home.is_dir():
        return
    root = Path(settings.data_root).expanduser()
    for sub in _LEGACY_SUBDIRS:
        old = legacy_home / sub
        if not (old.is_dir() and any(old.iterdir())):
            continue
        new = root / sub
        if new.is_dir() and any(new.iterdir()):
            continue
        logger.warning(
            "检测到旧数据目录 %s（非空），新数据根 %s 为空；"
            "不会自动迁移。如需沿用，请手工复制后再启动。",
            old,
            new,
        )


def _write_minimal(path: Path) -> None:
    body = json.dumps(MINIMAL_CONFIG, ensure_ascii=False, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(f"无法写入默认配置 {path}: {exc}") from exc
    logger.info("已创建默认配置: %s", path)

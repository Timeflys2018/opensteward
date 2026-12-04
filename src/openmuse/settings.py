"""产品层配置装载：唯一入口，位置固定。

配置位置是确定的——环境变量显式指定优先，否则是数据根旁的固定路径。
产品层不走引擎的配置搜索（``CONFIG_SEARCH_PATHS`` 里含工作目录相对路径），
因为那会让"在某个目录下启动"意外改变读到的配置。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from openmuse.config import default_agent_settings, validate_default_model
from openmuse.credentials import apply_credentials
from zeyi.infra.settings import Settings

logger = logging.getLogger(__name__)

CONFIG_ENV_VAR = "OPENMUSE_CONFIG"
DEFAULT_CONFIG_PATH = Path("~/.openmuse/openmuse.json")
LEGACY_HOME_NAME = "zeyi"

MINIMAL_CONFIG: dict[str, object] = {
    "channels": {"web": {"enabled": True}},
}


def default_config_path() -> Path:
    return DEFAULT_CONFIG_PATH.expanduser()


def load(
    config_path: str | Path | None = None,
    *,
    default_config: Path | None = None,
) -> Settings:
    """装载产品配置。

    :param config_path: 显式指定的配置文件；缺失即失败，不回落默认。
    :param default_config: 默认配置文件路径（测试用；生产走 ``~/.openmuse/openmuse.json``）。
    :raises FileNotFoundError: 显式指定的文件不存在。
    :raises RuntimeError: 首次启动时无法写出最小默认配置。
    """
    if config_path is not None:
        return _read(Path(config_path).expanduser())

    env_value = os.environ.get(CONFIG_ENV_VAR)
    if env_value:
        return _read(Path(env_value).expanduser())

    path = (default_config or default_config_path()).expanduser()
    if not path.is_file():
        _write_minimal(path)
    return _read(path)


def _read(path: Path) -> Settings:
    if not path.is_file():
        raise FileNotFoundError(f"配置文件不存在: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    settings = Settings.model_validate(data)
    _apply_product_defaults(settings, data)
    _apply_agent_defaults(settings)
    apply_credentials(settings)
    warn_about_legacy_data(settings)
    return settings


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


def _apply_agent_defaults(settings: Settings) -> None:
    """用户没配供应商时用产品默认（DeepSeek），并校验默认模型确实被声明过。"""
    if not settings.agent.providers:
        settings.agent = default_agent_settings()
    validate_default_model(settings.agent)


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

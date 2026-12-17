"""配置写回：界面改的那几行，怎么安全地落到磁盘上。

三条硬要求，每条都对应一种真实事故：

1. **保留未知键**。用户可能手写了 `agent`、`skills_dirs` 或将来才有的键；
   整份重写会把它们抹掉，那是静默数据丢失。
2. **写前校验**。写坏一个键的后果是服务起不来，而用户点"保存"时就该知道。
3. **密钥不进主配置**。`opensteward.json` 是会被复制、被贴进 issue 的文件。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from opensteward.atomicfile import atomic_write_text
from opensteward.config import ConfigError, parse_jsonc, resolve_secret
from opensteward.settings import validate_engine

SECRETS_DIRNAME = "secrets"
SECRET_FILE_MODE = 0o600


class ConfigWriteError(RuntimeError):
    """写回被拒：内容不合法，或磁盘不可写。磁盘上原文件保持不动。"""


def read_raw(path: Path) -> dict[str, Any]:
    """读原始配置，带注释与尾逗号也能读；不存在时返回空 dict。"""
    if not path.is_file():
        return {}
    try:
        parsed = parse_jsonc(path.read_text(encoding="utf-8"))
    except (OSError, ConfigError) as exc:
        raise ConfigWriteError(f"无法读取配置 {path}: {exc}") from exc
    return parsed if isinstance(parsed, dict) else {}


def _set_path(target: dict[str, Any], dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    node = target
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


def merged(raw: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    """把 `{点路径: 值}` 合并进原始配置，不删任何既有键。"""
    body: dict[str, Any] = json.loads(json.dumps(raw))
    for dotted, value in patch.items():
        _set_path(body, dotted, value)
    return body


def write_patch(path: Path, patch: Mapping[str, Any]) -> dict[str, Any]:
    """合并、校验、原子写回。校验失败时**不动磁盘**。"""
    body = merged(read_raw(path), patch)
    try:
        validate_engine(body)
    except Exception as exc:
        raise ConfigWriteError(f"配置不合法，未写入: {exc}") from exc

    text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    try:
        atomic_write_text(path, text)
    except OSError as exc:
        raise ConfigWriteError(f"无法写入配置 {path}: {exc.strerror or exc}") from exc
    return body


def secret_path(data_root: Path, name: str) -> Path:
    return Path(data_root) / SECRETS_DIRNAME / name


def write_secret(data_root: Path, name: str, value: str) -> str:
    """把密钥写进独立文件并返回可写进配置的引用。

    一个密钥一个文件：共用一份 JSON 的话，任一密钥的写回都要重写全部，
    中途失败就把别人的密钥一起带走了。
    """
    cleaned = value.strip()
    if not cleaned:
        raise ConfigWriteError("密钥为空")
    # 名字来自 connector.yaml 的配置路径与连接器 id，两者都可能被用户目录里的
    # 自定义连接器影响。不拦就成了"用一份 yaml 往数据根外写文件"。
    # 花括号也要拒：名字里带 `}` 会让 `{file:...}` 匹配不上，`resolve_secret` 于是
    # 把**引用串本身**当密钥返回——文件写成了、界面说已配置、引擎拿到一串引用。
    if (
        not name
        or "/" in name
        or "\\" in name
        or "{" in name
        or "}" in name
        or ".." in name
        or name.startswith(".")
    ):
        raise ConfigWriteError(f"密钥名不合法：{name!r}")
    target = secret_path(data_root, name)
    try:
        atomic_write_text(target, cleaned + "\n", mode=SECRET_FILE_MODE)
    except OSError as exc:
        raise ConfigWriteError(f"无法写入密钥 {target}: {exc.strerror or exc}") from exc
    return f"{{file:{target}}}"


def secret_is_set(reference: Any) -> bool:
    """按引用解出来判定，不看那串 `{file:...}` 是否非空。

    引用永远非空；只有解出来的内容为空或解不出来，才叫"没配"。
    """
    if not isinstance(reference, str) or not reference.strip():
        return False
    try:
        return bool(resolve_secret(reference).strip())
    except ConfigError:
        return False

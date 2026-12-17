"""把磁盘上的配置整理成 `probe` 需要的扁平快照。

为什么要单独一层：`connector_search` 判定可用性时手里只有一个扁平 dict，
而真实配置是嵌套 JSON，密钥还是 `{file:...}` 引用。若把"是否已配置"简化成
"那串引用非空"，`{file:}` 永远非空 → 永远判可用，用户删了密钥文件也看不出来。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from opensteward.config import ConfigError, resolve_secret


def declared_paths(specs: Iterable[Any]) -> list[str]:
    """所有连接器声明过的配置路径，去重后保持声明顺序。"""
    seen: dict[str, None] = {}
    for spec in specs:
        for path in getattr(spec, "required_config", []) or []:
            seen.setdefault(path, None)
        for field in getattr(spec, "config_fields", []) or []:
            seen.setdefault(field.path, None)
    return list(seen)


def _lookup(raw: Mapping[str, Any], path: str) -> Any:
    node: Any = raw
    for part in path.split("."):
        if not isinstance(node, Mapping):
            return None
        node = node.get(part)
    return node


def _resolved(value: Any) -> Any:
    """引用解析失败等于"没配"：目标权限不足、文件被删，用户看到的是不可用而不是 500。"""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if "{env:" in text or "{file:" in text:
        try:
            return resolve_secret(text)
        except ConfigError:
            return ""
    return value


def flat_config(raw: Mapping[str, Any], paths: Iterable[str]) -> dict[str, Any]:
    """按声明路径从原始配置里取值，并把密钥引用解析成真实内容。"""
    return {path: _resolved(_lookup(raw, path)) for path in paths}

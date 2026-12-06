"""连接器登记与实时可用性判定。

连接器形态沿用"一个 CLI + 一份操作说明"：模型读说明，经 `bash` 调用。这里只负责
**登记**与**判定**，不实现具体调用（那是各自连接器的事）。

可用性每次调用都重新判定：它是**环境**属性，装了 CLI 之后不该重启服务才能用。
判定要能说出"缺哪个"——只回布尔的话，模型只能看到"不可用"而没法行动。
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

VALID_STATUSES = ("active", "planned")

CONNECTOR_YAML = "connector.yaml"
CONNECTOR_DOC = "CONNECTOR.md"


@dataclass(frozen=True)
class ConnectorProblem:
    dir: str
    reason: str


@dataclass(frozen=True)
class ConnectorSpec:
    id: str
    title: str
    description: str
    status: str
    bins: list[str] = field(default_factory=list)
    env: list[str] = field(default_factory=list)
    required_config: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    cli: str = ""
    """模型应调用的命令前缀；空串表示没有可调用入口（如 planned 的连接器）。"""

    doc_path: str = ""
    source: str = "bundled"


def load_connectors(
    *,
    bundled_root: Path | None,
    user_root: Path | None,
) -> tuple[list[ConnectorSpec], list[ConnectorProblem]]:
    """读取包内与用户目录的登记；用户目录覆盖包内同名 id。"""
    specs: dict[str, ConnectorSpec] = {}
    problems: list[ConnectorProblem] = []

    for root, source in ((bundled_root, "bundled"), (user_root, "user")):
        if root is None:
            continue
        root_path = Path(root)
        if not root_path.is_dir():
            continue
        for child in sorted(p for p in root_path.iterdir() if p.is_dir()):
            if not _is_connector_dir(child):
                continue
            spec, problem = _read_one(child, source)
            if problem is not None:
                problems.append(problem)
                continue
            assert spec is not None
            specs[spec.id] = spec

    return sorted(specs.values(), key=lambda s: s.id), problems


def _is_connector_dir(directory: Path) -> bool:
    """目录名以 `.` 或 `__` 开头的是缓存/元数据目录，不是连接器。"""
    name = directory.name
    return not (name.startswith(".") or name.startswith("__"))


def _read_one(directory: Path, source: str) -> tuple[ConnectorSpec | None, ConnectorProblem | None]:
    yaml_path = directory / CONNECTOR_YAML
    doc_path = directory / CONNECTOR_DOC
    if not yaml_path.is_file():
        return None, ConnectorProblem(dir=directory.name, reason="missing-yaml")
    if not doc_path.is_file():
        return None, ConnectorProblem(dir=directory.name, reason="missing-doc")

    try:
        loaded = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError):
        return None, ConnectorProblem(dir=directory.name, reason="invalid-yaml")
    if not isinstance(loaded, dict):
        return None, ConnectorProblem(dir=directory.name, reason="invalid-yaml")

    identifier = str(loaded.get("id") or "").strip()
    if not identifier:
        return None, ConnectorProblem(dir=directory.name, reason="missing-id")
    if identifier != directory.name:
        return None, ConnectorProblem(
            dir=directory.name, reason=f"id-mismatch:{identifier}!={directory.name}"
        )

    status = str(loaded.get("status") or "").strip()
    if status not in VALID_STATUSES:
        detail = status or "(缺失)"
        return None, ConnectorProblem(dir=directory.name, reason=f"invalid-status:{detail}")

    cli_raw = loaded.get("cli")
    if cli_raw is None:
        cli = ""
    elif isinstance(cli_raw, str):
        cli = cli_raw.strip()
    else:
        # 数字/列表被 str() 一转就成了模型会照着敲的命令，宁可拒绝这条登记。
        return None, ConnectorProblem(
            dir=directory.name, reason=f"invalid-cli:{type(cli_raw).__name__}"
        )

    return (
        ConnectorSpec(
            id=identifier,
            title=str(loaded.get("title") or identifier),
            description=str(loaded.get("description") or ""),
            status=status,
            bins=[str(b) for b in (loaded.get("bins") or [])],
            env=[str(e) for e in (loaded.get("env") or [])],
            required_config=[str(c) for c in (loaded.get("required_config") or [])],
            capabilities=[str(c) for c in (loaded.get("capabilities") or [])],
            cli=cli,
            doc_path=str(doc_path),
            source=source,
        ),
        None,
    )


def probe(
    spec: ConnectorSpec,
    config: Mapping[str, Any] | None = None,
) -> tuple[bool, str | None]:
    """本次调用时刻的可用性与原因。

    ``config`` 是产品配置的扁平快照（点路径 -> 值），给"没有独立 CLI、靠产品通道
    工作"的连接器用——飞书就是这样：它的可用性取决于有没有配 appId，而不是有没有装
    某个二进制。缺了就是不可用，不能假装可用。
    """
    if spec.status != "active":
        return False, f"status:{spec.status}"

    for binary in spec.bins:
        if not _bin_available(binary):
            return False, f"missing-bin:{binary}"

    for name in spec.env:
        if not (os.environ.get(name) or "").strip():
            return False, f"missing-env:{name}"

    for path in spec.required_config:
        value = (config or {}).get(path)
        if not (str(value).strip() if value is not None else ""):
            return False, f"missing-config:{path}"

    return True, None


def _bin_available(binary: str) -> bool:
    """绝对路径按"该文件可执行"判定；裸名按 PATH 查找。"""
    if os.path.isabs(binary) or os.sep in binary:
        return os.access(binary, os.X_OK)
    return shutil.which(binary) is not None


def describe(spec: ConnectorSpec, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    available, reason = probe(spec, config)
    return {
        "id": spec.id,
        "title": spec.title,
        "description": spec.description,
        "status": spec.status,
        "source": spec.source,
        "available": available,
        "unavailable_reason": reason,
        "doc_path": spec.doc_path,
        "capabilities": spec.capabilities,
        "cli": spec.cli,
    }

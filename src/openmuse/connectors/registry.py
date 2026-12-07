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

#: 超出集合的 kind 必须被拒绝——当文本框兜底会让界面看起来能配、语义是假的。
VALID_CONFIG_KINDS = ("text", "secret", "bool")

CONNECTOR_YAML = "connector.yaml"
CONNECTOR_DOC = "CONNECTOR.md"


@dataclass(frozen=True)
class ConnectorProblem:
    dir: str
    reason: str


@dataclass(frozen=True)
class Capability:
    """一条能力及它额外需要的配置项：飞书能主动发（凭据够）不等于能收（开关要开）。"""

    name: str
    requires: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ConfigField:
    """`connector.yaml` 的 `config:` 段一项；界面据此渲染表单，不为每个连接器写死字段。"""

    path: str
    kind: str = "text"
    label: str = ""
    help: str = ""


@dataclass(frozen=True)
class ConnectorSpec:
    id: str
    title: str
    description: str
    status: str
    bins: list[str] = field(default_factory=list)
    env: list[str] = field(default_factory=list)
    required_config: list[str] = field(default_factory=list)
    capabilities: list[Capability] = field(default_factory=list)
    cli: str = ""
    """模型应调用的命令前缀；空串表示没有可调用入口（如 planned 的连接器）。"""

    doc_path: str = ""
    source: str = "bundled"
    config_fields: list[ConfigField] = field(default_factory=list)

    def __post_init__(self) -> None:
        # 允许直接传字符串：多数能力没有额外依赖，强制套对象是噪音。
        normalized = [
            Capability(name=c) if isinstance(c, str) else c for c in self.capabilities
        ]
        object.__setattr__(self, "capabilities", normalized)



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

    capabilities, cap_problem = _parse_capabilities(loaded.get("capabilities"))
    if cap_problem is not None:
        return None, ConnectorProblem(dir=directory.name, reason=cap_problem)

    config_fields, cfg_problem = _parse_config(loaded.get("config"))
    if cfg_problem is not None:
        return None, ConnectorProblem(dir=directory.name, reason=cfg_problem)

    return (
        ConnectorSpec(
            id=identifier,
            title=str(loaded.get("title") or identifier),
            description=str(loaded.get("description") or ""),
            status=status,
            bins=[str(b) for b in (loaded.get("bins") or [])],
            env=[str(e) for e in (loaded.get("env") or [])],
            required_config=[str(c) for c in (loaded.get("required_config") or [])],
            capabilities=capabilities,
            cli=cli,
            doc_path=str(doc_path),
            source=source,
            config_fields=config_fields,
        ),
        None,
    )


def _parse_capabilities(raw: object) -> tuple[list[Capability], str | None]:
    """能力项可以是纯字符串，也可以是 `{name, requires}`。

    宽松解析的诱惑是"读不懂就跳过"，但那样模型会看到一份悄悄少了几条的能力清单，
    据此判断"这个连接器做不了"——错误信息比缺失更糟。
    """
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], f"capability-not-a-list:{type(raw).__name__}"

    parsed: list[Capability] = []
    for index, item in enumerate(raw):
        if isinstance(item, str):
            if not item.strip():
                return [], f"capability-empty:{index}"
            parsed.append(Capability(name=item.strip()))
            continue
        if not isinstance(item, dict):
            return [], f"capability-invalid:{index}"
        name = str(item.get("name") or "").strip()
        if not name:
            return [], f"capability-missing-name:{index}"
        requires_raw = item.get("requires") or []
        if not isinstance(requires_raw, list):
            return [], f"capability-invalid-requires:{index}"
        parsed.append(Capability(name=name, requires=[str(r) for r in requires_raw]))
    return parsed, None


def _parse_config(raw: object) -> tuple[list[ConfigField], str | None]:
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], f"config-not-a-list:{type(raw).__name__}"

    parsed: list[ConfigField] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            return [], f"config-invalid:{index}"
        path = str(item.get("path") or "").strip()
        if not path:
            return [], f"config-missing-path:{index}"
        kind = str(item.get("kind") or "text").strip()
        if kind not in VALID_CONFIG_KINDS:
            return [], f"config-kind:{path}={kind}"
        parsed.append(
            ConfigField(
                path=path,
                kind=kind,
                label=str(item.get("label") or path).strip(),
                help=str(item.get("help") or "").strip(),
            )
        )
    return parsed, None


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
        if not _is_configured(config, path):
            return False, f"missing-config:{path}"

    return True, None


def _is_configured(config: Mapping[str, Any] | None, path: str) -> bool:
    """空字符串与纯空白都算"没填"——界面清空一个字段后不能仍然显示可用。"""
    value = (config or {}).get(path)
    return bool(str(value).strip()) if value is not None else False


def _bin_available(binary: str) -> bool:
    """绝对路径按"该文件可执行"判定；裸名按 PATH 查找。"""
    if os.path.isabs(binary) or os.sep in binary:
        return os.access(binary, os.X_OK)
    return shutil.which(binary) is not None


def _describe_capability(
    capability: Capability,
    *,
    connector_available: bool,
    connector_reason: str | None,
    config: Mapping[str, Any] | None,
) -> dict[str, Any]:
    # 连接器整体不可用时，能力的原因直接沿用根因：让它自己算会算出"缺某个开关"，
    # 而真正的问题是连凭据都没有。
    if not connector_available:
        return {"name": capability.name, "available": False, "reason": connector_reason}
    for path in capability.requires:
        if not _is_configured(config, path):
            return {
                "name": capability.name,
                "available": False,
                "reason": f"missing-config:{path}",
            }
    return {"name": capability.name, "available": True, "reason": None}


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
        "capabilities": [
            _describe_capability(
                cap,
                connector_available=available,
                connector_reason=reason,
                config=config,
            )
            for cap in spec.capabilities
        ],
        "cli": spec.cli,
    }

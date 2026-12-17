"""设置接口：把 `connector.yaml` 声明的配置项变成能填的表单。

三个刻意的选择：

- **响应里逐条说明"能不能用、缺什么"，不回一句"保存成功"。** 保存成功但配置仍缺时，
  用户需要看到还缺哪一项，否则他以为已经接上了。
- **密钥只回 `is_set`，永不回显内容。** 掩码不是安全措施，不传才是。
- **每次请求重新读登记目录。** 用户往数据根放一个新连接器不该需要重启服务。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from opensteward.config_write import (
    ConfigWriteError,
    read_raw,
    secret_is_set,
    write_patch,
    write_secret,
)
from opensteward.connector_config import declared_paths, flat_config
from opensteward.connectors.registry import (
    ConfigField,
    ConnectorSpec,
    describe,
    load_connectors,
)
from zeyi.channels.web.auth import get_current_user

router = APIRouter(prefix="/api/settings", tags=["settings"])

_BUNDLED_CONNECTORS = Path(__file__).resolve().parents[1] / "connectors"


class FieldView(BaseModel):
    path: str
    kind: str
    label: str
    help: str
    value: Any = None
    is_set: bool = False


class CapabilityView(BaseModel):
    name: str
    available: bool
    reason: str | None = None


class ConnectorView(BaseModel):
    id: str
    title: str
    description: str
    status: str
    available: bool
    unavailable_reason: str | None = None
    capabilities: list[CapabilityView]
    cli: str = ""
    doc_path: str = ""
    fields: list[FieldView]


class SaveRequest(BaseModel):
    values: dict[str, Any]


def _raw_value(raw: dict[str, Any], dotted: str) -> Any:
    node: Any = raw
    for part in dotted.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def _specs(request: Request) -> list[ConnectorSpec]:
    specs, _problems = load_connectors(
        bundled_root=_BUNDLED_CONNECTORS,
        user_root=Path(request.app.state.data_root) / "connectors",
    )
    return specs


def _read_config(request: Request) -> dict[str, Any]:
    """配置文件被手改坏时要说出原因，而不是抛一个 500 空响应。"""
    try:
        return read_raw(Path(request.app.state.config_path))
    except ConfigWriteError as exc:
        raise HTTPException(status_code=500, detail=f"配置文件无法读取：{exc}") from exc


def _flat(request: Request, specs: list[ConnectorSpec]) -> dict[str, Any]:
    return flat_config(_read_config(request), declared_paths(specs))


def _fields(spec: ConnectorSpec, raw: dict[str, Any]) -> list[FieldView]:
    declared: list[ConfigField] = list(spec.config_fields)
    known = {f.path for f in declared}
    # required_config 里有、config: 段没声明的项也要能填，否则用户看得见"缺 appId"
    # 却没有任何输入框可填。
    for path in spec.required_config:
        if path not in known:
            declared.append(ConfigField(path=path, kind="text", label=path))

    views: list[FieldView] = []
    for field in declared:
        value = _raw_value(raw, field.path)
        if field.kind == "secret":
            views.append(
                FieldView(
                    path=field.path,
                    kind=field.kind,
                    label=field.label,
                    help=field.help,
                    value=None,
                    is_set=secret_is_set(value),
                )
            )
        else:
            views.append(
                FieldView(
                    path=field.path,
                    kind=field.kind,
                    label=field.label,
                    help=field.help,
                    value=value,
                    is_set=bool(value) if not isinstance(value, bool) else value,
                )
            )
    return views


def _view(
    spec: ConnectorSpec,
    *,
    raw: dict[str, Any],
    flat: dict[str, Any],
) -> ConnectorView:
    payload = describe(spec, flat)
    return ConnectorView(
        id=payload["id"],
        title=payload["title"],
        description=payload["description"],
        status=payload["status"],
        available=payload["available"],
        unavailable_reason=payload["unavailable_reason"],
        capabilities=[CapabilityView(**c) for c in payload["capabilities"]],
        cli=payload["cli"],
        doc_path=payload["doc_path"],
        fields=_fields(spec, raw),
    )


@router.get("/connectors", response_model=list[ConnectorView])
async def list_connectors(
    request: Request, user: str = Depends(get_current_user)
) -> list[ConnectorView]:
    specs = _specs(request)
    raw = _read_config(request)
    flat = flat_config(raw, declared_paths(specs))
    return [_view(spec, raw=raw, flat=flat) for spec in specs]


@router.post("/connectors/{connector_id}", response_model=ConnectorView)
async def save_connector(
    connector_id: str,
    body: SaveRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> ConnectorView:
    specs = _specs(request)
    spec = next((s for s in specs if s.id == connector_id), None)
    if spec is None:
        raise HTTPException(status_code=404, detail="连接器不存在")

    declared = {f.path: f for f in spec.config_fields}
    for path in spec.required_config:
        declared.setdefault(path, ConfigField(path=path, kind="text", label=path))

    data_root = Path(request.app.state.data_root)
    config_path = Path(request.app.state.config_path)

    patch: dict[str, Any] = {}
    for path, value in body.values.items():
        field = declared.get(path)
        if field is None:
            # 只让界面写这个连接器声明过的项：放开就是任意配置写入。
            raise HTTPException(status_code=400, detail=f"未声明的配置项: {path}")
        if field.kind == "secret":
            text = "" if value is None else str(value)
            if not text.strip():
                # 空提交等于"不改"，不是"清空密钥"——清空要另走删除接口，
                # 否则用户保存一次别的字段就把密钥抹了。
                continue
            try:
                patch[path] = write_secret(data_root, _secret_name(spec, field), text)
            except ConfigWriteError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            patch[path] = value

    if patch:
        try:
            write_patch(config_path, patch)
        except ConfigWriteError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    raw = _read_config(request)
    return _view(spec, raw=raw, flat=_flat(request, specs))


def _secret_name(spec: ConnectorSpec, field: ConfigField) -> str:
    """`channels.feishu.appSecret` → `feishu-appSecret`：一眼能看出属于谁。"""
    leaf = field.path.rsplit(".", 1)[-1]
    return f"{spec.id}-{leaf}"

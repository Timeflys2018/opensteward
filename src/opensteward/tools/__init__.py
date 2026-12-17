"""产品层工具注册入口。

按能力分组注册：每组是一个 ``(tools, deps) -> list[Tool]`` 函数，返回该组要加的
工具。分组而不是一堆平铺的 ``tools.register(...)``，是为了让"哪些工具属于哪个能力"
在代码里可见，也便于某一组整体启用或下线。

三条约束：
- **幂等**：同名工具已存在时跳过，不抛错。启动路径可能被重入（dev reload）。
- **失败即中止**：注册表本身会对非法工具（缺 ``tool_class``、名字带 ``__``）抛错，
  这里不吞异常——半个工具集对外服务比不启动更糟。
- **deps 可达**：工具常需要 store 这类只在工厂内部构造的对象，因此注册函数拿得到
  完整的 ``AgentRunnerDeps``。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from opensteward.tools.memory import MEMORY_TOOLS

CapabilityRegistrar = Callable[[Any, Any], list[Any]]


def _register_memory_tools(tools: Any, deps: Any) -> list[Any]:
    store = getattr(deps, "memory_store", None)
    if store is None:
        return []
    owner = getattr(deps, "owner", None)
    return [tool_cls(store, owner=owner) for tool_cls in MEMORY_TOOLS]


_CAPABILITY_REGISTRARS: list[CapabilityRegistrar] = [_register_memory_tools]


def register_product_tools(tools: Any, deps: Any, extra: list[Any] | None = None) -> None:
    """注册全部产品工具；``extra`` 是调用方按运行时状态构造的工具（连接器/技能检索）。"""
    for registrar in _CAPABILITY_REGISTRARS:
        for tool in registrar(tools, deps):
            _register_one(tools, tool)
    for tool in extra or []:
        _register_one(tools, tool)


def _register_one(tools: Any, tool: Any) -> None:
    if tool.name in tools:
        return
    tools.register(tool)

"""OpenSteward —— 面向中国用户的开源个人助理。

本包是产品层。引擎在 ``zeyi``（随合并带入，包名保持不变），
产品层只做引擎之上的装配：配置装载、注入面、人格、记忆工具、启动命令。
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    # 单一版本来源：pyproject.toml 的 [project].version。
    # 可编辑安装下同样可读到，因此不在这里再写一份字面量。
    __version__ = version("opensteward")
except PackageNotFoundError:  # 源码树里未安装时（例如直接跑测试）
    __version__ = "0.0.0"

__all__ = ["__version__"]

"""产品层组合根：注入面与两个启动命令。

``serve()`` 生产形态装载配置一次、传应用实例、不开自动重载；``dev()`` 开发形态用
零参数工厂 + 自动重载，因此会装载两次（同一来源，仅开发用）。
"""

from __future__ import annotations

import argparse
import logging
import sys

import uvicorn
from fastapi import FastAPI

from openmuse.config import require_model_key
from openmuse.persona import PERSONA
from openmuse.settings import load
from openmuse.tools import register_product_tools
from zeyi.app import AppExtensions
from zeyi.app import create_app as _create_engine_app
from zeyi.infra.settings import Settings


def build_extensions(settings: Settings) -> AppExtensions:
    require_model_key(settings)
    return AppExtensions(
        settings=settings,
        persona=PERSONA,
        tool_registrar=register_product_tools,
    )


def create_app_ext(extensions: AppExtensions) -> FastAPI:
    return _create_engine_app(extensions)


def create_app() -> FastAPI:
    return create_app_ext(build_extensions(load()))


def serve() -> None:
    settings = load()
    app = create_app_ext(build_extensions(settings))
    uvicorn.run(app, host=settings.server.host, port=settings.server.port, reload=False)


def dev() -> None:
    settings = load()
    uvicorn.run(
        "openmuse.app:create_app",
        factory=True,
        host=settings.server.host,
        port=settings.server.port,
        reload=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openmuse", description="OpenMuse 个人助理")
    parser.add_argument("--version", action="store_true", help="显示版本并退出")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="生产形态启动（默认）")
    sub.add_parser("dev", help="开发形态启动（自动重载）")
    args = parser.parse_args(argv)

    if args.version:
        from openmuse import __version__

        print(f"openmuse {__version__}")
        return 0

    logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
    if args.command == "dev":
        dev()
    else:
        serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())

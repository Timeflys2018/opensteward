"""产品层组合根：注入面与两个启动命令。

``serve()`` 生产形态装载配置一次、传应用实例、不开自动重载；``dev()`` 开发形态用
零参数工厂 + 自动重载，因此会装载两次（同一来源，仅开发用）。
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI

from openmuse.config import require_model_key
from openmuse.connectors.registry import load_connectors
from openmuse.persona import PERSONA
from openmuse.settings import load_with_skills
from openmuse.skills.mirror import MirrorResult, build_mirror
from openmuse.skills.provider import ProductSkillProvider
from openmuse.skills.report import REPORT_FILENAME, build_report, write_report
from openmuse.tools import register_product_tools
from openmuse.tools.connector_search import ConnectorSearchTool
from openmuse.tools.skill_search import SkillSearchTool
from zeyi.app import AppExtensions
from zeyi.app import create_app as _create_engine_app
from zeyi.infra.settings import Settings

_BUNDLED_CONNECTORS = Path(__file__).parent / "connectors"
_MIRROR_DIRNAME = "skills-mirror"


@dataclass
class SkillRuntime:
    """技能子系统的运行期状态；工具读它，而不是读启动时的快照。"""

    configured: bool = False
    source_error: str | None = None
    report_error: str | None = None
    toolset: list[str] = field(default_factory=list)


def build_extensions(
    settings: Settings,
    *,
    skills_dirs: list[Path] | None = None,
    runtime: SkillRuntime | None = None,
) -> AppExtensions:
    require_model_key(settings)
    state = runtime or SkillRuntime()
    provider, mirror = _build_skill_provider(settings, skills_dirs, state)
    return AppExtensions(
        settings=settings,
        persona=PERSONA,
        skill_provider=provider,
        tool_registrar=_build_registrar(settings, provider, mirror, state),
    )


def _data_root(settings: Settings) -> Path:
    return Path(settings.data_root).expanduser()


def _build_skill_provider(
    settings: Settings,
    skills_dirs: list[Path] | None,
    runtime: SkillRuntime,
) -> tuple[ProductSkillProvider, MirrorResult | None]:
    dirs = [Path(d) for d in (skills_dirs or [])]
    if not dirs:
        return ProductSkillProvider(settings=settings, mirrored=[]), None

    runtime.configured = True
    root = _data_root(settings)
    mirror = build_mirror(
        sources=dirs,
        mirror_root=root / _MIRROR_DIRNAME,
        data_root=root,
    )
    runtime.source_error = mirror.source_error
    provider = ProductSkillProvider(
        settings=settings,
        mirrored=mirror.skills,
        report_writer=_report_writer(settings, dirs, runtime),
    )
    return provider, mirror


def _report_writer(
    settings: Settings,
    source_dirs: list[Path],
    runtime: SkillRuntime,
) -> Callable[[list[dict[str, Any]], str], None]:
    def write(rows: list[dict[str, Any]], workspace: str) -> None:
        report = build_report(
            workspace=workspace,
            source_dirs=[str(d) for d in source_dirs],
            toolset=runtime.toolset,
            rows=rows,
        )
        try:
            write_report(_data_root(settings) / REPORT_FILENAME, report)
            runtime.report_error = None
        except OSError as exc:
            runtime.report_error = type(exc).__name__
            raise

    return write


def _build_registrar(
    settings: Settings,
    provider: ProductSkillProvider,
    mirror: MirrorResult | None,
    runtime: SkillRuntime,
) -> Callable[[Any, Any], None]:
    specs, problems = load_connectors(
        bundled_root=_BUNDLED_CONNECTORS,
        user_root=_data_root(settings) / "connectors",
    )
    feishu = settings.channels.feishu
    connector_config = {
        "channels.feishu.appId": feishu.app_id,
        "channels.feishu.appSecret": feishu.app_secret,
    }

    def registrar(tools: object, deps: object) -> None:
        extra = [
            ConnectorSearchTool(specs, problems, connector_config),
            SkillSearchTool(provider, state=runtime),
        ]
        register_product_tools(tools, deps, extra=extra)
        # 必须在**全部注册之后**再绑定：否则此刻注册表里还没有 connector_search /
        # skill_search，67/67 技能的主流程都会命中"无"，索引直接空掉。
        runtime.toolset = sorted(tools.names())  # type: ignore[attr-defined]
        provider.bind_tools(tools)

    return registrar


def create_app_ext(extensions: AppExtensions) -> FastAPI:
    return _create_engine_app(extensions)


def create_app() -> FastAPI:
    settings, skills = load_with_skills()
    return create_app_ext(build_extensions(settings, skills_dirs=skills.dirs))


def serve() -> None:
    settings, skills = load_with_skills()
    app = create_app_ext(build_extensions(settings, skills_dirs=skills.dirs))
    uvicorn.run(app, host=settings.server.host, port=settings.server.port, reload=False)


def dev() -> None:
    settings, _skills = load_with_skills()
    uvicorn.run(
        "openmuse.app:create_app",
        factory=True,
        host=settings.server.host,
        port=settings.server.port,
        reload=True,
    )


def build_parser() -> argparse.ArgumentParser:
    """顶层命令面。抽出来是为了让"声明了哪个子命令"可被断言，而不是靠人读 help。"""
    parser = argparse.ArgumentParser(prog="openmuse", description="OpenMuse 个人助理")
    parser.add_argument("--version", action="store_true", help="显示版本并退出")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="生产形态启动（默认）")
    sub.add_parser("dev", help="开发形态启动（自动重载）")
    sub.add_parser(
        "feishu",
        help="主动使用飞书：probe / send / read（openmuse feishu --help 看详情）",
        add_help=False,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)

    # `feishu` 子命令自己带一套参数解析，先截下来再把剩余参数交给它——
    # 混进同一个 parser 会让 `openmuse feishu send --to …` 被当成未知参数拒绝。
    if raw[:1] == ["feishu"]:
        from openmuse.connectors.feishu.cli import run as run_feishu
        from openmuse.settings import load

        settings = load()
        return run_feishu(raw[1:], settings=settings.channels.feishu)

    parser = build_parser()
    args = parser.parse_args(raw)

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

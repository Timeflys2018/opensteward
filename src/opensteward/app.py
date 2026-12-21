"""产品层组合根：注入面与两个启动命令。

``serve()`` 生产形态装载配置一次、传应用实例、不开自动重载；``dev()`` 开发形态用
零参数工厂 + 自动重载，因此会装载两次（同一来源，仅开发用）。
"""

from __future__ import annotations

import argparse
import atexit
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI

from opensteward.browser.ops import BrowserOps
from opensteward.browser.session import BrowserSession
from opensteward.config import require_model_key
from opensteward.config_write import ConfigWriteError, read_raw
from opensteward.connector_config import declared_paths, flat_config
from opensteward.connectors.registry import load_connectors
from opensteward.memory.extractor import FactExtractor
from opensteward.memory.loop import ProactiveLoop
from opensteward.memory.proactive import ProactiveExtractor
from opensteward.persona import PERSONA
from opensteward.scheduling.notify import NotificationService, WebNotifier
from opensteward.scheduling.runner import JobRunner
from opensteward.scheduling.scheduler import Scheduler
from opensteward.scheduling.store import SchedulingStore
from opensteward.settings import SkillsExport, active_config_path, load_with_skills
from opensteward.skills.mirror import MirrorResult, build_mirror
from opensteward.skills.provider import ProductSkillProvider
from opensteward.skills.report import REPORT_FILENAME, build_report, write_report
from opensteward.status import audit_sink
from opensteward.status.store import StatusStore
from opensteward.tools import register_product_tools
from opensteward.tools.browser import build_browser_tools
from opensteward.tools.connector_search import ConnectorSearchTool
from opensteward.tools.cron import build_cron_tools
from opensteward.tools.skill_search import SkillSearchTool
from zeyi.app import AppExtensions
from zeyi.app import create_app as _create_engine_app
from zeyi.infra.settings import Settings

_BUNDLED_CONNECTORS = Path(__file__).parent / "connectors"
_MIRROR_DIRNAME = "skills-mirror"
_DB_FILENAME = "opensteward.db"


@dataclass
class SkillRuntime:
    """技能子系统的运行期状态；工具读它，而不是读启动时的快照。"""

    configured: bool = False
    source_error: str | None = None
    report_error: str | None = None
    toolset: list[str] = field(default_factory=list)


@dataclass
class SchedulingRuntime:
    """定时子系统：存储、执行器、通知、调度循环。"""

    store: SchedulingStore
    runner: JobRunner | None = None
    scheduler: Scheduler | None = None


def build_extensions(
    settings: Settings,
    *,
    skills_dirs: list[Path] | None = None,
    runtime: SkillRuntime | None = None,
    browser_executable: str | None = None,
    proactive_enabled: bool = True,
    proactive_min_messages: int = 3,
    proactive_interval_seconds: int = 300,
    scheduling: SchedulingRuntime | None = None,
) -> AppExtensions:
    require_model_key(settings)
    state = runtime or SkillRuntime()
    provider, mirror = _build_skill_provider(settings, skills_dirs, state)
    # 外部可传入同一份 runtime：`_assemble` 要拿它的 store 去挂状态面板路由。
    scheduling = scheduling or _build_scheduling(settings)
    browser = _build_browser(settings, browser_executable)
    proactive = ProactiveRuntime(
        enabled=proactive_enabled,
        min_messages=proactive_min_messages,
        interval_seconds=proactive_interval_seconds,
    )
    return AppExtensions(
        settings=settings,
        persona=PERSONA,
        skill_provider=provider,
        tool_registrar=_build_registrar(settings, provider, mirror, state, scheduling, browser),
        on_startup=_start_scheduling(scheduling, proactive),
    )


def _build_browser(settings: Settings, executable: str | None) -> BrowserSession:
    session = BrowserSession(data_root=_data_root(settings), executable=executable)
    # atexit 是最后一道保险：产品正常退出时不留下一个孤儿 Chrome 占着端口。
    atexit.register(session.close_sync)
    return session


def _build_scheduling(settings: Settings) -> SchedulingRuntime:
    store = SchedulingStore(_data_root(settings) / _DB_FILENAME)
    store.init()
    return SchedulingRuntime(store=store)


@dataclass
class ProactiveRuntime:
    """主动记忆：开关、阈值与运行期对象。"""

    enabled: bool = True
    min_messages: int = 3
    interval_seconds: int = 300
    loop: ProactiveLoop | None = None


def _start_scheduling(
    scheduling: SchedulingRuntime, proactive: ProactiveRuntime
) -> Callable[[FastAPI], Any]:
    """引擎启动完成后接管：装配执行器与通知，再把循环交给 TaskManager。

    交给 TaskManager 的好处是关停语义自动正确——`task_manager.shutdown()` 会取消它。
    """

    async def startup(app: FastAPI) -> None:
        deps = app.state.runner_deps
        session_store = app.state.session_store
        web_deps = getattr(app.state, "web_deps", None)
        registry = getattr(web_deps, "connection_registry", None)
        notifier = WebNotifier(registry) if registry is not None else None

        runner = JobRunner(
            store=scheduling.store,
            engine=_AgentEngine(),
            deps=deps,
            workspace_root=Path(settings_workspace(app)),
            gated_tools=["bash", "write", "edit"],
        )
        notifications = NotificationService(
            store=scheduling.store, session_store=session_store, notifier=notifier
        )
        scheduler = Scheduler(
            store=scheduling.store,
            runner=runner,
            notifications=notifications,
            lock_manager=getattr(deps, "lock_manager", None),
        )
        scheduling.runner = runner
        scheduling.scheduler = scheduler

        app.state.cron_runner = runner
        app.state.cron_scheduler = scheduler
        app.state.cron_store = scheduling.store

        app.state.task_manager.spawn(
            "cron-scheduler", scheduler.run_forever(), category="generic"
        )

        if proactive.enabled and getattr(app.state, "memory_store", None) is not None:
            extractor = FactExtractor(
                llm=deps.llm,
                memory_store=app.state.memory_store,
                owner=deps.owner,
            )
            one_pass = ProactiveExtractor(
                store=scheduling.store,
                sessions=session_store,
                extractor=extractor,
                enabled=proactive.enabled,
                min_messages=proactive.min_messages,
            )
            loop = ProactiveLoop(
                store=scheduling.store,
                sessions=session_store,
                extractor=one_pass,
                owner=deps.owner,
                enabled=proactive.enabled,
                interval_s=float(proactive.interval_seconds),
            )
            proactive.loop = loop
            app.state.proactive_loop = loop
            app.state.task_manager.spawn(
                "proactive-memory", loop.run_forever(), category="generic"
            )
            logging.getLogger(__name__).info(
                "主动记忆已启动（阈值 %d 条用户消息）", proactive.min_messages
            )
        else:
            logging.getLogger(__name__).info("主动记忆未启用")
        logging.getLogger(__name__).info(
            "定时任务调度已启动（库：%s）", scheduling.store.path
        )

    return startup


def settings_workspace(app: FastAPI) -> str:
    return str(getattr(app.state, "workspace_base", Path.home() / ".opensteward" / "workspace"))


class _AgentEngine:
    """把引擎的 `run_agent` 包成执行器认识的形状。"""

    async def run(self, request: Any, deps: Any, *, tool_workspace_path: Any) -> Any:
        from zeyi.core.agent.runner import run_agent

        return await run_agent(request, deps, tool_workspace_path=tool_workspace_path)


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
    scheduling: SchedulingRuntime,
    browser: BrowserSession,
) -> Callable[[Any, Any], None]:
    specs, problems = load_connectors(
        bundled_root=_BUNDLED_CONNECTORS,
        user_root=_data_root(settings) / "connectors",
    )
    feishu = settings.channels.feishu
    startup_snapshot: dict[str, Any] = {
        "channels.feishu.appId": feishu.app_id,
        "channels.feishu.appSecret": feishu.app_secret,
        "channels.feishu.enabled": feishu.enabled,
    }
    paths = declared_paths(specs)
    config_path = active_config_path()

    def current_connector_config() -> dict[str, Any]:
        # 实时读盘：设置界面保存后要立刻看到新结论。抱着启动快照就会出现
        # 界面说可用、模型调工具时仍报缺配置。配置文件是用户可编辑的边界，
        # 读到坏内容时退回启动快照，而不是让工具抛异常。
        try:
            return flat_config(read_raw(config_path), paths)
        except ConfigWriteError:
            return startup_snapshot

    def registrar(tools: object, deps: object) -> None:
        extra = [
            ConnectorSearchTool(specs, problems, current_connector_config),
            SkillSearchTool(provider, state=runtime),
            # 晚绑定：注册工具时执行器还没创建。
            # 晚绑定到 scheduler：它同时握着执行器与通知，`cron_run` 才会
            # 像调度器一样在需要审批时暂停任务并向用户发出请求。
            *build_cron_tools(
                scheduling.store, runner=lambda: scheduling.scheduler or scheduling.runner
            ),
            *build_browser_tools(BrowserOps(browser)),
        ]
        register_product_tools(tools, deps, extra=extra)
        # 必须在**全部注册之后**再绑定：否则此刻注册表里还没有 connector_search /
        # skill_search，67/67 技能的主流程都会命中"无"，索引直接空掉。
        runtime.toolset = sorted(tools.names())  # type: ignore[attr-defined]
        provider.bind_tools(tools)

    return registrar


def _assemble(
    settings: Settings,
    skills: SkillsExport,
    scheduling: SchedulingRuntime,
    *,
    status_store: StatusStore | None = None,
) -> FastAPI:
    """建引擎 app，再把产品层路由挂上去。

    **挂载顺序是有讲究的**：引擎在 `create_app` 的最后一步 `mount("/")` 把 SPA 兜底
    挂在根上，Starlette 按注册顺序匹配、`Mount("/")` 吃一切前缀。所以拿到 app 之后
    直接 `include_router` 会**被那个挂载遮蔽**——`GET /api/status/jobs` 返回
    `index.html` 加 200，前端 `res.json()` 直接抛错。

    这里先 include，再把 SPA 挂载原地挪到路由表末尾。用切片赋值而不是 pop/append，
    是为了保住 `routes` 这个 list 对象的同一性。
    """
    app = _create_engine_app(
        build_extensions(
            settings,
            skills_dirs=skills.dirs,
            browser_executable=skills.browser_executable,
            proactive_enabled=skills.proactive_enabled,
            proactive_min_messages=skills.proactive_min_messages,
            proactive_interval_seconds=skills.proactive_interval_seconds,
            scheduling=scheduling,
        )
    )

    store = status_store or StatusStore(_data_root(settings) / _DB_FILENAME)
    store.init()
    app.state.status_store = store
    app.state.scheduling_store = scheduling.store
    # 设置接口写回时要认同一个文件、把密钥落到同一个数据根。
    app.state.data_root = _data_root(settings)
    app.state.config_path = active_config_path()
    # 全文索引放产品库（与调度/状态同库），消息只从引擎会话库里读。
    app.state.search_db = _data_root(settings) / _DB_FILENAME
    app.state.sessions_db = _data_root(settings) / "sessions" / "sessions.db"
    from opensteward.search.index import SearchIndex

    SearchIndex(app.state.search_db).init()
    audit_sink.install(store)

    if settings.channels.web.enabled:
        from opensteward.auth_routes import router as setup_router
        from opensteward.status.library_routes import router as library_router
        from opensteward.status.routes import router as status_router
        from opensteward.status.search_routes import router as search_router
        from opensteward.status.settings_routes import router as settings_router

        app.include_router(setup_router)
        app.include_router(status_router)
        app.include_router(settings_router)
        app.include_router(library_router)
        app.include_router(search_router)
        _unshadow_spa(app)

    return app


def _unshadow_spa(app: FastAPI) -> None:
    """把名为 `spa` 的挂载挪到路由表末尾。

    SPA 挂载 0 个是合法情况（未构建前端的检出），1 个是常态，多于 1 个说明装配出错。
    """
    spa = [r for r in app.router.routes if getattr(r, "name", None) == "spa"]
    if not spa:
        return
    if len(spa) > 1:  # pragma: no cover - 装配错误
        raise RuntimeError(f"SPA 挂载出现 {len(spa)} 个，路由顺序无法确定")
    others = [r for r in app.router.routes if getattr(r, "name", None) != "spa"]
    app.router.routes[:] = [*others, spa[0]]


def create_app_ext(extensions: AppExtensions) -> FastAPI:
    return _create_engine_app(extensions)


def create_app() -> FastAPI:
    settings, skills = load_with_skills()
    return _assemble(settings, skills, _build_scheduling(settings))


def serve() -> None:
    settings, skills = load_with_skills()
    app = _assemble(settings, skills, _build_scheduling(settings))
    uvicorn.run(app, host=settings.server.host, port=settings.server.port, reload=False)


def dev() -> None:
    settings, _skills = load_with_skills()
    uvicorn.run(
        "opensteward.app:create_app",
        factory=True,
        host=settings.server.host,
        port=settings.server.port,
        reload=True,
    )


def build_parser() -> argparse.ArgumentParser:
    """顶层命令面。抽出来是为了让"声明了哪个子命令"可被断言，而不是靠人读 help。"""
    parser = argparse.ArgumentParser(prog="opensteward", description="OpenSteward 个人助理")
    parser.add_argument("--version", action="store_true", help="显示版本并退出")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="生产形态启动（默认）")
    sub.add_parser("dev", help="开发形态启动（自动重载）")
    sub.add_parser(
        "feishu",
        help="主动使用飞书：probe / send / read（opensteward feishu --help 看详情）",
        add_help=False,
    )
    sub.add_parser(
        "credentials",
        help="查看或设置登录账号：show / set --user NAME（opensteward credentials --help 看详情）",
        add_help=False,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)

    # `feishu` 子命令自己带一套参数解析，先截下来再把剩余参数交给它——
    # 混进同一个 parser 会让 `opensteward feishu send --to …` 被当成未知参数拒绝。
    if raw[:1] == ["feishu"]:
        from opensteward.connectors.feishu.cli import run as run_feishu
        from opensteward.settings import load_channels

        # 不用 `load()`：它会解析模型供应商密钥，没 export 就抛，把这个不需要模型的
        # 命令直接卡死。
        settings = load_channels()
        return run_feishu(raw[1:], settings=settings.channels.feishu)

    if raw[:1] == ["credentials"]:
        from opensteward.credentials_cli import run as run_credentials

        return run_credentials(raw[1:])

    parser = build_parser()
    args = parser.parse_args(raw)

    if args.version:
        from opensteward import __version__

        print(f"opensteward {__version__}")
        return 0

    logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
    if args.command == "dev":
        dev()
    else:
        serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())

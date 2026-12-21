"""`opensteward credentials show|set`：不用浏览器也能设置登录账号。

和 `connectors/feishu/cli.py` 同一形态：自己带参数解析，`app.main` 在顶层 argparse
之前把 `credentials` 截下来。`show` 只读、绝不打印口令；`set` 两次输入不一致或口令
不合规时不写文件。
"""

from __future__ import annotations

import argparse
import getpass
from collections.abc import Callable

from opensteward.credentials import (
    SOURCE_CHOSEN,
    SOURCE_ENV,
    SOURCE_GENERATED,
    CredentialsError,
    admin_summary,
    credentials_path,
    set_admin_credentials,
)
from opensteward.settings import active_config_path, load_channels
from zeyi.infra.settings import Settings

_SOURCE_TEXT = {
    SOURCE_GENERATED: "自动生成（尚未设置自己的密码）",
    SOURCE_CHOSEN: "用户设置",
    SOURCE_ENV: "环境变量 OPENSTEWARD_ADMIN_PASSWORD",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opensteward credentials", description="查看或设置网页登录账号"
    )
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("show", help="显示当前登录账号（不显示密码）")
    set_parser = sub.add_parser("set", help="设置登录用户名和密码")
    set_parser.add_argument(
        "--user",
        dest="username",
        default=None,
        help="用户名（默认沿用当前用户名）",
    )
    return parser


def run(
    argv: list[str],
    *,
    settings: Settings | None = None,
    prompt: Callable[[str], str] | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    resolved = settings if settings is not None else _load_settings()
    ask = prompt or getpass.getpass
    if args.action == "set":
        return _set(resolved, args.username, ask)
    return _show(resolved)


def _show(settings: Settings) -> int:
    summary = admin_summary(settings)
    print(f"凭据文件: {summary.path}")
    if not summary.initialized:
        print("管理员账号尚未初始化（首次启动或运行 `opensteward credentials set` 后生成）。")
        return 1
    print(f"管理员账号: {summary.username}")
    print(f"凭据来源: {_SOURCE_TEXT.get(summary.source or '', summary.source or '未知')}")
    return 0


def _set(settings: Settings, username: str | None, ask: Callable[[str], str]) -> int:
    summary = admin_summary(settings)
    target = username if username else (summary.username or "admin")
    password = ask("密码: ")
    confirm = ask("再次输入密码: ")
    if password != confirm:
        print("两次输入的密码不一致，未修改。")
        return 1
    try:
        creds = set_admin_credentials(settings, username=target, password=password)
    except CredentialsError as exc:
        print(f"未修改：{exc}")
        return 1
    print(f"已设置管理员账号：{creds.admin_user}")
    print(f"凭据文件：{credentials_path(settings)}（重启 opensteward 服务后生效）")
    return 0


def _load_settings() -> Settings:
    """只为了找数据根：不校验模型供应商密钥（还没配模型也该能改登录密码）。"""
    path = active_config_path()
    if path.is_file():
        return load_channels(path)
    return Settings()

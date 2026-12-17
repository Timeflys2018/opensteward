"""`opensteward feishu`：模型经 `bash` 主动发消息、读群消息、探测机器人身份。

三条设计约束：

- **缺凭据时不发请求**：命令行参数先解析完，凭据检查紧跟其后，不合格就连传输层都不构造。
  否则用户会看到一个网络错误，而真正的问题是"配置里没有 appId"。
- **默认输出人话**：`read` 默认一行一条。整段 JSON 会被模型直接抄给用户，
  要原文必须显式 `--json`。
- **副作用靠 `bash` 的审批层拦**：CLI 不再叠一层确认——两层确认会把用户训练成无条件点同意。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from opensteward.connectors.feishu.transport import FeishuError, FeishuTransport, LarkTransport
from zeyi.infra.settings import FeishuSettings

_CRED_HINT = (
    "飞书未配置：请在配置文件的 channels.feishu.appId 与 channels.feishu.appSecret 填入"
    "飞书开放平台的应用凭据（缺一不可）。飞书是唯一能在关掉网页后推送结果的通道，"
    "配好它才有离线通知。"
)

_TO_TYPE_HINT = (
    "群聊 ID 形如 oc_…，用户 ID 形如 ou_…；"
    "不确定就用 --to-type chat_id 并确认 ID 来自群设置。"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opensteward feishu",
        description="主动使用飞书：探测机器人身份、发送消息、读群最近消息。",
    )
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("probe", help="探测机器人身份，确认凭据与权限可用")

    send = sub.add_parser("send", help="发送消息（副作用：发出不可撤回）")
    send.add_argument("--to", required=True, help="接收方 ID；" + _TO_TYPE_HINT)
    send.add_argument(
        "--to-type",
        default="chat_id",
        choices=["chat_id", "open_id", "user_id", "email"],
        help="接收方 ID 的类型（默认 chat_id）",
    )
    send.add_argument("--text", help="消息正文")
    send.add_argument("--card-file", help="交互卡片 JSON 文件路径")

    read = sub.add_parser("read", help="读群最近消息")
    read.add_argument("--chat", required=True, help="群聊 ID（oc_…）")
    read.add_argument("--limit", type=int, default=20, help="读取条数（默认 20）")
    read.add_argument("--json", action="store_true", help="输出原始 JSON（含 message_id 等字段）")
    return parser


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def run(
    argv: Sequence[str],
    *,
    settings: FeishuSettings,
    transport_factory: Callable[[FeishuSettings], FeishuTransport] = LarkTransport,
) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv))
    except SystemExit as exc:  # argparse 的用法错误已经打到 stderr
        return int(exc.code or 2)

    if not args.cmd:
        parser.print_help(sys.stderr)
        return 2

    if not (settings.app_id and settings.app_secret):
        return _fail(_CRED_HINT)

    if args.cmd == "send" and bool(args.text) == bool(args.card_file):
        return _fail("用法错误：--text 与 --card-file 只能给一个（两者互斥，且必须给一个）")

    transport = transport_factory(settings)
    try:
        return _dispatch(args, transport)
    except FeishuError as exc:
        # 保留飞书原始 code/msg：权限不足与网络故障的处置完全不同。
        print(f"飞书接口返回失败：{exc}", file=sys.stderr)
        return 1
    except (OSError, json.JSONDecodeError) as exc:
        print(f"本地错误：{exc}", file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace, transport: FeishuTransport) -> int:
    if args.cmd == "probe":
        identity = asyncio.run(transport.probe_bot_identity())
        print(f"机器人身份：{identity or '(飞书未返回 open_id)'}")
        return 0

    if args.cmd == "send":
        if args.card_file:
            card_json = Path(args.card_file).read_text(encoding="utf-8")
            message_id = asyncio.run(
                transport.send_card(args.to, args.to_type, card_json)
            )
        else:
            message_id = asyncio.run(transport.send_text(args.to, args.to_type, args.text))
        print(f"已发送（message_id={message_id}）")
        return 0

    messages: list[dict[str, Any]] = asyncio.run(
        transport.recent_messages(args.chat, args.limit)
    )
    if args.json:
        print(json.dumps(messages, ensure_ascii=False, indent=2))
        return 0
    if not messages:
        print("（该群最近没有消息）")
        return 0
    for item in messages:
        sender = item.get("sender") or "?"
        text = (item.get("text") or "").replace("\n", " ")
        print(f"- {sender}：{text}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    from opensteward.settings import load

    settings = load()
    return run(
        sys.argv[2:] if argv is None else argv,
        settings=settings.channels.feishu,
    )

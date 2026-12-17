"""连接器的"声明"必须与"能调的"一致。

真机发现：`mico` 的 `CONNECTOR.md` 只写了 6 个子命令，实际有 20 个——漏掉的恰好是
"任务与工作项""自动巡览"这类技能真正要用的。文档是模型唯一的说明书，漏写等于能力不存在。

这三条断言把"文档漏写"和"声明了不存在的命令"都变成交付失败，而不是等人去读一遍。
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from opensteward.connectors.registry import load_connectors

CONNECTORS_ROOT = Path(__file__).resolve().parents[2] / "src" / "opensteward" / "connectors"


def _specs():
    specs, problems = load_connectors(bundled_root=CONNECTORS_ROOT, user_root=None)
    assert not problems, f"登记有问题：{[(p.dir, p.reason) for p in problems]}"
    return {s.id: s for s in specs}


def test_every_cli_prefix_resolves_in_process() -> None:
    """`cli` 声明的前缀必须真能调到，否则模型会拿到一个必然失败的命令。"""
    from opensteward.app import build_parser

    known = set(build_parser()._subparsers._group_actions[0].choices)  # type: ignore[attr-defined]
    for spec in _specs().values():
        if not spec.cli:
            continue
        first = spec.cli.split()[0]
        if first == "opensteward":
            sub = spec.cli.split()[1]
            assert sub in known, f"{spec.id} 声明了 opensteward {sub}，但入口里没有这个子命令"
        else:
            assert shutil.which(first) is not None or first in {
                "mico"
            }, f"{spec.id} 声明的命令 {first} 在本机不存在"


def test_mico_doc_lists_every_real_subcommand() -> None:
    """文档列出的必须是真子命令；反过来，真子命令也必须在文档里出现。"""
    if shutil.which("mico") is None:
        pytest.skip("本机没有 mico")

    help_text = subprocess.run(
        ["mico", "--help"], capture_output=True, text=True, timeout=60
    ).stdout
    # `mico --help` 的形状：左列是 `name:`，缩进 2 空格
    real = set(re.findall(r"^\s{2}([a-z][a-z-]*):", help_text, re.M))

    doc = (CONNECTORS_ROOT / "mico" / "CONNECTOR.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^mico ([a-z][a-z-]*)", doc, re.M))

    assert real, "没从 mico --help 里解析出子命令，说明帮助格式变了"
    assert real - documented == set(), f"文档漏了这些真实子命令：{sorted(real - documented)}"
    assert documented - real == set(), f"文档写了不存在的子命令：{sorted(documented - real)}"


def test_planned_connector_documents_its_absence() -> None:
    specs = _specs()
    gmail = specs["gmail"]

    assert gmail.status == "planned"
    assert gmail.cli == ""
    doc = (CONNECTORS_ROOT / "gmail" / "CONNECTOR.md").read_text(encoding="utf-8")
    assert "未实现" in doc, "planned 连接器的文档必须明说没实现"

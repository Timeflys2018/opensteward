"""分级报告的写出口径。

报告是"哪些技能能用"的唯一可查证据，因此两条性质必须锁住：**跨进程逐字节可复现**
（否则同一台机器两次跑出两份不同报告），以及**每条技能一行、重名也有地方查**。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from opensteward.skills.report import build_report, write_report

REPO_ROOT = Path(__file__).resolve().parents[2]


def _row(name: str, dir_name: str, level: str, **kwargs: object) -> dict:
    base = {
        "dir": dir_name,
        "name": name,
        "source": f"mirror:{dir_name}",
        "level": level,
        "in_prompt": True,
        "collapsed_into": None,
        "reasons": [],
        "missing_assets": [],
        "anchors": [],
        "required_bins": [],
        "approximations": [],
        "mapped_tools": {},
        "notes": [],
    }
    base.update(kwargs)
    return base


class TestShape:
    def test_rows_keep_one_line_per_directory(self) -> None:
        report = build_report(
            workspace="/w",
            source_dirs=["/export"],
            toolset=["read", "bash"],
            rows=[
                _row("same", "a-dir", "direct"),
                _row("same", "b-dir", "unavailable", collapsed_into="same"),
            ],
        )

        assert [r["dir"] for r in report["skills"]] == ["a-dir", "b-dir"]
        assert report["skills"][1]["collapsed_into"] == "same"

    def test_level_can_express_failure_states(self) -> None:
        report = build_report(
            workspace="/w",
            source_dirs=[],
            toolset=[],
            rows=[
                _row("m", "m-dir", "metadata-missing"),
                _row("p", "p-dir", "parse-error"),
            ],
        )

        assert {r["level"] for r in report["skills"]} == {"metadata-missing", "parse-error"}

    def test_workspace_is_recorded(self) -> None:
        """两个用户交替请求时，报告必须说清它对应哪个 workspace。"""
        report = build_report(workspace="/ws/a", source_dirs=[], toolset=[], rows=[])

        assert report["workspace"] == "/ws/a"

    def test_report_error_is_not_a_field(self) -> None:
        """报告写失败时它落不了盘，所以这个字段在落盘报告里永远观测不到。"""
        report = build_report(workspace="/w", source_dirs=[], toolset=[], rows=[])

        assert "report_error" not in report


class TestDeterminism:
    def test_all_arrays_and_maps_are_sorted(self) -> None:
        report = build_report(
            workspace="/w",
            source_dirs=["/b", "/a"],
            toolset=["read", "bash", "edit"],
            rows=[
                _row(
                    "z",
                    "z-dir",
                    "partial",
                    reasons=["approx:x", "approx:a"],
                    missing_assets=["/p/z", "/p/a"],
                    anchors=["/p/y#c", "/p/b#c"],
                    required_bins=["zeta", "alpha"],
                    approximations=["muse.skill_search", "muse.connector_search"],
                    mapped_tools={"muse.skill_search": "approximate", "muse.connector_search": "approximate"},
                    notes=["n2", "n1"],
                ),
                _row("a", "a-dir", "direct"),
            ],
            unmapped_tools=["shopping.x", "device.y"],
        )

        assert report["source_dirs"] == ["/a", "/b"]
        assert report["toolset"] == ["bash", "edit", "read"]
        assert [r["name"] for r in report["skills"]] == ["a", "z"]
        assert report["skills"][1]["reasons"] == ["approx:a", "approx:x"]
        assert report["skills"][1]["missing_assets"] == ["/p/a", "/p/z"]
        assert report["skills"][1]["required_bins"] == ["alpha", "zeta"]
        assert list(report["skills"][1]["mapped_tools"]) == ["muse.connector_search", "muse.skill_search"]
        assert report["unmapped_tools"] == ["device.y", "shopping.x"]

    def test_two_processes_with_different_hash_seeds_write_identical_bytes(
        self, tmp_path: Path
    ) -> None:
        script = tmp_path / "emit.py"
        script.write_text(
            """
import json, sys
from opensteward.skills.report import build_report, write_report

rows = [
    {"dir": d, "name": "n" + d, "source": "mirror:" + d, "level": "partial",
     "in_prompt": True, "collapsed_into": None,
     "reasons": list({"r1", "r2", "r3"}),
     "missing_assets": list({"/p/1", "/p/2", "/p/3"}),
     "anchors": list({"/a/1#x", "/a/2#x"}),
     "required_bins": list({"b1", "b2", "b3"}),
     "approximations": list({"muse.exec", "muse.skill_search"}),
     "mapped_tools": dict.fromkeys({"muse.exec", "muse.skill_search"}, "approximate"),
     "notes": list({"n1", "n2"})}
    for d in ["d1", "d2"]
]
report = build_report(workspace="/w", source_dirs=["/b", "/a"],
                      toolset=list({"read", "bash", "edit"}),
                      rows=rows, unmapped_tools=list({"shopping.x", "device.y"}))
write_report(sys.argv[1], report)
""",
            encoding="utf-8",
        )

        outputs = []
        for seed in ("1", "2"):
            target = tmp_path / f"report-{seed}.json"
            env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(REPO_ROOT / "src")}
            subprocess.run(
                [sys.executable, str(script), str(target)],
                check=True,
                env=env,
                capture_output=True,
            )
            outputs.append(target.read_text(encoding="utf-8"))

        def strip_timestamp(text: str) -> str:
            data = json.loads(text)
            data.pop("generated_at", None)
            return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2)

        assert strip_timestamp(outputs[0]) == strip_timestamp(outputs[1])


class TestWriteFailure:
    def test_unwritable_path_raises(self, tmp_path: Path) -> None:
        """写失败必须抛出来——调用方要把它变成可见标记，不能静默。

        用"父路径是个文件"构造：这条在任何平台上都必然失败，不依赖文件权限位。
        """
        report = build_report(workspace="/w", source_dirs=[], toolset=[], rows=[])
        blocker = tmp_path / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")

        with pytest.raises(OSError):
            write_report(blocker / "report.json", report)

    def test_write_creates_parent_directory(self, tmp_path: Path) -> None:
        report = build_report(workspace="/w", source_dirs=[], toolset=[], rows=[])
        target = tmp_path / "nested" / "report.json"

        write_report(target, report)

        assert json.loads(target.read_text(encoding="utf-8"))["workspace"] == "/w"

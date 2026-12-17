"""增量水位：只处理"上次之后的新消息"。

不做这个就会有两个后果：同一段对话被反复抽取（重复记忆 + 白烧 token），
或者每次都重抽整段（越长越贵）。水位按会话记录，推进方式必须是单调的。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from opensteward.memory.proactive import new_user_messages
from opensteward.scheduling.store import SchedulingStore
from zeyi.models.session import MessageEntry, SessionTree


@pytest.fixture
def store(tmp_path: Path) -> SchedulingStore:
    s = SchedulingStore(tmp_path / "opensteward.db")
    s.init()
    return s


def _tree(pairs: list[tuple[str, str]]) -> SessionTree:
    """按 (role, text) 顺序造一个会话树。"""
    tree = SessionTree.model_validate(
        {"header": {"id": "web:admin:s:1", "workspace_id": "default", "agent_id": "default"}}
    )
    parent = None
    for index, (role, text) in enumerate(pairs):
        entry_id = f"e{index}"
        entry = MessageEntry(
            id=entry_id, parent_id=parent, timestamp="2026-12-06T00:00:00Z", role=role, content=text
        )
        tree.entries[entry_id] = entry
        tree.order.append(entry_id)
        tree.leaf_id = entry_id
        parent = entry_id
    return tree


class TestWatermark:
    def test_defaults_to_none(self, store: SchedulingStore) -> None:
        assert store.proactive_watermark("web:admin:s:1") is None

    def test_round_trip(self, store: SchedulingStore) -> None:
        store.set_proactive_watermark("web:admin:s:1", "e9")

        assert store.proactive_watermark("web:admin:s:1") == "e9"

    def test_is_per_session(self, store: SchedulingStore) -> None:
        store.set_proactive_watermark("web:admin:s:1", "e9")
        store.set_proactive_watermark("web:admin:s:2", "e3")

        assert store.proactive_watermark("web:admin:s:1") == "e9"
        assert store.proactive_watermark("web:admin:s:2") == "e3"

    def test_advances_monotonically(self, store: SchedulingStore) -> None:
        store.set_proactive_watermark("web:admin:s:1", "e9")
        store.set_proactive_watermark("web:admin:s:1", "e3")

        assert store.proactive_watermark("web:admin:s:1") == "e9", "水位不能倒退，否则会重抽老消息"


class TestIncremental:
    def test_returns_only_user_messages_after_watermark(self) -> None:
        tree = _tree(
            [
                ("user", "我住杭州"),
                ("assistant", "记下了"),
                ("tool", "{}"),
                ("user", "周三下午固定开会"),
            ]
        )

        messages, latest = new_user_messages(tree, after="e1")

        assert messages == ["周三下午固定开会"]
        assert latest == "e3"

    def test_helper_messages_are_excluded(self) -> None:
        """助手与工具输出不进抽取输入：那是推测与中间结果，不是用户陈述。"""
        tree = _tree([("user", "我住杭州"), ("assistant", "我猜你住滨江"), ("tool", "{}")])

        messages, _ = new_user_messages(tree, after=None)

        assert messages == ["我住杭州"]

    def test_no_new_messages_returns_empty(self) -> None:
        tree = _tree([("user", "我住杭州")])

        messages, latest = new_user_messages(tree, after="e0")

        assert messages == []
        assert latest == "e0", "没有新消息时水位不该动"

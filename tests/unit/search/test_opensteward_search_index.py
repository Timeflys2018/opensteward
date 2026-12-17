"""全文索引：中文双字词必须能搜到。

用实测锁住分词选择：SQLite 的 `unicode61` 与 `trigram` 都处理不了中文双字词
（前者把整段中文当一个词，后者要 3 字符起），而双字词是中文搜索最常用的单位。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opensteward.search.index import SearchIndex, tokenize


def _row(
    entry_id: str,
    text: str,
    *,
    session_id: str = "s1",
    role: str = "user",
    timestamp: str = "2026-12-07T00:00:00+00:00",
) -> dict[str, object]:
    return {
        "entry_id": entry_id,
        "session_id": session_id,
        "role": role,
        "timestamp": timestamp,
        "content_json": json.dumps(text, ensure_ascii=False),
    }


@pytest.fixture()
def index(tmp_path: Path) -> SearchIndex:
    idx = SearchIndex(tmp_path / "search.db")
    idx.init()
    return idx


class TestTokenize:
    def test_chinese_bigrams(self) -> None:
        assert tokenize("手冲咖啡") == ["手冲", "冲咖", "咖啡"]

    def test_single_chinese_char_kept(self) -> None:
        assert tokenize("我") == ["我"]

    def test_english_is_lowercased_words(self) -> None:
        assert tokenize("Coffee Makes") == ["coffee", "makes"]

    def test_mixed_script(self) -> None:
        tokens = tokenize("用 coffee 提神")

        assert "coffee" in tokens
        assert "提神" in tokens

    def test_empty(self) -> None:
        assert tokenize("") == []


class TestChineseSearch:
    def test_two_char_query_hits(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "我喜欢喝手冲咖啡，不加糖")], session_key_of={})

        hits = index.search("咖啡")

        assert [h.entry_id for h in hits] == ["e1"]

    def test_three_char_query_hits(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "咖啡因让我睡不着")], session_key_of={})

        assert [h.entry_id for h in index.search("咖啡因")] == ["e1"]

    def test_middle_of_sentence(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "今天天气不错，适合散步")], session_key_of={})

        assert [h.entry_id for h in index.search("天气")] == ["e1"]

    def test_missing_keyword_is_empty_not_error(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "咖啡")], session_key_of={})

        assert index.search("数据库") == []

    def test_english_is_case_insensitive(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "Coffee makes me awake")], session_key_of={})

        assert [h.entry_id for h in index.search("coffee")] == ["e1"]
        assert [h.entry_id for h in index.search("COFFEE")] == ["e1"]


class TestWhatGetsIndexed:
    def test_tool_arguments_are_not_indexed(self, index: SearchIndex) -> None:
        """工具参数是产品内部结构；用它的词搜索不该命中。"""
        row = _row("e1", "帮我看看这个文件")
        row["tool_calls_json"] = json.dumps([{"name": "bash", "args": {"cmd": "secretcmd"}}])
        index.index_entries([row], session_key_of={})

        assert index.search("secretcmd") == []
        assert [h.entry_id for h in index.search("文件")] == ["e1"]

    def test_image_only_message_is_recorded_but_not_searchable(self, index: SearchIndex) -> None:
        """没有可搜正文的消息要留一条"已处理"占位，但不进 FTS。

        只"跳过"不留痕的话，它永远不在 `indexed_ids()` 里，每次补齐都会重新占满
        窗口——真库 18% 的条目属于这类，索引会因此永久停滞。
        """
        content = [{"type": "image", "source": {"data": "..."}}]
        row = _row("e1", "")
        row["content_json"] = json.dumps(content)
        index.index_entries([row], session_key_of={})

        assert "e1" in index.indexed_ids(), "必须记为已处理，否则补齐窗口会被它堵死"
        assert index.search("e1") == [], "它不该被文本搜索命中"

    def test_text_blocks_are_joined(self, index: SearchIndex) -> None:
        content = [{"type": "text", "text": "第一段"}, {"type": "text", "text": "第二段"}]
        row = _row("e1", "")
        row["content_json"] = json.dumps(content, ensure_ascii=False)
        index.index_entries([row], session_key_of={})

        assert [h.entry_id for h in index.search("第二段")] == ["e1"]


class TestIncremental:
    def test_only_new_entries_get_indexed(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "旧消息")], session_key_of={})
        before = index.indexed_ids()

        written = index.index_entries([_row("e1", "旧消息"), _row("e2", "新消息")], session_key_of={})

        assert before == {"e1"}
        assert written == 2, "为已索引的 entry 重新写入不会重复，但会被如实计为处理过"
        assert index.indexed_ids() == {"e1", "e2"}

    def test_reindex_same_entry_does_not_duplicate_results(self, index: SearchIndex) -> None:
        row = _row("e1", "咖啡很好喝")
        index.index_entries([row], session_key_of={})
        index.index_entries([row], session_key_of={})

        assert len(index.search("咖啡")) == 1

    def test_rebuild_clears_and_repopulates(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "咖啡")], session_key_of={})

        written = index.rebuild([_row("e2", "茶")], session_key_of={})

        assert written == 1
        assert index.search("咖啡") == []
        assert [h.entry_id for h in index.search("茶")] == ["e2"]

    def test_watermark_roundtrip(self, index: SearchIndex) -> None:
        assert index.watermark() is None
        index.set_watermark("2026-12-07T01:00:00+00:00")
        assert index.watermark() == "2026-12-07T01:00:00+00:00"


class TestResultShape:
    def test_hit_carries_session_and_timestamp(self, index: SearchIndex) -> None:
        index.index_entries(
            [_row("e1", "咖啡", session_id="s9", role="assistant")],
            session_key_of={"s9": "web:admin:main"},
        )

        hit = index.search("咖啡")[0]

        assert hit.session_id == "s9"
        assert hit.session_key == "web:admin:main"
        assert hit.role == "assistant"
        assert hit.timestamp
        assert "咖啡" in hit.snippet

    def test_results_are_newest_first(self, index: SearchIndex) -> None:
        index.index_entries(
            [
                _row("old", "咖啡", timestamp="2026-12-01T00:00:00+00:00"),
                _row("new", "咖啡", timestamp="2026-12-07T00:00:00+00:00"),
            ],
            session_key_of={},
        )

        assert [h.entry_id for h in index.search("咖啡")] == ["new", "old"]

    def test_limit_is_respected(self, index: SearchIndex) -> None:
        rows = [_row(f"e{i}", "咖啡", timestamp=f"2026-12-0{i % 9 + 1}T00:00:00+00:00") for i in range(60)]
        index.index_entries(rows, session_key_of={})

        assert len(index.search("咖啡")) == 50
        assert len(index.search("咖啡", limit=10)) == 10


class TestSnippetAroundMatch:
    """摘要必须包含命中词，否则用户看到结果却看不出匹配在哪里。"""

    def test_snippet_contains_term_far_into_body(self, index: SearchIndex) -> None:
        body = "无关内容。" * 60 + "这里才提到咖啡"
        index.index_entries([_row("e1", body)], session_key_of={})

        hit = index.search("咖啡")[0]

        assert "咖啡" in hit.snippet, "命中词在 200 字之后时，摘要也要包含它"
        assert hit.snippet.startswith("…"), "截断处应有省略号"

    def test_short_body_snippet_has_no_leading_ellipsis(self, index: SearchIndex) -> None:
        index.index_entries([_row("e1", "我爱咖啡")], session_key_of={})

        assert index.search("咖啡")[0].snippet == "我爱咖啡"

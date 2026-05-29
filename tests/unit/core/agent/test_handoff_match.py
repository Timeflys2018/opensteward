from __future__ import annotations

from pyclaw.core.agent.handoff_match import (
    find_merge_matches,
    find_single_match,
    lcs_overlap,
    order_merged_chains,
)
from pyclaw.core.agent.handoff_store import HandoffRequestEntry


def _entry(
    *,
    target: str = "reviewer",
    task: str = "review the diff for security",
    source_subagent: str = "coder",
    source_sub_session_id: str = "ses_main#sub:abc123def456",
    source_chain_id: str = "chain-1",
    source_hop_index: int = 0,
    source_effective_hop_index: int = 0,
    insertion_seq: int = 1,
    insertion_turn: int = 1,
) -> HandoffRequestEntry:
    return HandoffRequestEntry(
        target=target,
        task=task,
        context_hint=None,
        source_subagent=source_subagent,
        source_sub_session_id=source_sub_session_id,
        source_chain_id=source_chain_id,
        source_hop_index=source_hop_index,
        source_effective_hop_index=source_effective_hop_index,
        insertion_seq=insertion_seq,
        insertion_turn=insertion_turn,
    )


class TestLcsOverlap:
    def test_equal_strings_return_one(self) -> None:
        assert lcs_overlap("review the diff", "review the diff") == 1.0

    def test_disjoint_short_strings_return_zero(self) -> None:
        assert lcs_overlap("xyz", "abc") == 0.0

    def test_partial_overlap_50pct(self) -> None:
        a = "review the diff"
        b = "review the diff thoroughly"
        ratio = lcs_overlap(a, b)
        assert ratio == 1.0

    def test_paraphrase_above_50pct(self) -> None:
        a = "review the auth diff for security"
        b = "review the auth diff for issues"
        assert lcs_overlap(a, b) >= 0.5

    def test_low_overlap_under_threshold(self) -> None:
        a = "abcdabcd"
        b = "abcdefgh"
        assert lcs_overlap(a, b) == 0.5

    def test_empty_strings_return_zero(self) -> None:
        assert lcs_overlap("", "anything") == 0.0
        assert lcs_overlap("anything", "") == 0.0
        assert lcs_overlap("", "") == 0.0

    def test_nfc_normalization_makes_combining_chars_equal_precomposed(self) -> None:
        a = "café"
        b = "cafe\u0301"
        assert lcs_overlap(a, b) == 1.0

    def test_chinese_codepoints_counted_correctly(self) -> None:
        a = "审核代码漏洞修复"
        b = "审核代码漏洞修复"
        assert lcs_overlap(a, b) == 1.0

    def test_rounded_to_4_decimal_places(self) -> None:
        a = "abcdefghij"
        b = "abcdefghij"
        ratio = lcs_overlap(a, b)
        assert ratio == round(ratio, 4)


class TestFindSingleMatch:
    def test_no_entries_returns_none(self) -> None:
        result = find_single_match([], target="reviewer", task="review the diff")
        assert result is None

    def test_target_mismatch_skipped(self) -> None:
        entries = [_entry(target="summarizer")]
        result = find_single_match(
            entries, target="reviewer", task="review the diff for security"
        )
        assert result is None

    def test_low_overlap_returns_none(self) -> None:
        entries = [_entry(target="reviewer", task="completely different task content")]
        result = find_single_match(
            entries, target="reviewer", task="review the diff for security"
        )
        assert result is None

    def test_single_match_returned(self) -> None:
        entry = _entry(task="review the diff for security")
        result = find_single_match(
            [entry], target="reviewer", task="review the diff for security"
        )
        assert result is not None
        assert result.entry is entry

    def test_multi_match_highest_lcs_wins(self) -> None:
        e_lower = _entry(
            task="review module a quickly",
            source_chain_id="lower-overlap",
            insertion_seq=1,
        )
        e_higher = _entry(
            task="review the diff for security",
            source_sub_session_id="ses_main#sub:bbbbbbbbbbbb",
            source_chain_id="higher-overlap",
            insertion_seq=2,
        )
        result = find_single_match(
            [e_lower, e_higher],
            target="reviewer",
            task="review the diff for security thoroughly",
        )
        assert result is not None
        assert result.entry.source_chain_id == "higher-overlap"

    def test_lcs_tie_broken_by_fifo_insertion_seq(self) -> None:
        e_first = _entry(
            task="review the diff for security",
            source_chain_id="first-inserted",
            source_sub_session_id="ses_main#sub:aaa",
            insertion_seq=1,
        )
        e_second = _entry(
            task="review the diff for security",
            source_chain_id="second-inserted",
            source_sub_session_id="ses_main#sub:bbb",
            insertion_seq=2,
        )
        result = find_single_match(
            [e_first, e_second],
            target="reviewer",
            task="review the diff for security",
        )
        assert result is not None
        assert result.entry.source_chain_id == "first-inserted"


class TestFindMergeMatches:
    def test_below_30pct_excluded(self) -> None:
        entries = [_entry(task="totally unrelated content")]
        result = find_merge_matches(
            entries, target="reviewer", task="review the diff for security"
        )
        assert result == []

    def test_above_30pct_below_50pct_included(self) -> None:
        e1 = _entry(task="review module aaaaa")
        e2 = _entry(
            task="review module bbbbb",
            source_sub_session_id="ses_main#sub:bbb",
            source_chain_id="chain-2",
        )
        result = find_merge_matches(
            entries=[e1, e2],
            target="reviewer",
            task="review modules aaaaa and bbbbb together with extra text",
        )
        assert len(result) == 2

    def test_target_mismatch_excluded(self) -> None:
        e_summarizer = _entry(target="summarizer", task="review the diff for security")
        result = find_merge_matches(
            [e_summarizer],
            target="reviewer",
            task="review the diff for security",
        )
        assert result == []


class TestOrderMergedChains:
    def test_orders_by_effective_hop_index_desc(self) -> None:
        e_low = _entry(
            source_effective_hop_index=1,
            source_subagent="b-coder",
            source_chain_id="chain-low",
        )
        e_high = _entry(
            source_effective_hop_index=3,
            source_subagent="a-coder",
            source_chain_id="chain-high",
        )
        ordered = order_merged_chains([e_low, e_high])
        assert ordered[0].source_chain_id == "chain-high"
        assert ordered[1].source_chain_id == "chain-low"

    def test_tie_broken_by_subagent_name_ascending(self) -> None:
        e_z = _entry(
            source_effective_hop_index=2,
            source_subagent="z-coder",
            source_chain_id="chain-z",
        )
        e_a = _entry(
            source_effective_hop_index=2,
            source_subagent="a-coder",
            source_chain_id="chain-a",
        )
        ordered = order_merged_chains([e_z, e_a])
        assert ordered[0].source_subagent == "a-coder"
        assert ordered[1].source_subagent == "z-coder"

    def test_subagent_tie_broken_by_chain_id_ascending(self) -> None:
        e_b = _entry(
            source_effective_hop_index=1,
            source_subagent="coder",
            source_chain_id="chain-bbb",
        )
        e_a = _entry(
            source_effective_hop_index=1,
            source_subagent="coder",
            source_chain_id="chain-aaa",
        )
        ordered = order_merged_chains([e_b, e_a])
        assert ordered[0].source_chain_id == "chain-aaa"

    def test_idempotent_after_shuffle(self) -> None:
        import random

        entries = [
            _entry(
                source_effective_hop_index=i,
                source_subagent=f"agent-{j}",
                source_chain_id=f"chain-{i}-{j}",
            )
            for i in range(3)
            for j in range(3)
        ]
        ordered_a = order_merged_chains(entries)
        shuffled = entries[:]
        random.shuffle(shuffled)
        ordered_b = order_merged_chains(shuffled)
        assert [e.source_chain_id for e in ordered_a] == [
            e.source_chain_id for e in ordered_b
        ]

"""外部工具到本产品工具的语义映射。

级别不是常量表：目标工具"此刻在不在注册表里"决定实际级别，这样 P2 的 cron、
P3 的 browser 落地后分级会自动从"无"翻成"可用"，不需要回头改表。
"""

from __future__ import annotations

from opensteward.skills.mapping import ExternalTool, Level, resolve, unmapped_names


class TestLevels:
    def test_memory_tools_are_equivalent(self) -> None:
        available = {"memory_search", "memory_explain", "read"}

        assert resolve("muse.memory_search", available).level is Level.EQUIVALENT
        assert resolve("muse.read", available).level is Level.EQUIVALENT

    def test_connector_search_is_approximate_not_equivalent(self) -> None:
        """Muse 枚举 211 个宿主连接器，本产品只登记 3 个——答案集差两个数量级。"""
        got = resolve("muse.connector_search", {"connector_search"})

        assert got.level is Level.APPROXIMATE
        assert got.target == "connector_search"

    def test_exec_is_approximate(self) -> None:
        assert resolve("muse.exec", {"bash"}).level is Level.APPROXIMATE

    def test_tools_we_do_not_offer_are_none(self) -> None:
        for name in ("muse.create_options", "muse.db", "muse.ai", "forget.plan", "forget.confirm"):
            assert resolve(name, {"bash"}).level is Level.NONE, name


class TestRegistryDecides:
    def test_declared_target_missing_from_registry_is_none(self) -> None:
        assert resolve("muse.connector_search", set()).level is Level.NONE

    def test_prefix_family_needs_one_member(self) -> None:
        assert resolve("cron.add", set()).level is Level.NONE
        got = resolve("cron.add", {"cron_add", "cron_list"})
        assert got.level is Level.EQUIVALENT

    def test_browser_family(self) -> None:
        assert resolve("browser.browse", set()).level is Level.NONE
        assert resolve("browser.browse", {"browser_browse"}).level is Level.EQUIVALENT

    def test_unknown_family_is_none_even_if_a_similar_name_exists(self) -> None:
        assert resolve("wallet.pay", {"wallet_pay"}).level is Level.NONE


class TestUnmappedReporting:
    def test_undeclared_tool_in_a_known_namespace_is_reported(self) -> None:
        """`shopping.*` / `device.*` 是真工具族但本产品不提供——要上报，方便将来补。"""
        reported = unmapped_names(["shopping.resolve_results", "device.list", "muse.read"])

        assert reported == ["device.list", "shopping.resolve_results"]

    def test_data_keys_are_not_reported_as_tools(self) -> None:
        """`cache.coverage`、`first_observed.departure_gate` 是数据键，不是工具。"""
        assert unmapped_names(["cache.coverage", "first_observed.departure_gate", "last_notified.x"]) == []

    def test_known_name_is_not_reported(self) -> None:
        assert unmapped_names(["muse.read", "cron.add", "forget.plan"]) == []

    def test_non_tool_shaped_input_is_rejected(self) -> None:
        """`muse.ai/ideas?id=…` 这类带路径/查询串的写法不是工具名。"""
        for bogus in ("muse.ai/ideas?id=1", "INDEX.md", "tea-recipe-note.mp3", "justaword", ""):
            assert not ExternalTool.parse(bogus), bogus

    def test_parse_splits_segments(self) -> None:
        parsed = ExternalTool.parse("browser.browse")
        assert parsed is not None
        assert parsed.head == "browser"
        assert parsed.key == "browser.browse"

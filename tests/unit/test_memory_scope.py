"""记忆作用域：personal / guest / legacy 三档。

这一组是整个 P0 的核心不变量所在：**非所有者绝不能读到所有者的记忆**，
**作用域未覆盖的渠道也绝不能落到所有者**。两条都是"构造一个输入就能证伪"的规则，
所以下面每条都给出具体标识。
"""

from __future__ import annotations

import pytest

from zeyi.memory_scope import MemoryScope, memory_scope_of, resolve_owner


def _owner(*web_user_ids: str, identity: str = "me"):
    return resolve_owner(
        web_user_ids=list(web_user_ids) or None,
        configured_web_users=["admin"] if not web_user_ids else list(web_user_ids),
        identity=identity,
    )


class TestPersonalScope:
    def test_owner_web_session_is_personal(self) -> None:
        scope = memory_scope_of("web:admin", owner=_owner())
        assert scope == MemoryScope(kind="personal", key="owner:me")

    def test_owner_web_session_with_tail_is_same_scope(self) -> None:
        bare = memory_scope_of("web:admin", owner=_owner())
        tailed = memory_scope_of("web:admin:conv-123", owner=_owner())
        assert bare == tailed

    def test_owner_web_session_with_session_suffix_is_same_scope(self) -> None:
        bare = memory_scope_of("web:admin", owner=_owner())
        suffixed = memory_scope_of("web:admin:s:deadbeef", owner=_owner())
        assert bare == suffixed

    def test_openai_session_shares_the_same_personal_key(self) -> None:
        web = memory_scope_of("web:admin", owner=_owner())
        openai = memory_scope_of("openai:admin", owner=_owner())
        assert openai.kind == "personal"
        assert openai.key == web.key

    def test_sdk_session_is_personal(self) -> None:
        for sid in ("sdk:default", "sdk:deadbeefdeadbeef", "sdk:any-workspace"):
            scope = memory_scope_of(sid, owner=_owner())
            assert scope.kind == "personal", f"{sid} 应归个人作用域"
            assert scope.key == "owner:me"

    def test_identity_flows_into_the_personal_key(self) -> None:
        scope = memory_scope_of("web:admin", owner=_owner(identity="alice-me"))
        assert scope.key == "owner:alice-me"


class TestGuestScope:
    def test_non_owner_web_session_is_guest(self) -> None:
        owner = resolve_owner(
            web_user_ids=["admin"], configured_web_users=["admin", "bob"], identity="me"
        )
        scope = memory_scope_of("web:bob", owner=owner)

        assert scope.kind == "guest"
        assert scope.key == "guest:bob"

    def test_two_guests_are_isolated(self) -> None:
        owner = resolve_owner(
            web_user_ids=["admin"], configured_web_users=["admin", "bob", "carol"], identity="me"
        )
        bob = memory_scope_of("web:bob", owner=owner)
        carol = memory_scope_of("web:carol", owner=owner)

        assert bob.key != carol.key

    def test_guest_never_shares_the_owner_key(self) -> None:
        owner = resolve_owner(
            web_user_ids=["admin"], configured_web_users=["admin", "bob"], identity="me"
        )
        assert memory_scope_of("web:bob", owner=owner).key != "owner:me"


class TestSeparatorBoundary:
    def test_similar_account_does_not_capture_the_owner(self) -> None:
        owner = resolve_owner(
            web_user_ids=["alice"], configured_web_users=["alice", "alice2"], identity="me"
        )
        scope = memory_scope_of("web:alice2:conv", owner=owner)

        assert scope.kind == "guest", "alice2 被 alice 的前缀捕获了"
        assert scope.key == "guest:alice2"

    def test_client_tail_with_separators_stays_with_its_user(self) -> None:
        owner = resolve_owner(
            web_user_ids=["alice"], configured_web_users=["alice", "bob"], identity="me"
        )
        assert memory_scope_of("web:bob:x:y:z", owner=owner).key == "guest:bob"

    def test_client_cannot_forge_a_web_alice_prefix(self) -> None:
        owner = resolve_owner(
            web_user_ids=["alice"], configured_web_users=["alice", "bob"], identity="me"
        )
        scope = memory_scope_of("web:bob:s:web:alice", owner=owner)

        assert scope.kind == "guest"
        assert scope.key == "guest:bob"


class TestLegacyScope:
    def test_feishu_private_chat_is_legacy_not_owner(self) -> None:
        scope = memory_scope_of("feishu:cli_app:ou_B", owner=_owner())

        assert scope.kind == "legacy", "飞书会话被归入所有者了"
        assert scope.kind != "personal"

    def test_feishu_group_and_thread_are_legacy(self) -> None:
        for sid in (
            "feishu:cli_app:oc_chat",
            "feishu:cli_app:oc_chat:ou_A",
            "feishu:cli_app:oc_chat:thread:t_1",
        ):
            scope = memory_scope_of(sid, owner=_owner())
            assert scope.kind == "legacy", f"{sid} 应保持 legacy"
            assert not scope.key.startswith("owner:")

    def test_feishu_reaction_key_is_legacy(self) -> None:
        scope = memory_scope_of("feishu:cli_app:ou_reactor", owner=_owner())
        assert scope.kind == "legacy"
        assert scope.key == "feishu:cli_app:ou_reactor"

    def test_legacy_key_is_byte_identical_to_the_old_derivation(self) -> None:
        assert (
            memory_scope_of("feishu:cli_app:ou_B", owner=_owner()).key
            == "feishu:cli_app:ou_B"
        )
        assert (
            memory_scope_of("feishu:cli_app:ou_B:s:abc123", owner=_owner()).key
            == "feishu:cli_app:ou_B"
        )

    def test_unknown_prefix_is_legacy_never_personal(self) -> None:
        for sid in ("cli:local", "test:user_x", "user1", "key"):
            scope = memory_scope_of(sid, owner=_owner())
            assert scope.kind == "legacy", f"{sid} 被兜底到个人作用域了"
            assert scope.kind != "personal"

    def test_two_feishu_contacts_are_isolated(self) -> None:
        a = memory_scope_of("feishu:cli_app:ou_A", owner=_owner())
        b = memory_scope_of("feishu:cli_app:ou_B", owner=_owner())
        assert a.key != b.key


class TestInvalidInput:
    def test_empty_session_id_raises(self) -> None:
        with pytest.raises(ValueError):
            memory_scope_of("", owner=_owner())

    def test_blank_session_id_raises(self) -> None:
        with pytest.raises(ValueError):
            memory_scope_of("   \n\t ", owner=_owner())

    def test_non_str_raises_type_error(self) -> None:
        with pytest.raises(TypeError):
            memory_scope_of(None, owner=_owner())  # type: ignore[arg-type]


class TestOwnerResolution:
    def test_single_configured_user_becomes_owner_when_list_empty(self) -> None:
        owner = resolve_owner(
            web_user_ids=None, configured_web_users=["admin"], identity="me"
        )
        assert owner.web_user_ids == frozenset({"admin"})

    def test_multiple_configured_users_with_empty_list_is_refused(self) -> None:
        with pytest.raises(ValueError) as exc:
            resolve_owner(web_user_ids=None, configured_web_users=["admin", "bob"], identity="me")
        assert "owner" in str(exc.value).lower() or "所有者" in str(exc.value)

    def test_explicit_list_is_accepted(self) -> None:
        owner = resolve_owner(
            web_user_ids=["admin"], configured_web_users=["admin", "bob"], identity="me"
        )
        assert owner.web_user_ids == frozenset({"admin"})

    def test_explicit_list_must_reference_configured_users(self) -> None:
        with pytest.raises(ValueError):
            resolve_owner(
                web_user_ids=["ghost"], configured_web_users=["admin"], identity="me"
            )

    def test_account_id_with_colon_is_refused(self) -> None:
        with pytest.raises(ValueError) as exc:
            resolve_owner(
                web_user_ids=["a:b"], configured_web_users=["a:b"], identity="me"
            )
        assert ":" in str(exc.value) or "分隔符" in str(exc.value)

    def test_account_id_with_whitespace_is_refused(self) -> None:
        with pytest.raises(ValueError):
            resolve_owner(
                web_user_ids=[" admin"], configured_web_users=[" admin"], identity="me"
            )

    def test_blank_identity_is_refused(self) -> None:
        with pytest.raises(ValueError):
            resolve_owner(web_user_ids=["admin"], configured_web_users=["admin"], identity="  ")

    def test_zero_configured_users_yields_no_owner(self) -> None:
        owner = resolve_owner(web_user_ids=None, configured_web_users=[], identity="me")
        assert owner.web_user_ids == frozenset()


class TestNoOwnerConfigured:
    def test_web_session_without_owner_is_guest_not_personal(self) -> None:
        owner = resolve_owner(web_user_ids=None, configured_web_users=[], identity="me")
        scope = memory_scope_of("web:anyone", owner=owner)

        assert scope.kind == "guest"
        assert scope.key == "guest:anyone"


class TestOwnerUpdatesInPlace:
    def test_set_web_user_ids_is_visible_to_holders(self) -> None:
        """首次设置改用户名后，工具、上下文引擎与巡检循环手里是**同一个** OwnerSpec。

        换一个新对象改不到它们手里的引用，新账号就会掉进 guest 作用域。
        """
        owner = resolve_owner(
            web_user_ids=None, configured_web_users=["admin"], identity="me"
        )
        holder = owner

        owner.set_web_user_ids(frozenset({"alice"}))

        assert holder.web_user_ids == frozenset({"alice"})
        assert memory_scope_of("web:alice", owner=holder).kind == "personal"

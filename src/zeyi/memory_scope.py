"""记忆作用域：把会话标识解析成"这一次该用哪把记忆键"。

三档：

- ``personal`` —— 所有者的会话，全部收敛到同一把键（``owner:{identity}``），
  因此"记住这个人"跨会话成立。
- ``guest`` —— 配置里存在、但未被列为所有者的网页/兼容接口账号。每个账号一把独立键。
- ``legacy`` —— 作用域规则未覆盖的渠道（当前是 ``feishu:`` 的全部形状）。键与改动前
  逐字一致，**绝不归入所有者**。

``legacy`` 这一档是整个模块存在的主要理由：记忆调用点（``memorize`` / ``forget`` /
``memory_archive`` / ``sop_extraction`` / ``context_engine``）是渠道无关的，飞书会话
同样流经它们。若这里留一条"未知前缀 → 个人"的兜底，任何飞书私聊者都会与主人共用一份
记忆，飞书群里任何人按一个表情也能写进去——而这一切不需要改飞书通道的任何一行。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ScopeKind = Literal["personal", "guest", "legacy"]

_SESSION_SUFFIX = ":s:"
_OWNER_MANAGED_PREFIXES = ("web:", "openai:")
_PERSONAL_PREFIXES = ("sdk:",)


@dataclass(frozen=True)
class MemoryScope:
    kind: ScopeKind
    key: str


@dataclass
class OwnerSpec:
    web_user_ids: frozenset[str]
    identity: str

    @property
    def personal_key(self) -> str:
        return f"owner:{self.identity}"

    def set_web_user_ids(self, web_user_ids: frozenset[str]) -> None:
        """运行期账号变更（首次设置改用户名）后原地更新。

        同一个实例被工具、上下文引擎与巡检循环共用；换一个新对象改不到它们手里的引用。
        """
        self.web_user_ids = web_user_ids


def resolve_owner(
    *,
    web_user_ids: list[str] | None,
    configured_web_users: list[str],
    identity: str,
) -> OwnerSpec:
    """确定所有者，并把不可判定的配置挡在启动时。

    :raises ValueError: 账号标识含分隔符或首尾空白；白名单引用了不存在的账号；
        多个网页账号而白名单为空；``identity`` 为空。
    """
    if not identity.strip():
        raise ValueError("owner identity must not be blank")

    users = list(configured_web_users)
    for uid in users:
        if not uid:
            raise ValueError("网页账号标识不能为空")
        if ":" in uid:
            raise ValueError(
                f"网页账号标识不得含分隔符 ':'（{uid!r}）："
                f"它与 web:<uid>:<尾段> 的形状冲突，会让两个不同账号产生相同的会话键"
            )
        if uid != uid.strip():
            raise ValueError(f"网页账号标识不得含首尾空白（{uid!r}）")

    if web_user_ids is None:
        if len(users) > 1:
            raise ValueError(
                f"配置了 {len(users)} 个网页账号但 owner.web_user_ids 为空；"
                f"必须显式指定所有者，否则无法判定谁是主人"
            )
        return OwnerSpec(web_user_ids=frozenset(users), identity=identity)

    ids = list(web_user_ids)
    for uid in ids:
        if uid not in users:
            raise ValueError(f"owner.web_user_ids 引用了未配置的账号 {uid!r}")
    return OwnerSpec(web_user_ids=frozenset(ids), identity=identity)


def memory_scope_of(session_id: str, *, owner: OwnerSpec) -> MemoryScope:
    """解析会话标识。空串或全空白抛 ``ValueError``，非 ``str`` 抛 ``TypeError``。"""
    if not isinstance(session_id, str):
        raise TypeError(f"session_id 必须是 str，收到 {type(session_id).__name__}")
    if not session_id.strip():
        raise ValueError("session_id must not be empty or blank")

    for prefix in _PERSONAL_PREFIXES:
        if session_id.startswith(prefix):
            return MemoryScope(kind="personal", key=owner.personal_key)

    for prefix in _OWNER_MANAGED_PREFIXES:
        if session_id.startswith(prefix):
            user_id = _user_id_of(session_id, prefix)
            if user_id and user_id in owner.web_user_ids:
                return MemoryScope(kind="personal", key=owner.personal_key)
            if user_id:
                return MemoryScope(kind="guest", key=f"guest:{user_id}")
            break

    return MemoryScope(kind="legacy", key=_legacy_key(session_id))


def _user_id_of(session_id: str, prefix: str) -> str:
    """取前缀之后、第一个 ``:` 之前的整段。

    整段相等而不是前缀匹配：``alice`` 不能捕获 ``alice2``。``web:bob:s:web:alice``
    的尾段里即使出现 ``web:alice``，用户仍解析为 ``bob``。
    """
    rest = session_id[len(prefix) :]
    head, _, _tail = rest.partition(":")
    return head


def _legacy_key(session_id: str) -> str:
    idx = session_id.find(_SESSION_SUFFIX)
    return session_id[:idx] if idx != -1 else session_id


def scope_key_for(session_id: str, owner: OwnerSpec | None) -> str:
    """只要键时的入口。

    ``owner`` 为 ``None`` 表示"本进程没有配置所有者"——此时退回到改动前的派生规则，
    使引擎自身的既有行为不被产品决策影响。产品层与工厂总是传入解析后的所有者。
    """
    if owner is None:
        return _legacy_key(session_id)
    return memory_scope_of(session_id, owner=owner).key

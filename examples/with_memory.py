"""Memory — 4 层记忆系统使用。

SDK 默认启用完整 4 层记忆（L1-L4），基于 SQLite，不需要 Redis。
"""

import asyncio

import pyclaw


async def main():
    client = pyclaw.AsyncPyClaw(api_key="sk-xxx", model="gpt-4o")

    session_key = "user:alice"

    # 存储事实（L2）
    fact_id = await client.memory.memorize(
        session_key=session_key,
        content="Alice 是一名 Python 后端工程师，偏好 FastAPI + SQLAlchemy",
        layer="L2",
        type="fact",
    )
    print(f"Stored fact: {fact_id}")

    # 存储流程（L3）
    proc_id = await client.memory.memorize(
        session_key=session_key,
        content="部署流程：1.跑测试 2.构建Docker 3.推送镜像 4.kubectl apply",
        layer="L3",
        type="procedure",
    )
    print(f"Stored procedure: {proc_id}")

    # 搜索记忆
    results = await client.memory.search(
        session_key=session_key,
        query="Alice 喜欢什么技术栈",
    )
    print(f"\nSearch results ({len(results)}):")
    for r in results:
        print(f"  [{r.layer}] {r.content[:60]}")

    # Agent 自动检索记忆（同一 session_key 的 session 会自动注入记忆）
    response = await client.run(
        "帮我推荐一个适合 Alice 的项目结构",
        session_id=f"{session_key}:s:1",
    )
    print(f"\nAgent response: {response.text[:200]}")

    # 归档记忆
    forgotten = await client.memory.forget(session_key=session_key, entry_id=fact_id)
    print(f"\nForgot fact: {forgotten}")

    await client.close()


asyncio.run(main())

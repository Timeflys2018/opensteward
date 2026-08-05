"""Sync usage — 同步客户端，适合脚本。

Unione (sync) 包装 AsyncUnione，内部管理 event loop。
不能在 async 函数里用 Unione — 用 AsyncUnione 代替。
"""

import unione

client = unione.Unione(api_key="sk-xxx", model="gpt-4o")

response = client.run("写一个 Python 快速排序")
print(response.text)
print(f"\nSession: {response.session_id}")
print(f"Iterations: {response.iterations}")

client.close()

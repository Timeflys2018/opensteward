"""Sync usage — 同步客户端，适合脚本。

PyClaw (sync) 包装 AsyncPyClaw，内部管理 event loop。
不能在 async 函数里用 PyClaw — 用 AsyncPyClaw 代替。
"""

import pyclaw

client = pyclaw.PyClaw(api_key="sk-xxx", model="gpt-4o")

response = client.run("写一个 Python 快速排序")
print(response.text)
print(f"\nSession: {response.session_id}")
print(f"Iterations: {response.iterations}")

client.close()

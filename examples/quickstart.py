"""Quickstart — 最简 SDK 调用。

pip install unione
python examples/quickstart.py
"""

import unione

client = unione.Unione(api_key="sk-xxx", model="gpt-4o")
response = client.run("你好，介绍一下你自己")
print(response.text)

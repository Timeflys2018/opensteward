"""Quickstart — 最简 SDK 调用。

pip install zeyi
python examples/quickstart.py
"""

import zeyi

client = zeyi.Zeyi(api_key="sk-xxx", model="gpt-4o")
response = client.run("你好，介绍一下你自己")
print(response.text)

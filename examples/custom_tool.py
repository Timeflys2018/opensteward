"""Custom tool — 自定义工具注册。

@tool 装饰器自动从函数签名推断 JSON Schema。
"""

import asyncio

import unione


async def main():
    client = unione.AsyncUnione(api_key="sk-xxx", model="gpt-4o")

    @client.tools.register(name="get_weather", description="获取指定城市的天气")
    async def get_weather(city: str, units: str = "celsius") -> str:
        """获取当前天气。

        Args:
            city: 城市名称。
            units: 温度单位（celsius 或 fahrenheit）。
        """
        return f"{city}: 晴天 25°{units[0].upper()}"

    @client.tools.register(name="calculate", description="执行数学计算")
    def calculate(expression: str) -> str:
        """计算数学表达式。

        Args:
            expression: 数学表达式，如 "1+2*3"。
        """
        try:
            return str(eval(expression))
        except Exception as e:
            return f"计算错误: {e}"

    response = await client.run("北京天气怎么样？然后帮我算一下 15*37")
    print(response.text)
    print(f"\n工具调用次数: {response.iterations}")

    await client.close()


asyncio.run(main())

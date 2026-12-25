# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=1.20,<2", "httpx"]
# ///
"""Gate 0 smoke test with the older v1 MCP client, against any deployed URL.

Usage: uv run scripts/smoke_mcp_v1.py https://your-api.example
Places one real (simulated) order for a fresh eval user.
"""

import asyncio
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main(base_url: str) -> None:
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    async with httpx.AsyncClient(timeout=30) as http:
        response = await http.post(f"{base_url}/api/eval/token", json=profile)
        response.raise_for_status()
        headers = {"Authorization": f"Bearer {response.json()['token']}"}

    async with (
        streamablehttp_client(f"{base_url}/mcp", headers=headers) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()

        async def call(tool: str, arguments: dict) -> dict:
            result = await session.call_tool(tool, arguments)
            if result.isError:
                raise SystemExit(f"FAIL {tool}: {result.content[0].text}")
            print(f"ok   {tool}")
            return result.structuredContent

        await call("search_restaurants", {"query": "dosa"})
        await call("add_to_cart", {"dish_id": "D0001"})
        preview = await call("preview_order", {})
        order = await call("place_order", {"confirmation_id": preview["confirmation_id"]})
        print(f"PASS {order['order_id']} {order['status']} ₹{order['payable_total']}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000"))

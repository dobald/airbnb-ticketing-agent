"""Print the tools the FastMCP server exposes, as an MCP client sees them."""

import asyncio
import sys

from fastmcp import Client

from lisbon_agent.mcp_server import mcp


async def _main(full: bool) -> None:
    async with Client(mcp) as client:
        tools = await client.list_tools()
    print(f"{len(tools)} tools on server '{mcp.name}':")
    for t in tools:
        params = ", ".join(t.input_schema.get("properties", {}))
        first = (t.description or "").strip().splitlines()[0]
        print(f"- {t.name}({params})")
        print(f"    {first}")
        if full:
            print(t.description)
            print()


if __name__ == "__main__":
    asyncio.run(_main("--full" in sys.argv))

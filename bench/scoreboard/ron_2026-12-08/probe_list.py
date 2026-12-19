"""Lists what the hostile server advertises, through the official client (sanity check of the variants)."""
import asyncio, sys, os
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def main(v):
    here = os.path.dirname(os.path.abspath(__file__))
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(here, "hostile_server.py"), v, os.path.join(here, "probe_bank.txt")])
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            for t in (await s.list_tools()).tools:
                print(v, t.name, "|", t.description, "|", t.annotations)
for v in "abcdw": asyncio.run(main(v))

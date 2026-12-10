"""A real MCP server (official `mcp` SDK, streamable HTTP on 127.0.0.1) for tests.test_mcp_sessions.

    python -m tests.c4a_mcp_session_server PORT LEDGER EFFECTS MODE

MODE: "session" (the adapter's default run id, the Mcp-Session-Id) or "caller"
(run=c4a_mcp.header("X-Caller-Id")). Each real run of the tool body appends one line to EFFECTS.
"""
import asyncio
import sys


def main() -> None:
    port, ledger, effects, mode = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
    import call4agents as c4a
    from call4agents.adapters import mcp as c4a_mcp
    try:
        from mcp.server.mcpserver import Context, MCPServer          # mcp 2.x
        server, v2 = MCPServer("helpdesk", log_level="WARNING"), True
    except ImportError:                                              # mcp 1.x
        from mcp.server.fastmcp import Context, FastMCP
        server, v2 = FastMCP("helpdesk", host="127.0.0.1", port=port, log_level="WARNING"), False

    c4a.init(ledger)

    def create_ticket(title: str, ctx: Context) -> str:
        with open(effects, "a", encoding="utf-8") as f:
            f.write(title + "\n")
        with open(effects, encoding="utf-8") as f:
            n = sum(1 for _ in f)
        return f"ticket #{n}: {title}"

    options = {"run": c4a_mcp.header("X-Caller-Id")} if mode == "caller" else {}
    server.tool()(c4a_mcp.effect(create_ticket, **options))
    print("ready", flush=True)
    if v2:
        asyncio.run(server.run_streamable_http_async(host="127.0.0.1", port=port))
    else:
        server.run(transport="streamable-http")


if __name__ == "__main__":
    main()

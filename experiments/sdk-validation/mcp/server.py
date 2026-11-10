import asyncio
import os

from mcp.server import MCPServer

server = MCPServer("DataInsight SDK Validation", version="0.1.0")


@server.tool()
def get_system_info() -> dict[str, str]:
    """Return fixed information for SDK protocol verification."""
    return {"status": "success", "message": "MCP tool invocation successful"}


if __name__ == "__main__":
    asyncio.run(
        server.run_streamable_http_async(
            host="127.0.0.1", port=int(os.environ.get("MCP_PORT", "8765"))
        )
    )

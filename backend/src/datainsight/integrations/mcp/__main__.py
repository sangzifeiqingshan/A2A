import asyncio

from datainsight.integrations.mcp.server import run_server

if __name__ == "__main__":
    asyncio.run(run_server())

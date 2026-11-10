import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def wait_http(url: str, path: str = "/") -> None:
    async with httpx.AsyncClient(trust_env=False) as client:
        for _ in range(100):
            try:
                response = await client.get(url + path)
                if response.status_code < 500:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
    raise RuntimeError(f"Server did not start: {url}{path}")


@pytest.fixture(scope="module")
def services():
    mcp_port, a2a_port = free_port(), free_port()
    env = os.environ.copy()
    env["MCP_URL"] = f"http://127.0.0.1:{mcp_port}/mcp"
    mcp_env = {**env, "MCP_PORT": str(mcp_port)}
    a2a_env = {**env, "A2A_PORT": str(a2a_port)}
    mcp_proc = subprocess.Popen(
        [sys.executable, str(ROOT / "mcp" / "server.py")],
        cwd=ROOT,
        env=mcp_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    a2a_proc = None
    try:
        asyncio.run(wait_http(env["MCP_URL"]))
        # Agent uses the selected test port so parallel local runs do not collide.
        a2a_env["A2A_PORT"] = str(a2a_port)
        a2a_proc = subprocess.Popen(
            [sys.executable, str(ROOT / "a2a" / "agent.py")],
            cwd=ROOT,
            env=a2a_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        asyncio.run(wait_http(f"http://127.0.0.1:{a2a_port}", "/.well-known/agent-card.json"))
        yield f"http://127.0.0.1:{a2a_port}", env["MCP_URL"]
    finally:
        for process in (a2a_proc, mcp_proc):
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def test_mcp_discovery_and_tool_invocation(services):
    _, mcp_url = services

    async def run():
        from mcp import Client

        async with Client(mcp_url) as client:
            tools = await client.list_tools()
            assert any(tool.name == "get_system_info" for tool in tools.tools)
            tool = next(tool for tool in tools.tools if tool.name == "get_system_info")
            assert tool.input_schema["type"] == "object"
            result = await client.call_tool(tool.name, {})
            assert result.structured_content == {
                "status": "success",
                "message": "MCP tool invocation successful",
            }

    asyncio.run(run())


def test_a2a_card_discovery_and_message(services):
    a2a_url, _ = services

    async def run():
        from a2a.client import A2ACardResolver, ClientConfig, create_client
        from a2a.helpers import new_text_message
        from a2a.types import Role, SendMessageRequest

        async with httpx.AsyncClient(trust_env=False) as http_client:
            card = await A2ACardResolver(http_client, a2a_url).get_agent_card()
        a2a_http = httpx.AsyncClient(trust_env=False)
        client = await create_client(
            agent=card,
            client_config=ClientConfig(streaming=False, httpx_client=a2a_http),
        )
        try:
            request = SendMessageRequest(
                message=new_text_message("verify through official protocols", role=Role.ROLE_USER)
            )
            responses = [response async for response in client.send_message(request)]
            assert responses
            assert "MCP tool invocation successful" in str(responses[-1])
        finally:
            await client.close()

    asyncio.run(run())


def test_unknown_a2a_method_returns_protocol_error(services):
    a2a_url, _ = services

    async def run():
        async with httpx.AsyncClient(trust_env=False) as client:
            response = await client.post(a2a_url, json={"jsonrpc": "2.0", "id": "bad", "method": "invalid"})
        assert response.status_code == 200
        assert "error" in response.json()

    asyncio.run(run())

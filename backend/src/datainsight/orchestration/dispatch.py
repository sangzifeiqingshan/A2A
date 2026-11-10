"""Parallel A2A dispatch to discovered Agents."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers import new_text_message
from a2a.types import Role, SendMessageRequest

from datainsight.orchestration.planner import AgentTask
from datainsight.orchestration.registry import DiscoveredAgent


def _failure_payload(value: Any) -> dict[str, Any] | None:
    """The Agent publishes a sanitised failure artifact so the caller learns the stage."""
    if isinstance(value, (tuple, list)):
        for item in value:
            found = _failure_payload(item)
            if found is not None:
                return found
        return None
    if hasattr(value, "HasField") and "task" in value.DESCRIPTOR.fields_by_name:
        if value.HasField("task"):
            return _failure_payload(value.task)
    for artifact in getattr(value, "artifacts", ()):
        for part in artifact.parts:
            text = getattr(part, "text", "")
            if not text:
                continue
            try:
                data = json.loads(text)
            except (TypeError, ValueError):
                continue
            if isinstance(data, dict) and data.get("status") == "failed":
                return data
    return None


def _artifact_payload(value: Any) -> dict[str, Any] | None:
    if isinstance(value, (tuple, list)):
        for item in value:
            found = _artifact_payload(item)
            if found is not None:
                return found
        return None
    # SDK 1.3 transports yield protobuf StreamResponse wrapping the task.
    if hasattr(value, "HasField") and "task" in value.DESCRIPTOR.fields_by_name:
        if value.HasField("task"):
            return _artifact_payload(value.task)
    for artifact in getattr(value, "artifacts", ()):
        for part in artifact.parts:
            if getattr(part, "text", ""):
                data = json.loads(part.text)
                if isinstance(data, dict) and "columns" in data and "rows" in data:
                    return data
    return None


async def dispatch(
    agent: DiscoveredAgent, task: AgentTask, correlation_id: str, timeout: float = 110.0
) -> dict[str, Any]:
    started = time.monotonic()
    transport = httpx.AsyncClient(trust_env=False, timeout=timeout + 5)
    client = None
    try:
        client = await create_client(
            agent=agent.card, client_config=ClientConfig(streaming=False, httpx_client=transport)
        )
        request = SendMessageRequest(
            message=new_text_message(
                json.dumps(
                    {"question": task.question, "correlation_id": correlation_id},
                    ensure_ascii=False,
                ),
                role=Role.ROLE_USER,
            )
        )
        output = None
        failure: dict[str, Any] | None = None
        stream = client.send_message(request)
        async with asyncio.timeout(timeout):
            try:
                async for response in stream:
                    found = _artifact_payload(response)
                    if found is not None:
                        output = found
                    if failure is None:
                        failure = _failure_payload(response)
            finally:
                # Close the async generator so cancellation cannot leave the HTTP call open.
                closer = getattr(stream, "aclose", None)
                if closer is not None:
                    try:
                        await closer()
                    except Exception:
                        pass
        if output is None:
            return {
                "agent": agent.key,
                "name": agent.name,
                "status": "failed",
                "error_code": str((failure or {}).get("error_code") or "AGENT_EMPTY_RESULT"),
                "stage": str((failure or {}).get("stage") or "unknown"),
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "task": task.question,
                "reason": task.reason,
            }
        return {
            "agent": agent.key,
            "name": agent.name,
            "url": agent.url,
            "status": "completed",
            "result": output,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "task": task.question,
            "reason": task.reason,
        }
    except TimeoutError:
        code = "AGENT_TIMEOUT"
    except Exception:
        code = "AGENT_UNAVAILABLE"
    finally:
        if client is not None:
            await client.close()
        await transport.aclose()
    return {
        "agent": agent.key,
        "name": agent.name,
        "status": "failed",
        "error_code": code,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "task": task.question,
        "reason": task.reason,
    }


async def dispatch_all(
    agents: list[DiscoveredAgent],
    tasks: list[AgentTask],
    correlation_id: str,
    timeout: float = 110.0,
) -> list[dict[str, Any]]:
    """Run the selected Agents in parallel and never wait past one wall-clock budget."""
    index = {agent.key: agent for agent in agents}
    scheduled = [task for task in tasks if task.agent in index]
    futures = [
        asyncio.ensure_future(dispatch(index[task.agent], task, correlation_id, timeout))
        for task in scheduled
    ]
    if not futures:
        return []
    done, pending = await asyncio.wait(futures, timeout=timeout)
    for future in pending:
        future.cancel()
    if pending:
        # Give cancelled calls a chance to run their cleanup (close stream/client/transport).
        await asyncio.gather(*pending, return_exceptions=True)
    results: list[dict[str, Any]] = []
    for task, future in zip(scheduled, futures, strict=True):
        if future in done and not future.cancelled() and future.exception() is None:
            results.append(future.result())
            continue
        results.append(
            {
                "agent": task.agent,
                "name": index[task.agent].name,
                "status": "failed",
                "error_code": "AGENT_TIMEOUT",
                "elapsed_ms": int(timeout * 1000),
                "task": task.question,
                "reason": task.reason,
            }
        )
    return results

"""Official A2A business agents. Each profile is served as an independent Agent."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any
from urllib.parse import urlsplit

from a2a.helpers import get_message_text, new_task_from_user_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import TaskState
from mcp import Client

from datainsight.agents.intelligent import DataUnavailable, run_analysis
from datainsight.agents.profiles import AgentProfile, get_profile
from datainsight.integrations.llm.client import ModelUnavailable

_log = logging.getLogger("datainsight.a2a.analysis")
_SAFE_CODES = frozenset(
    {
        "DATA_QUERY_FAILED",
        "DATA_RESPONSE_INVALID",
        "MCP_DISCOVERY_FAILED",
        "MCP_TOOL_UNAVAILABLE",
        "ANALYSIS_BUDGET_EXCEEDED",
        "TOOL_BUDGET_EXCEEDED",
        "MODEL_NOT_CONFIGURED",
        "MODEL_CONFIGURATION_INVALID",
        "MODEL_PROVIDER_UNSUPPORTED",
        "MODEL_UNAVAILABLE",
        "MODEL_TIMEOUT",
        "MODEL_RATE_LIMITED",
        "MODEL_SERVICE_ERROR",
        "MODEL_CONNECTION_FAILED",
        "MODEL_RESPONSE_INVALID",
        "MODEL_REPORT_INVALID",
        "MODEL_TOOL_ARGUMENTS_INVALID",
        "MODEL_TOOL_LIMIT",
    }
)


def _safe_failure_codes(exc: BaseException) -> list[str]:
    if isinstance(exc, BaseExceptionGroup):
        return [code for leaf in exc.exceptions for code in _safe_failure_codes(leaf)]
    if isinstance(exc, (DataUnavailable, ModelUnavailable)):
        code = str(exc)
        if code in _SAFE_CODES:
            return [code]
    return []


_STAGE_BY_CODE = {
    "MCP_DISCOVERY_FAILED": "discovery",
    "MCP_TOOL_UNAVAILABLE": "discovery",
    "DATA_QUERY_FAILED": "tool_loop",
    "DATA_RESPONSE_INVALID": "tool_loop",
    "TOOL_BUDGET_EXCEEDED": "tool_loop",
    "ANALYSIS_BUDGET_EXCEEDED": "analysis_budget",
    "MODEL_REPORT_INVALID": "report",
    "MODEL_TOOL_ARGUMENTS_INVALID": "model",
}


def _failure_stage(codes: list[str]) -> str:
    for code in codes:
        if code in _STAGE_BY_CODE:
            return _STAGE_BY_CODE[code]
        if code.startswith("MODEL_"):
            return "model"
    return "unknown"


def local_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Demo protocol endpoints must be trusted loopback HTTP URLs")
    return value


class BusinessExecutor(AgentExecutor):
    def __init__(self, profile: AgentProfile | str | None = None) -> None:
        key = profile if isinstance(profile, str) else getattr(profile, "key", None)
        self.profile = get_profile(key)

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task or new_task_from_user_message(context.message)
        if context.current_task is None:
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.update_status(TaskState.TASK_STATE_WORKING)
        try:
            request = json.loads(get_message_text(context.message))
            question = str(request["question"])
            correlation_id = str(request.get("correlation_id", ""))[:128]
            url = local_url(os.environ.get("MCP_URL", "http://127.0.0.1:8765/mcp"))
            async with asyncio.timeout(150):
                async with Client(url) as client:
                    output = await run_analysis(client, question, correlation_id, self.profile)
            await updater.add_artifact(
                parts=[
                    new_text_part(
                        text=json.dumps(output, ensure_ascii=False), media_type="application/json"
                    )
                ]
            )
            await updater.update_status(TaskState.TASK_STATE_COMPLETED)
        except Exception as exc:
            # Do not propagate backend/DB/URL exception text into protocol responses.
            codes = _safe_failure_codes(exc)
            stage = _failure_stage(codes)
            _log.warning(
                "analysis_failed agent=%s exception=%s codes=%s stage=%s",
                self.profile.key,
                type(exc).__name__,
                ",".join(codes) or "UNCLASSIFIED",
                stage,
            )
            try:
                await updater.add_artifact(
                    parts=[
                        new_text_part(
                            text=json.dumps(
                                {
                                    "status": "failed",
                                    "agent": self.profile.key,
                                    "error_code": codes[0] if codes else "AGENT_FAILED",
                                    "stage": stage,
                                    "retryable": False,
                                },
                                ensure_ascii=False,
                            ),
                            media_type="application/json",
                        )
                    ]
                )
            except Exception:
                # The status update below is the minimum contract; never mask the failure.
                pass
            await updater.update_status(TaskState.TASK_STATE_FAILED)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        if context.current_task is not None:
            updater = TaskUpdater(
                event_queue, context.current_task.id, context.current_task.context_id
            )
            await updater.update_status(TaskState.TASK_STATE_CANCELED)


def build_card(profile: AgentProfile, host: str, port: int) -> Any:
    from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill

    return AgentCard(
        name=profile.name,
        description=profile.description,
        version="0.2.0",
        default_input_modes=["text/plain"],
        default_output_modes=["application/json"],
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[
            AgentInterface(
                protocol_binding="JSONRPC", url=f"http://{host}:{port}", protocol_version="1.0"
            )
        ],
        skills=[
            AgentSkill(
                id=profile.skill_id,
                name=profile.title,
                description=profile.description,
                tags=["analytics", profile.key],
                input_modes=["text/plain"],
                output_modes=["application/json"],
            )
        ],
    )


async def run_server(
    profile_key: str | None = None, host: str = "127.0.0.1", port: int | None = None
) -> None:
    import uvicorn
    from a2a.server.request_handlers import DefaultRequestHandler
    from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
    from a2a.server.tasks import InMemoryTaskStore
    from starlette.applications import Starlette

    from datainsight.core.config import get_settings
    from datainsight.core.logging import configure_logging

    configure_logging(get_settings().log_level)
    profile = get_profile(profile_key or os.environ.get("AGENT_PROFILE"))
    port = port or int(os.environ.get("A2A_PORT", profile.default_port))
    card = build_card(profile, host, port)
    handler = DefaultRequestHandler(
        agent_executor=BusinessExecutor(profile), task_store=InMemoryTaskStore(), agent_card=card
    )
    app = Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")])
    await uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning")).serve()

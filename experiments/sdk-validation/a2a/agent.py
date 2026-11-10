import asyncio
import os

from a2a.helpers import get_message_text, new_task_from_user_message, new_text_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import TaskState
from mcp import Client


class ValidationExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task or new_task_from_user_message(context.message)
        if context.current_task is None:
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.update_status(TaskState.TASK_STATE_WORKING)
        async with Client(os.environ["MCP_URL"]) as client:
            tools = await client.list_tools()
            if not any(tool.name == "get_system_info" for tool in tools.tools):
                raise RuntimeError("get_system_info tool was not discovered")
            result = await client.call_tool("get_system_info", {})
        text = str(result.structured_content)
        await updater.add_artifact(parts=[new_text_part(text=text, media_type="text/plain")])
        await updater.update_status(
            TaskState.TASK_STATE_COMPLETED,
            message=new_text_message(f"MCP result for {get_message_text(context.message)!r}: {text}"),
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("Cancellation is outside this minimal SDK verification.")


async def run() -> None:
    from starlette.applications import Starlette
    import uvicorn

    from a2a.server.request_handlers import DefaultRequestHandler
    from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
    from a2a.server.tasks import InMemoryTaskStore
    from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill

    card = AgentCard(
        name="DataInsight SDK Validation Agent",
        description="Calls the official MCP client from an A2A task.",
        version="0.1.0",
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        capabilities=AgentCapabilities(streaming=True),
        supported_interfaces=[
                AgentInterface(
                    protocol_binding="JSONRPC",
                    url=f"http://127.0.0.1:{os.environ.get('A2A_PORT', '8766')}",
                    protocol_version="1.0",
                )
        ],
        skills=[
            AgentSkill(
                id="mcp-bridge",
                name="MCP bridge validation",
                description="Discovers and calls the validation MCP tool.",
                input_modes=["text/plain"],
                output_modes=["text/plain"],
                tags=["validation"],
            )
        ],
    )
    handler = DefaultRequestHandler(
        agent_executor=ValidationExecutor(), task_store=InMemoryTaskStore(), agent_card=card
    )
    app = Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")])
    config = uvicorn.Config(
        app, host="127.0.0.1", port=int(os.environ.get("A2A_PORT", "8766")), log_level="warning"
    )
    await uvicorn.Server(config).serve()


if __name__ == "__main__":
    asyncio.run(run())

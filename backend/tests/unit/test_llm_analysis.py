"""Offline provider/tool simulations; not evidence of a real model call."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from datainsight.agents import intelligent
from datainsight.core.config import Settings
from datainsight.integrations.llm.client import ModelGateway, ModelUnavailable
from datainsight.integrations.mcp.server import validate_readonly_sql


def configuration(**overrides):
    return Settings(
        _env_file=None, OPENAI_API_KEY="test-only-key", OPENAI_MODEL="test-model", **overrides
    )


class ToolClient:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    async def list_tools(self):
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="execute_readonly_sql",
                    description="Query",
                    input_schema={"type": "object"},
                )
            ]
        )

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return SimpleNamespace(
            is_error=self.fail,
            structured_content={
                "columns": ["category", "sales"],
                "rows": [["A", 10]],
                "row_count": 1,
            },
        )


def call(sql="SELECT category, SUM(total_amount) AS sales FROM orders GROUP BY category"):
    return {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "call-1",
                "type": "function",
                "function": {"name": "execute_readonly_sql", "arguments": json.dumps({"sql": sql})},
            }
        ],
    }


def final():
    return {
        "role": "assistant",
        "content": json.dumps(
            {
                "summary": "Observed sales",
                "facts": ["Sales 10"],
                "hypotheses": [],
                "limitations": ["Synthetic"],
                "data_range": "available rows",
            }
        ),
    }


def fake_gateway(monkeypatch, responses):
    gateway = SimpleNamespace(
        complete=AsyncMock(side_effect=responses), close=AsyncMock(), settings=configuration()
    )
    monkeypatch.setattr(intelligent, "ModelGateway", lambda: gateway)
    return gateway


@pytest.mark.asyncio
async def test_multi_tool_loop_returns_real_results_to_model(monkeypatch):
    gateway = fake_gateway(monkeypatch, [call(), call(), final()])
    client = ToolClient()
    result = await intelligent.run_analysis(client, "sales and refunds", "cid")
    assert len(client.calls) == 2
    assert result["rows"] == [["A", 10]]
    assert len(result["datasets"]) == 2
    assert result["charts"][0]["series"][0]["data"] == [10]
    assert result["provenance"]["mode"] == "LLM_MODE"
    assert result["provenance"]["model_calls"] == 3
    sent = gateway.complete.call_args_list[-1].args[0]
    assert any(
        m["role"] == "tool" and json.loads(m["content"])["rows"] == [["A", 10]] for m in sent
    )


@pytest.mark.asyncio
async def test_model_failure_falls_back_with_explicit_mode(monkeypatch):
    fake_gateway(monkeypatch, [ModelUnavailable("MODEL_UNAVAILABLE")])
    result = await intelligent.run_analysis(ToolClient(), "品类销售", "cid")
    assert result["provenance"]["mode"] == "RULE_FALLBACK_MODE"
    assert result["provenance"]["model_used"] is False


@pytest.mark.asyncio
async def test_data_failure_never_falls_back(monkeypatch):
    gateway = fake_gateway(monkeypatch, [call(), final()])
    client = ToolClient(fail=True)
    with pytest.raises(intelligent.DataUnavailable):
        await intelligent.run_analysis(client, "品类销售", "cid")
    assert len(client.calls) == 1
    assert gateway.complete.await_count == 1


@pytest.mark.asyncio
async def test_mcp_timeout_never_falls_back(monkeypatch):
    fake_gateway(monkeypatch, [call(), final()])
    client = ToolClient()
    client.call_tool = AsyncMock(side_effect=TimeoutError("private endpoint"))
    with pytest.raises(intelligent.DataUnavailable, match="DATA_QUERY_FAILED"):
        await intelligent.run_analysis(client, "品类销售", "cid")
    assert client.call_tool.await_count == 1


@pytest.mark.asyncio
async def test_discovery_timeout_never_falls_back(monkeypatch):
    fake_gateway(monkeypatch, [call(), final()])
    client = ToolClient()
    client.list_tools = AsyncMock(side_effect=TimeoutError("private endpoint"))
    with pytest.raises(intelligent.DataUnavailable, match="MCP_DISCOVERY_FAILED"):
        await intelligent.run_analysis(client, "品类销售", "cid")
    assert not client.calls


@pytest.mark.asyncio
async def test_total_budget_during_mcp_never_falls_back(monkeypatch):
    fake_gateway(monkeypatch, [call(), final()])
    monkeypatch.setattr(intelligent, "ANALYSIS_BUDGET_SECONDS", 0.01)
    client = ToolClient()

    async def delayed(*args):
        await asyncio.sleep(1)

    client.call_tool = AsyncMock(side_effect=delayed)
    with pytest.raises(intelligent.DataUnavailable, match="ANALYSIS_BUDGET_EXCEEDED"):
        await intelligent.run_analysis(client, "品类销售", "cid")
    assert client.call_tool.await_count == 1


@pytest.mark.asyncio
async def test_invalid_model_final_falls_back(monkeypatch):
    fake_gateway(monkeypatch, [{"content": "invented prose"}])
    result = await intelligent.run_analysis(ToolClient(), "品类销售", "cid")
    assert result["provenance"]["mode"] == "RULE_FALLBACK_MODE"


@pytest.mark.asyncio
async def test_invalid_tool_never_executed(monkeypatch):
    message = call()
    message["tool_calls"][0]["function"]["name"] = "delete_records"
    fake_gateway(monkeypatch, [message])
    client = ToolClient()
    result = await intelligent.run_analysis(client, "品类销售", "cid")
    assert len(client.calls) == 1  # only the explicit rule fallback query
    assert client.calls[0][0] == "execute_readonly_sql"
    assert result["provenance"]["mode"] == "RULE_FALLBACK_MODE"


@pytest.mark.asyncio
async def test_validation_rejection_is_returned_for_model_correction(monkeypatch):
    gateway = fake_gateway(monkeypatch, [call(), call(), final()])
    client = ToolClient()
    good = await client.call_tool("execute_readonly_sql", {})
    client.calls.clear()
    client.call_tool = AsyncMock(
        side_effect=[
            SimpleNamespace(
                is_error=False,
                structured_content={"error_code": "QUERY_REJECTED", "retryable": True},
            ),
            good,
        ]
    )
    result = await intelligent.run_analysis(client, "sales", "cid")
    assert result["provenance"]["mode"] == "LLM_MODE"
    assert result["provenance"]["tools"][0]["status"] == "rejected"
    assert result["provenance"]["tools"][1]["status"] == "completed"
    assert len(result["datasets"]) == 1
    assert "QUERY_REJECTED" in gateway.complete.call_args_list[-1].args[0][3]["content"]


@pytest.mark.asyncio
async def test_mcp_validation_failure_never_reaches_database(monkeypatch):
    # Import module explicitly because the package exports its server instance.
    import importlib

    module = importlib.import_module("datainsight.integrations.mcp.server")
    execute = AsyncMock()
    monkeypatch.setattr(module.asyncio, "to_thread", execute)
    result = await module.execute_readonly_sql("DELETE FROM orders")
    assert result == {"error_code": "QUERY_REJECTED", "retryable": True}
    execute.assert_not_called()


@pytest.mark.asyncio
async def test_rejected_calls_count_toward_six_call_budget(monkeypatch):
    six_calls = call()
    six_calls["tool_calls"] = [dict(six_calls["tool_calls"][0], id=f"call-{i}") for i in range(6)]
    fake_gateway(monkeypatch, [six_calls, call()])
    client = ToolClient()
    client.call_tool = AsyncMock(
        return_value=SimpleNamespace(
            is_error=False, structured_content={"error_code": "QUERY_REJECTED", "retryable": True}
        )
    )
    with pytest.raises(intelligent.DataUnavailable, match="TOOL_BUDGET_EXCEEDED"):
        await intelligent.run_analysis(client, "sales", "cid")
    assert client.call_tool.await_count == 6


@pytest.mark.asyncio
async def test_only_rejections_cannot_produce_llm_success(monkeypatch):
    fake_gateway(monkeypatch, [call(), final()])
    client = ToolClient()
    good = await client.call_tool("execute_readonly_sql", {})
    client.call_tool = AsyncMock(
        side_effect=[
            SimpleNamespace(
                is_error=False,
                structured_content={"error_code": "QUERY_REJECTED", "retryable": True},
            ),
            good,
        ]
    )
    output = await intelligent.run_analysis(client, "品类销售", "cid")
    assert output["provenance"]["mode"] == "RULE_FALLBACK_MODE"
    assert output["provenance"]["model_used"] is False
    assert output["provenance"]["previous_model_tools"][0]["status"] == "rejected"
    assert client.call_tool.await_count == 2


def test_nested_failure_diagnostics_only_allow_known_codes():
    from datainsight.integrations.a2a.server import _safe_failure_codes

    errors = ExceptionGroup(
        "secret outer text",
        [
            intelligent.DataUnavailable("DATA_QUERY_FAILED"),
            ExceptionGroup(
                "private nested",
                [
                    ModelUnavailable("MODEL_UNAVAILABLE"),
                    intelligent.DataUnavailable("secret-key-and-sql"),
                    ValueError("private password"),
                ],
            ),
        ],
    )
    assert _safe_failure_codes(errors) == ["DATA_QUERY_FAILED", "MODEL_UNAVAILABLE"]


def test_missing_key_rejected_without_secret():
    with pytest.raises(ModelUnavailable, match="MODEL_NOT_CONFIGURED"):
        ModelGateway(Settings(_env_file=None, OPENAI_API_KEY="", OPENAI_MODEL="x"))


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [TimeoutError("secret-value"), RuntimeError("secret-value")])
async def test_provider_failures_redacted(failure, caplog):
    gateway = ModelGateway(configuration())
    gateway.client.chat.completions.create = AsyncMock(side_effect=failure)
    with pytest.raises(ModelUnavailable) as caught:
        await gateway.complete([], [])
    assert "secret-value" not in str(caught.value)
    assert "secret-value" not in caplog.text
    await gateway.close()


@pytest.mark.asyncio
async def test_gateway_normal_and_invalid_response():
    gateway = ModelGateway(configuration())
    message = SimpleNamespace(model_dump=lambda **kwargs: {"role": "assistant", "content": "{}"})
    gateway.client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(choices=[SimpleNamespace(message=message)])
    )
    assert (await gateway.complete([], []))["content"] == "{}"
    gateway.client.chat.completions.create = AsyncMock(return_value=SimpleNamespace(choices=[]))
    with pytest.raises(ModelUnavailable, match="MODEL_RESPONSE_INVALID"):
        await gateway.complete([], [])
    await gateway.close()


def test_insecure_external_endpoint_rejected():
    with pytest.raises(ModelUnavailable, match="CONFIGURATION_INVALID"):
        ModelGateway(configuration(OPENAI_BASE_URL="http://example.com/v1"))


def test_mysql_date_format_monthly_range_aggregation():
    sql = validate_readonly_sql(
        "SELECT DATE_FORMAT(ordered_at, '%Y-%m') AS month, "
        "SUM(total_amount) AS sales FROM orders "
        "WHERE status IN ('paid','completed') AND ordered_at >= '2026-05-05' "
        "AND ordered_at < '2026-11-06' "
        "GROUP BY DATE_FORMAT(ordered_at, '%Y-%m') ORDER BY month"
    )
    assert "DATE_FORMAT" in sql
    assert "LIMIT 200" in sql


def test_mysql_date_format_tokens_are_not_treated_as_parameters(monkeypatch):
    from unittest.mock import MagicMock

    from datainsight.integrations.mcp.server import _execute

    cursor = MagicMock()
    cursor.description = [("month",), ("sales",)]
    cursor.fetchmany.return_value = [{"month": "2026-11", "sales": 10}]
    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value = cursor
    monkeypatch.setattr("pymysql.connect", lambda **kwargs: connection)
    statement = "SELECT DATE_FORMAT(ordered_at, '%Y-%m') AS month FROM orders"
    result = _execute(statement, None)
    assert cursor.execute.call_args_list[-1].args == (statement,)
    assert result["rows"] == [["2026-11", 10]]


@pytest.mark.asyncio
async def test_real_http_timeout_becomes_safe_error():
    gateway = ModelGateway(configuration())

    def timeout(request):
        raise httpx.ReadTimeout("private transport error", request=request)

    await gateway.client.close()
    from openai import AsyncOpenAI

    gateway.client = AsyncOpenAI(
        api_key="test-key",
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout)),
    )
    with pytest.raises(ModelUnavailable, match="MODEL_TIMEOUT"):
        await gateway.complete([], [])
    await gateway.close()

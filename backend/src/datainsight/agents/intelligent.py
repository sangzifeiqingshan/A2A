"""Bounded model tool loop. Business datasets only enter through MCP."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from datetime import UTC, datetime
from typing import Any

from datainsight.agents import metrics as metric_rules
from datainsight.agents.business import summarize
from datainsight.agents.profiles import BASE_INSTRUCTIONS, SCHEMA, AgentProfile, get_profile
from datainsight.integrations.llm.client import ModelGateway, ModelUnavailable

log = logging.getLogger("datainsight.agents")
ANALYSIS_BUDGET_SECONDS = 140
MAX_TOOL_ROUNDS = 8
RETRY_WINDOW_SECONDS = 20

INSTRUCTIONS = BASE_INSTRUCTIONS


def system_prompt(profile: AgentProfile) -> str:
    return (
        BASE_INSTRUCTIONS
        + profile.instructions
        + SCHEMA
        + " Current UTC time: "
        + datetime.now(UTC).isoformat()
        + "."
    )


class DataUnavailable(RuntimeError):
    """MCP/data failures must never be disguised as successful fallback."""


_TRANSIENT_MODEL_CODES = frozenset(
    {"MODEL_TIMEOUT", "MODEL_SERVICE_ERROR", "MODEL_CONNECTION_FAILED", "MODEL_RATE_LIMITED"}
)


async def _complete(
    gateway: Any,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    started: float | None = None,
) -> dict[str, Any]:
    """One retry for fast transient failures; a slow timeout keeps the remaining budget."""
    try:
        return await gateway.complete(messages, tools)
    except ModelUnavailable as exc:
        if str(exc) not in _TRANSIENT_MODEL_CODES:
            raise
        if started is not None and time.monotonic() - started > RETRY_WINDOW_SECONDS:
            raise
    await asyncio.sleep(1.5)
    return await gateway.complete(messages, tools)


async def _mcp_call(client: Any, name: str, arguments: dict[str, Any]) -> Any:
    try:
        async with asyncio.timeout(12):
            return await client.call_tool(name, arguments)
    except Exception:
        raise DataUnavailable("DATA_QUERY_FAILED") from None


def _report(message: dict[str, Any], datasets: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        raw = message.get("content", "")
        if not isinstance(raw, str) or len(raw) > 20000:
            raise ValueError
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            raise ValueError
        result = json.loads(raw[start : end + 1])
        if isinstance(result, dict) and isinstance(result.get("report"), dict):
            result = result["report"]
        if not isinstance(result, dict) or not isinstance(result.get("summary"), str):
            raise ValueError
        if not result["summary"].strip():
            raise ValueError
        normalised: dict[str, Any] = {
            "summary": result["summary"][:4000],
            "data_range": str(result.get("data_range", ""))[:2000],
        }
        for key in ("facts", "hypotheses", "limitations", "recommendations"):
            values = result.get(key, [])
            if values is None:
                values = []
            if not isinstance(values, list):
                raise ValueError
            # Drop unusable entries instead of discarding the whole verified analysis.
            normalised[key] = [str(item)[:2000] for item in values if isinstance(item, str)][:20]
        if not datasets:
            raise ValueError
        return normalised
    except (ValueError, TypeError):
        raise ModelUnavailable("MODEL_REPORT_INVALID") from None


def _dataset(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DataUnavailable("DATA_RESPONSE_INVALID")
    columns, rows = value.get("columns"), value.get("rows")
    if (
        not isinstance(columns, list)
        or not columns
        or len(columns) > 30
        or any(not isinstance(c, str) for c in columns)
        or not isinstance(rows, list)
        or len(rows) > 200
        or any(not isinstance(row, list) or len(row) != len(columns) for row in rows)
        or len(json.dumps(value)) > 256000
    ):
        raise DataUnavailable("DATA_RESPONSE_INVALID")
    return value


def _charts(datasets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    charts = []
    for i, data in enumerate(datasets):
        rows = data["rows"]
        if (
            rows
            and len(data["columns"]) > 1
            and all(
                isinstance(r[1], (int, float))
                and not isinstance(r[1], bool)
                and math.isfinite(r[1])
                for r in rows
            )
        ):
            charts.append(
                {
                    "type": "bar",
                    "title": f"查询 {i + 1}：{data['columns'][1]}",
                    "x": [str(r[0]) for r in rows],
                    "series": [{"name": data["columns"][1], "data": [r[1] for r in rows]}],
                }
            )
    return charts


async def _fallback(
    client: Any,
    question: str,
    correlation_id: str,
    reason: str,
    profile: AgentProfile,
    datasets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from datainsight.agents.profiles import fallback_sql

    if datasets:
        # Queries already succeeded: keep the verified data instead of discarding it.
        metrics = metric_rules.agent_metrics(profile.key, datasets)
        highlighted = "；".join(
            f"{item['label']} {item['value']:,.2f}{'%' if item['unit'] == '%' else ''}"
            for item in metrics[:4]
        )
        first = datasets[0]
        return {
            "question": question,
            "summary": (
                f"已完成 {len(datasets)} 次只读查询，模型未能给出结论。"
                f"以下为查询结果直接支持的确定性汇总：{highlighted or '详见数据表'}。"
            ),
            "columns": first["columns"],
            "rows": first["rows"],
            "datasets": datasets,
            "charts": _charts(datasets),
            "findings": [
                f"查询 {index + 1} 返回 {len(data['rows'])} 行"
                for index, data in enumerate(datasets)
            ],
            "facts": [f"{item['label']} = {item['value']:,.2f}" for item in metrics],
            "hypotheses": [],
            "inferences": [],
            "recommendations": [],
            "metrics": metrics,
            "limitations": [
                "模型不可用，本 Agent 未生成解释性结论；表格与指标来自已执行的查询。",
                "合成演示数据；结论仅代表本次查询范围。",
            ],
            "data_range": "以本次已执行查询的筛选条件为准",
            "agent": {
                "key": profile.key,
                "name": profile.title,
                "skill": profile.skill_id,
                "mode": "RULE_FALLBACK_MODE",
            },
            "provenance": {
                "mode": "RULE_FALLBACK_MODE",
                "model_used": False,
                "fallback_reason": reason,
                "datasets_preserved": True,
                "data_source": "synthetic_demo_mysql",
                "protocols": ["A2A official SDK", "MCP official SDK"],
                "correlation_id": correlation_id,
                "tools": [
                    {"name": "execute_readonly_sql", "status": "completed"}
                    for _ in datasets
                ],
            },
            "steps": [
                {"agent": profile.title, "status": "completed", "method": "RULE_FALLBACK_MODE"},
                {"agent": "SQL", "status": "completed", "tool": "execute_readonly_sql"},
            ],
        }

    sql = fallback_sql(profile.key, question)
    result = await _mcp_call(client, "execute_readonly_sql", {"sql": sql})
    if result.is_error or result.structured_content is None:
        raise DataUnavailable("DATA_QUERY_FAILED")
    data = _dataset(result.structured_content)
    kind = "refund" if profile.key == "refund" else "sales"
    output = summarize(question, kind, data, correlation_id)
    output["datasets"] = [
        {**data, "title": f"{profile.title}查询 1", "evidence_id": f"{profile.key}-1"}
    ]
    output["metrics"] = metric_rules.agent_metrics(profile.key, output["datasets"])
    output["agent"] = {
        "key": profile.key,
        "name": profile.title,
        "skill": profile.skill_id,
        "mode": "RULE_FALLBACK_MODE",
    }
    output["provenance"].update(
        {
            "mode": "RULE_FALLBACK_MODE",
            "fallback_reason": reason,
            "tools": [{"name": "execute_readonly_sql", "status": "completed", "sql": sql}],
        }
    )
    output["question"] = question
    output["limitations"] = [
        "模型不可用，已降级为规则支持的单一查询；未完成该 Agent 的全部分析要求。",
        "合成演示数据；结论仅代表本次查询范围。",
    ]
    return output


async def run_analysis(
    client: Any, question: str, correlation_id: str, profile: AgentProfile | str | None = None
) -> dict[str, Any]:
    if not question.strip() or len(question) > 2000:
        raise ValueError("QUESTION_INVALID")
    key = profile if isinstance(profile, str) else getattr(profile, "key", None)
    agent_profile = get_profile(key)
    gateway = None
    agent_started = time.monotonic()
    datasets: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []
    model_calls = 0
    model_attempts = 0
    try:
        gateway = ModelGateway()
        try:
            async with asyncio.timeout(12):
                discovered = await client.list_tools()
        except Exception:
            raise DataUnavailable("MCP_DISCOVERY_FAILED") from None
        tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "Read-only business query",
                    "parameters": t.input_schema,
                },
            }
            for t in discovered.tools
            if t.name == "execute_readonly_sql"
        ]
        if not tools:
            raise DataUnavailable("MCP_TOOL_UNAVAILABLE")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt(agent_profile)},
            {"role": "user", "content": question},
        ]
        async with asyncio.timeout(ANALYSIS_BUDGET_SECONDS):
            # Six tool calls plus one forced final answer, with an unchanged total deadline.
            stop_tools = False
            for _ in range(MAX_TOOL_ROUNDS):
                model_attempts += 1
                message = await _complete(
                    gateway, messages, [] if stop_tools else tools, agent_started
                )
                model_calls += 1
                calls = message.get("tool_calls") or []
                if not calls:
                    report = _report(message, datasets)
                    first = datasets[0]
                    return {
                        "question": question,
                        "agent": {
                            "key": agent_profile.key,
                            "name": agent_profile.title,
                            "skill": agent_profile.skill_id,
                            "mode": "LLM_MODE",
                        },
                        "summary": report["summary"],
                        "columns": first["columns"],
                        "rows": first["rows"],
                        "datasets": datasets,
                        "charts": _charts(datasets),
                        "findings": report["facts"],
                        "facts": report["facts"],
                        "hypotheses": report["hypotheses"],
                        "inferences": report["hypotheses"],
                        "recommendations": report["recommendations"],
                        "metrics": metric_rules.agent_metrics(agent_profile.key, datasets),
                        "limitations": report["limitations"]
                        + [
                            "合成演示数据；结论仅代表本次查询范围。",
                            "模型解释不等于因果证据；日期及指标口径以实际查询为准。",
                        ],
                        "data_range": str(report.get("data_range", "以实际查询筛选为准"))[:2000],
                        "provenance": {
                            "mode": "LLM_MODE",
                            "model_used": True,
                            "model": getattr(gateway, "model", "")
                            or gateway.settings.openai_model,
                            "provider": gateway.settings.llm_provider,
                            "data_source": "synthetic_demo_mysql",
                            "model_calls": model_calls,
                            "model_attempts": model_attempts,
                            "correlation_id": correlation_id,
                            "tools": trace,
                            "protocols": ["A2A official SDK", "MCP official SDK"],
                        },
                        "steps": [
                            {
                                "agent": agent_profile.title,
                                "status": "completed",
                                "method": "LLM",
                                "detail": "通过 MCP 查询经营数据并由模型生成结论",
                            },
                            {"agent": "SQL", "status": "completed", "tool": "execute_readonly_sql"},
                        ],
                    }
                if len(calls) > 6 or len(trace) + len(calls) > 6:
                    # Budget spent. With usable data we close the tool channel and force a
                    # data-only answer; with no data at all the Agent must fail honestly.
                    if stop_tools or not datasets:
                        raise DataUnavailable("TOOL_BUDGET_EXCEEDED")
                    messages.append(message)
                    for call in calls:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.get("id", ""),
                                "content": json.dumps(
                                    {
                                        "error_code": "TOOL_BUDGET_EXCEEDED",
                                        "retryable": False,
                                        "hint": "查询预算已用完，请基于已有结果直接输出报告。",
                                    },
                                    ensure_ascii=False,
                                ),
                            }
                        )
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "查询预算已用完，不能再调用任何工具。请仅基于已经返回的数据，"
                                "立即输出约定的 JSON 报告，并在 limitations 中说明未完成的部分。"
                            ),
                        }
                    )
                    stop_tools = True
                    continue
                messages.append(message)
                for call in calls:
                    try:
                        if not isinstance(call.get("id"), str) or not call["id"]:
                            raise ValueError
                        function = call["function"]
                        args = json.loads(function["arguments"])
                        if function["name"] != "execute_readonly_sql":
                            raise ValueError
                        if not isinstance(args, dict) or set(args) != {"sql"}:
                            raise ValueError
                        if not isinstance(args["sql"], str) or len(args["sql"]) > 10000:
                            raise ValueError
                    except (ValueError, KeyError, TypeError):
                        raise ModelUnavailable("MODEL_TOOL_ARGUMENTS_INVALID") from None
                    result = await _mcp_call(client, "execute_readonly_sql", args)
                    if result.is_error or result.structured_content is None:
                        raise DataUnavailable("DATA_QUERY_FAILED")
                    if result.structured_content == {
                        "error_code": "QUERY_REJECTED",
                        "retryable": True,
                    }:
                        trace.append(
                            {
                                "name": "execute_readonly_sql",
                                "status": "rejected",
                                "error_code": "QUERY_REJECTED",
                            }
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call["id"],
                                "content": json.dumps(result.structured_content),
                            }
                        )
                        continue
                    data = _dataset(result.structured_content)
                    data = {
                        **data,
                        "title": f"MCP 查询 {len(datasets) + 1}",
                        "evidence_id": f"{agent_profile.key}-{len(datasets) + 1}",
                    }
                    datasets.append(data)
                    trace.append(
                        {
                            "name": "execute_readonly_sql",
                            "sql": args["sql"],
                            "status": "completed",
                            "rows": len(data["rows"]),
                        }
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": json.dumps(data, ensure_ascii=False),
                        }
                    )
            raise DataUnavailable("TOOL_BUDGET_EXCEEDED")
    except TimeoutError:
        # The total budget may expire during a tool: never disguise this as model fallback.
        raise DataUnavailable("ANALYSIS_BUDGET_EXCEEDED") from None
    except ModelUnavailable as exc:
        if len(trace) >= 6 and not datasets:
            raise DataUnavailable("TOOL_BUDGET_EXCEEDED") from None
        reason = str(exc)
        log.warning(
            "agent_fallback agent=%s code=%s datasets=%s", agent_profile.key, reason, len(datasets)
        )
        output = await _fallback(client, question, correlation_id, reason, agent_profile, datasets)
        output["provenance"].update(
            {
                "model_calls": model_calls,
                "model_attempts": model_attempts,
                "previous_model_tools": trace,
            }
        )
        return output
    finally:
        if gateway is not None:
            await gateway.close()

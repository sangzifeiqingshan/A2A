"""Multi-Agent orchestrator: discover, plan, dispatch in parallel, merge, report."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from datainsight.agents import metrics as metric_rules
from datainsight.agents.profiles import get_profile
from datainsight.integrations.llm.client import ModelGateway, ModelUnavailable
from datainsight.orchestration.dispatch import _artifact_payload, dispatch_all  # noqa: F401
from datainsight.orchestration.planner import AgentTask, Plan, plan_tasks
from datainsight.orchestration.registry import discover_agents

ORCHESTRATION_BUDGET_SECONDS = 250
SYNTHESIS_TIMEOUT_SECONDS = 45
DISPATCH_TIMEOUT_SECONDS = 100.0
SYNTHESIS_RESERVE_SECONDS = 45.0
RETRY_MIN_REMAINING_SECONDS = 55.0
MAX_DATASETS = 6
MAX_CHARTS = 8
PER_AGENT_DATASET_QUOTA = 2
PER_AGENT_CHART_QUOTA = 3
SYNTHESIS_INSTRUCTIONS = (
    "You are the lead analyst of a multi-Agent team. You receive each specialist Agent's "
    "verified findings plus deterministically computed metrics. Write the final Chinese report. "
    "Use ONLY the supplied numbers and Agent statements; never invent values, products, periods "
    "or causes. Cite the metric value when you use it. Distinguish measured facts from possible "
    "explanations. Mention which Agents contributed and what was not covered. "
    "The supplied metrics are authoritative: if refund_amount_rate is present use that exact "
    "value and never introduce a second refund ratio. "
    "Answer the question that was asked: when it asks for a breakdown by a dimension "
    "(for example channel or category), name the top groups with their values instead of "
    "reporting only the total. "
    "If you mention a date range, copy the supplied data_range verbatim; never infer or "
    "round period boundaries yourself. "
    "Return ONLY JSON: {\"summary\": string (<=600 chars), \"takeaways\": [string] (<=6), "
    "\"limitations\": [string] (<=5)}."
)


class AnalysisUnavailableError(RuntimeError):
    """Safe error for the platform API; contains no backend exception details."""


def _merge_unique(values: list[str], limit: int) -> list[str]:
    seen: set[str] = set()
    merged: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        merged.append(text[:2000])
        if len(merged) >= limit:
            break
    return merged


def _agent_title(key: str) -> str:
    return get_profile(key).title


def execution_status(dispatched: list[dict[str, Any]]) -> str:
    """Execution completeness, independent from whether a model or rules answered."""
    if not dispatched:
        return "failed"
    completed = sum(1 for item in dispatched if item.get("status") == "completed")
    if completed == len(dispatched):
        return "completed"
    return "partial" if completed else "failed"


def _mode(plan: Plan, dispatched: list[dict[str, Any]], synthesized: bool) -> tuple[str, str]:
    modes = {
        str(item.get("result", {}).get("provenance", {}).get("mode", "UNKNOWN"))
        for item in dispatched
        if item["status"] == "completed"
    }
    if modes == {"LLM_MODE"} and plan.mode == "LLM_PLANNER" and synthesized:
        return "MULTI_AGENT_LLM_MODE", "模型规划 + 多 Agent 模型分析 + 模型汇总"
    if modes and modes <= {"RULE_FALLBACK_MODE"}:
        return "MULTI_AGENT_RULE_MODE", "模型不可用，全部 Agent 走规则降级"
    return "MULTI_AGENT_MIXED_MODE", "部分环节使用规则降级，详见各 Agent 模式"


def _deterministic_summary(
    question: str, dispatched: list[dict[str, Any]], metrics: list[dict[str, Any]]
) -> str:
    parts = [f"针对“{question}”，已完成 {len(dispatched)} 个 Agent 的并行查询。"]
    pieces = []
    for item in dispatched:
        result = item.get("result", {})
        summary = str(result.get("summary", "")).strip()
        if summary:
            pieces.append(f"{_agent_title(item['agent'])}：{summary}")
    parts.extend(pieces)
    highlighted = [
        f"{metric['label']} {metric['value']:,.2f}{'%' if metric['unit'] == '%' else ''}"
        for metric in metrics[:4]
    ]
    if highlighted:
        parts.append("确定性指标：" + "；".join(highlighted) + "。")
    return " ".join(parts)[:16000]


def _is_date_series(labels: Any) -> bool:
    if not isinstance(labels, list) or len(labels) < 2:
        return False
    return all(
        len(str(label)) >= 7 and str(label)[:4].isdigit() and str(label)[4] in "-/"
        for label in labels
    )



def _rank(item: dict[str, Any]) -> int:
    """3 = model analysis, 2 = rule fallback with data, 1 = no result."""
    if item.get("status") != "completed":
        return 1
    mode = str((item.get("result") or {}).get("provenance", {}).get("mode", ""))
    return 3 if mode == "LLM_MODE" else 2


def _needs_retry(item: dict[str, Any]) -> bool:
    return _rank(item) < 3


async def _retry_degraded_agents(
    agents: list[Any],
    dispatched: list[dict[str, Any]],
    correlation_id: str,
    deadline: float,
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    """One bounded second pass for Agents that failed or fell back to rules."""
    pending = [item for item in dispatched if _needs_retry(item)]
    remaining = deadline - time.monotonic()
    if not pending or remaining < RETRY_MIN_REMAINING_SECONDS:
        return dispatched, [], []
    tasks = [
        AgentTask(item["agent"], str(item.get("task") or ""), str(item.get("reason") or ""))
        for item in pending
    ]
    retried = await dispatch_all(
        agents, tasks, correlation_id, max(20.0, min(55.0, remaining - 15))
    )
    merged = list(dispatched)
    improved: list[str] = []
    details: list[dict[str, Any]] = []
    for retry in retried:
        mode = str((retry.get("result") or {}).get("provenance", {}).get("mode") or "")
        details.append(
            {
                "agent": retry["agent"],
                "status": retry["status"],
                "mode": mode or None,
                "error_code": retry.get("error_code"),
                "improved": False,
            }
        )
    for index, item in enumerate(merged):
        for retry in retried:
            if retry["agent"] != item["agent"] or _rank(retry) <= _rank(item):
                continue
            merged[index] = {**retry, "attempts": 2}
            improved.append(retry["agent"])
            for detail in details:
                if detail["agent"] == retry["agent"]:
                    detail["improved"] = True
    return merged, sorted(improved), details



def _period_from_datasets(datasets: list[dict[str, Any]]) -> str:
    """Prefer the period the queries actually touched over any model prose."""
    for dataset in datasets:
        columns = [str(column).lower() for column in dataset.get("columns", [])]
        rows = dataset.get("rows") or []
        if len(rows) != 1:
            continue
        if "period_start" in columns and "period_end" in columns:
            start = rows[0][columns.index("period_start")]
            end = rows[0][columns.index("period_end")]
            if start and end:
                return f"{str(start)[:10]} 至 {str(end)[:10]}"
    for dataset in datasets:
        columns = [str(column).lower() for column in dataset.get("columns", [])]
        for name in ("day", "month", "ordered_at", "refunded_at"):
            if name not in columns:
                continue
            index = columns.index(name)
            values = sorted(str(row[index])[:10] for row in dataset.get("rows") or [] if row[index])
            if values:
                return f"{values[0]} 至 {values[-1]}"
    return ""



_RECOMMENDATION_MARKERS = (
    "建议",
    "推荐",
    "应当",
    "应该",
    "需要",
    "优先",
    "可以",
    "考虑",
    "下一步",
    "避免",
    "值得",
)


def classify_statement(text: str) -> str:
    """Facts are measurements; anything imperative is an advice, not a fact."""
    lowered = str(text)
    return "recommendation" if any(word in lowered for word in _RECOMMENDATION_MARKERS) else "fact"


def _evidence_index(completed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    index: list[dict[str, Any]] = []
    for item in completed:
        title = _agent_title(item["agent"])
        for dataset in (item.get("result", {}).get("datasets") or []):
            if not isinstance(dataset, dict):
                continue
            index.append(
                {
                    "evidence_id": str(dataset.get("evidence_id", "")),
                    "agent": item["agent"],
                    "agent_name": title,
                    "title": str(dataset.get("title", ""))[:80],
                    "period": metric_rules.dataset_period(dataset),
                    "columns": [str(column) for column in (dataset.get("columns") or [])][:10],
                    "row_count": len(dataset.get("rows") or []),
                }
            )
    return index[:12]


def _evidence_ids(item: dict[str, Any]) -> str:
    ids = [
        str(dataset.get("evidence_id", ""))
        for dataset in (item.get("result", {}).get("datasets") or [])
        if isinstance(dataset, dict) and dataset.get("evidence_id")
    ]
    if not ids:
        return ""
    if len(ids) > 3:
        return f"{ids[0]}…{ids[-1]}"
    return ",".join(ids)


def _tagged_unique(
    completed: list[dict[str, Any]], field: str, limit: int, with_evidence: bool = False
) -> list[str]:
    """Keep one copy of a statement that several Agents reported, tagged by its first author."""
    seen: set[str] = set()
    merged: list[str] = []
    for item in completed:
        title = _agent_title(item["agent"])
        evidence = _evidence_ids(item) if with_evidence else ""
        tag = f"【{title}｜证据 {evidence}】" if evidence else f"【{title}】"
        for value in item.get("result", {}).get(field, []) or []:
            text = str(value).strip()
            key = " ".join(text.split()).lower()
            if not text or key in seen:
                continue
            seen.add(key)
            merged.append(f"{tag}{text}"[:2000])
            if len(merged) >= limit:
                return merged
    return merged


def _base_compose(
    question: str, dispatched: list[dict[str, Any]], correlation_id: str = ""
) -> dict[str, Any]:
    completed = [item for item in dispatched if item["status"] == "completed"]
    datasets: list[dict[str, Any]] = []
    dataset_overflow: list[dict[str, Any]] = []
    charts: list[dict[str, Any]] = []
    for item in completed:
        result = item.get("result", {})
        title = _agent_title(item["agent"])
        # Round-robin by agent so one verbose Agent cannot crowd the others out.
        for index, dataset in enumerate((result.get("datasets") or [])[:PER_AGENT_DATASET_QUOTA]):
            if len(datasets) >= MAX_DATASETS:
                break
            datasets.append({**dataset, "title": f"{title} · 查询 {index + 1}"})
        remaining_datasets = (result.get("datasets") or [])[PER_AGENT_DATASET_QUOTA:]
        dataset_overflow.extend(
            {**dataset, "title": f"{title} · 查询 {index + 1}"}
            for index, dataset in enumerate(remaining_datasets)
        )
        kept = 0
        for chart in result.get("charts", []) or []:
            # A single point is a total, not a trend: keep charts comparable.
            series = chart.get("series") or [{}]
            values = series[0].get("data") if isinstance(series[0], dict) else None
            if not isinstance(values, list) or len(values) < 2:
                continue
            if kept >= PER_AGENT_CHART_QUOTA or len(charts) >= MAX_CHARTS:
                break
            kept += 1
            charts.append(
                {
                    **chart,
                    "type": "line" if _is_date_series(chart.get("x")) else chart.get("type", "bar"),
                    "title": f"{title} · {chart.get('title', '图表')}",
                }
            )
    for extra in dataset_overflow:
        if len(datasets) >= MAX_DATASETS:
            break
        datasets.append(extra)
    metrics, metric_issues = metric_rules.combine(
        [list(item.get("result", {}).get("metrics", []) or []) for item in completed]
    )
    facts = _tagged_unique(completed, "facts", 40, with_evidence=True)
    hypotheses = _tagged_unique(completed, "hypotheses", 20)
    recommendations = _tagged_unique(completed, "recommendations", 20)
    limitations = _merge_unique(
        [
            str(limitation)
            for item in completed
            for limitation in item.get("result", {}).get("limitations", []) or []
        ],
        20,
    )
    limitations.extend(
        [
            "经营数据为合成演示数据，不代表真实企业数据。",
            "模型结论为对查询结果的解释，不构成因果证明。",
        ]
    )
    if metric_issues:
        limitations.extend(issue["message"] for issue in metric_issues if issue.get("message"))
    failed = [item for item in dispatched if item["status"] != "completed"]
    if failed:
        limitations.append(
            "以下 Agent 未返回结果："
            + "、".join(
                f"{_agent_title(item['agent'])}（{item.get('error_code')}）"
                for item in failed
            )
        )
    first = next((dataset for dataset in datasets if dataset.get("rows") is not None), None)
    agent_traces = []
    for item in dispatched:
        result = item.get("result", {})
        provenance = result.get("provenance", {}) or {}
        agent_traces.append(
            {
                "key": item["agent"],
                "name": _agent_title(item["agent"]),
                "url": item.get("url"),
                "status": item["status"],
                "error_code": item.get("error_code"),
                "stage": str(
                    item.get("stage")
                    or ("completed" if item["status"] == "completed" else "unknown")
                ),
                "attempts": int(item.get("attempts") or 1),
                "correlation_id": correlation_id,
                "mode": provenance.get("mode"),
                "model_calls": provenance.get("model_calls", 0),
                "tool_calls": len(provenance.get("tools", []) or []),
                "rows": sum(
                    len(dataset.get("rows", [])) for dataset in result.get("datasets", []) or []
                ),
                "elapsed_ms": item.get("elapsed_ms"),
                "task": item.get("task"),
                "reason": item.get("reason"),
            }
        )
    return {
        "datasets": datasets,
        "charts": charts,
        "data_range": _period_from_datasets(datasets),
        "metrics": metrics,
        "facts": facts,
        "hypotheses": hypotheses,
        "recommendations": recommendations,
        "metric_issues": metric_issues,
        "evidence": _evidence_index(completed),
        "limitations": limitations,
        "columns": (first or {}).get("columns", []),
        "rows": (first or {}).get("rows", []),
        "agent_traces": agent_traces,
        "data_ranges": _merge_unique(
            [
                str(item.get("result", {}).get("data_range", "")).strip()
                for item in completed
                if str(item.get("result", {}).get("data_range", "")).strip()
            ],
            5,
        ),
    }


async def _synthesize(
    question: str,
    composed: dict[str, Any],
    dispatched: list[dict[str, Any]],
    timeout: float = SYNTHESIS_TIMEOUT_SECONDS,
    history: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any] | None, str | None, int]:
    gateway = None
    try:
        gateway = ModelGateway()
        evidence = {
            "question": question,
            "agents": [
                {
                    "agent": item["agent"],
                    "summary": item.get("result", {}).get("summary", ""),
                    "facts": (item.get("result", {}).get("facts", []) or [])[:8],
                }
                for item in dispatched
                if item["status"] == "completed"
            ],
            "metrics": composed["metrics"],
            "failed_agents": [
                item["agent"] for item in dispatched if item["status"] != "completed"
            ],
            "data_range": composed.get("data_range"),
            "previous_analyses": [
                {"question": item.get("question"), "summary": item.get("summary")}
                for item in (history or [])
            ],
        }
        messages = [
            {"role": "system", "content": SYNTHESIS_INSTRUCTIONS},
            {"role": "user", "content": json.dumps(evidence, ensure_ascii=False)},
        ]
        async with asyncio.timeout(timeout):
            message = await gateway.complete(messages, [])
        raw = str(message.get("content", ""))
        data = json.loads(raw)
        summary = data.get("summary")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 4000:
            raise ValueError("summary invalid")
        takeaways = data.get("takeaways") or []
        limitations = data.get("limitations") or []
        if not isinstance(takeaways, list) or not isinstance(limitations, list):
            raise ValueError("lists invalid")
        takeaways = [str(item)[:2000] for item in takeaways][:6]
        limitations = [str(item)[:2000] for item in limitations][:5]
        return (
            {"summary": summary.strip(), "takeaways": takeaways, "limitations": limitations},
            None,
            1,
        )
    except (ModelUnavailable, TimeoutError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return None, type(exc).__name__, 0
    finally:
        if gateway is not None:
            await gateway.close()


async def analyze(
    question: str,
    correlation_id: str,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not question.strip() or len(question) > 2000:
        raise ValueError("QUESTION_INVALID")
    history = [item for item in (history or []) if isinstance(item, dict)][-2:]
    started = time.monotonic()
    try:
        async with asyncio.timeout(ORCHESTRATION_BUDGET_SECONDS):
            agents = await discover_agents()
            if not agents:
                raise AnalysisUnavailableError("未发现可用的分析 Agent，请检查本地 A2A 服务。")
            plan = await plan_tasks(question, agents, history)
            if not plan.tasks:
                raise AnalysisUnavailableError("未能规划出可执行的分析任务。")
            deadline = started + ORCHESTRATION_BUDGET_SECONDS
            remaining_before_dispatch = deadline - time.monotonic() - SYNTHESIS_RESERVE_SECONDS
            first_timeout = max(25.0, min(DISPATCH_TIMEOUT_SECONDS, remaining_before_dispatch))
            dispatched = await dispatch_all(agents, plan.tasks, correlation_id, first_timeout)
            dispatched, retried, retry_details = await _retry_degraded_agents(
                agents, dispatched, correlation_id, deadline
            )
            if not any(item["status"] == "completed" for item in dispatched):
                raise AnalysisUnavailableError("全部分析 Agent 均未返回结果，请稍后重试。")
            composed = _base_compose(question, dispatched, correlation_id)
            remaining = ORCHESTRATION_BUDGET_SECONDS - (time.monotonic() - started) - 5
            synthesis, synthesis_error, synthesis_calls = await _synthesize(
                question,
                composed,
                dispatched,
                max(5.0, min(SYNTHESIS_TIMEOUT_SECONDS, remaining)),
                history,
            )
            mode, detail = _mode(plan, dispatched, synthesis is not None)
            summary = (
                synthesis["summary"]
                if synthesis
                else _deterministic_summary(question, dispatched, composed["metrics"])
            )
            facts = list(composed["facts"])
            recommendations = list(composed["recommendations"])
            limitations = list(composed["limitations"])
            findings = list(facts)
            if synthesis:
                measured, advised = [], []
                for takeaway in synthesis["takeaways"]:
                    if classify_statement(takeaway) == "recommendation":
                        advised.append(takeaway)
                    else:
                        measured.append(takeaway)
                # Synthesis text has no single evidence row, so it belongs to insights,
                # not to the evidence-backed fact list.
                findings = _merge_unique(findings + measured, 45)
                recommendations = _merge_unique(recommendations + advised, 25)
                limitations = _merge_unique(limitations + synthesis["limitations"], 25)
            data_range = (
                composed.get("data_range")
                or "；".join(composed["data_ranges"])
                or "以各 Agent 实际查询筛选为准"
            )
            steps: list[dict[str, Any]] = [
                {
                    "agent": "编排 Agent",
                    "status": "completed",
                    "method": plan.mode,
                    "detail": (
                        f"{detail}；已发现 {len(agents)} 个 Agent，选中 {len(plan.tasks)} 个"
                        + (f"；重试后改善：{'、'.join(retried)}" if retried else "")
                    ),
                }
            ]
            for trace in composed["agent_traces"]:
                steps.append(
                    {
                        "agent": trace["name"],
                        "status": trace["status"],
                        "method": trace.get("mode") or "",
                        "detail": (
                            f"A2A {trace.get('url')} · 任务：{str(trace.get('task'))[:120]}"
                            f" · MCP 查询 {trace.get('tool_calls', 0)} 次"
                            f" · {trace.get('rows', 0)} 行"
                            f" · {(trace.get('elapsed_ms') or 0)} ms"
                        ),
                    }
                )
            return {
                "question": question,
                "summary": summary[:16000],
                "columns": composed["columns"],
                "rows": composed["rows"],
                "datasets": composed["datasets"],
                "charts": composed["charts"],
                "metrics": composed["metrics"],
                "findings": findings,
                "facts": facts,
                "recommendations": recommendations,
                "execution_status": execution_status(dispatched),
                "metric_issues": composed["metric_issues"],
                "evidence": composed["evidence"],
                "hypotheses": composed["hypotheses"],
                "inferences": composed["hypotheses"],
                "limitations": limitations,
                "data_range": data_range[:2000],
                "agents": composed["agent_traces"],
                "provenance": {
                    "mode": mode,
                    "execution_status": execution_status(dispatched),
                    "metric_issues": composed["metric_issues"],
                    "followup": {
                        "used_history": bool(history),
                        "reports": len(history),
                    },
                    "model_used": any(
                        trace.get("mode") == "LLM_MODE" for trace in composed["agent_traces"]
                    ),
                    "orchestrator": {
                        "planner": plan.mode,
                        "planner_detail": plan.detail,
                        "planner_model": plan.model,
                        "detail": detail,
                        "discovered_agents": [agent.key for agent in agents],
                        "selected_agents": [task.agent for task in plan.tasks],
                        "synthesis": "LLM" if synthesis else "DETERMINISTIC",
                        "synthesis_error": synthesis_error,
                        "synthesis_model_calls": synthesis_calls,
                        "retried_agents": retried,
                        "retry_details": retry_details,
                    },
                    "agents": composed["agent_traces"],
                    "data_source": "synthetic_demo_mysql",
                    "correlation_id": correlation_id,
                    "protocols": ["A2A official SDK", "MCP official SDK"],
                },
                "steps": steps,
            }
    except AnalysisUnavailableError:
        raise
    except TimeoutError:
        raise AnalysisUnavailableError("分析总预算超时，请缩小问题范围后重试。") from None
    except Exception:
        raise AnalysisUnavailableError(
            "分析服务暂不可用，请检查本地 A2A、MCP 与经营数据库服务。"
        ) from None

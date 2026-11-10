"""Model-assisted task planning with a deterministic, transparent fallback."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from datainsight.agents.profiles import PROFILES, route_keywords
from datainsight.core.config import get_settings
from datainsight.integrations.llm.client import ModelGateway, ModelUnavailable
from datainsight.orchestration.registry import DiscoveredAgent, agent_catalog

PLANNER_INSTRUCTIONS = (
    "You are the orchestrator of a multi-Agent business analysis team. "
    "Given a user question and the discovered Agents, choose which Agents must work and what "
    "each one should investigate. You never answer the business question yourself. "
    "Rules: use only the listed agent keys; 1 to 3 tasks; each task question must be specific, "
    "self-contained and at most 300 characters; prefer parallel coverage over overlap; "
    "include 'sales' when a ratio or overall performance needs a sales denominator. "
    "Return ONLY JSON: {\"tasks\": [{\"agent\": \"<key>\", \"question\": \"<text>\", "
    "\"reason\": \"<short reason>\"}]}. "
    "This is a multi-turn session: if the current question depends on an earlier analysis "
    "(for example '那退款呢', '其中哪个最差', '继续'), resolve the reference from the previous "
    "analyses and write self-contained task questions. Ignore earlier analyses when the "
    "current question stands on its own. "
    "When an earlier table is relevant (for example '把刚才那个表按渠道拆开'), keep its metric "
    "definition and change only the dimension, and say which earlier table you reused."
)


PLANNER_ATTEMPT_TIMEOUTS = (30.0, 20.0)


@dataclass(frozen=True)
class AgentTask:
    agent: str
    question: str
    reason: str


@dataclass(frozen=True)
class Plan:
    tasks: list[AgentTask]
    mode: str
    detail: str
    model: str = ""


def history_block(history: list[dict[str, Any]] | None) -> str:
    """Compact, explicit recap of earlier turns; empty when there is none."""
    if not history:
        return ""
    lines = ["本会话此前的分析（按时间正序）："]
    for index, item in enumerate(history, 1):
        question = str(item.get("question", "")).strip()
        summary = str(item.get("summary", "")).strip()
        metrics = []
        for metric in item.get("metrics") or []:
            if isinstance(metric, dict) and isinstance(metric.get("value"), (int, float)):
                label = metric.get("label", "")
                unit = metric.get("unit", "")
                metrics.append(f"{label} {metric['value']:,.2f}{unit}")
        line = f"{index}) 问题：{question[:200]}；结论：{summary[:300]}"
        if metrics:
            line += f"；指标：{'，'.join(metrics[:5])}"
        lines.append(line)
        for dataset in (item.get("datasets") or [])[:2]:
            if not isinstance(dataset, dict):
                continue
            columns = "、".join(str(column) for column in (dataset.get("columns") or []))[:120]
            preview = " / ".join(
                " ".join(str(cell) for cell in row) for row in (dataset.get("preview") or [])
            )[:160]
            lines.append(
                f"   表格：{str(dataset.get('title', ''))[:40]}"
                f"（列：{columns}；共 {dataset.get('row_count', 0)} 行；示例：{preview}）"
            )
    return "\n".join(lines)[:2000]


_REFERENTIAL_MARKERS = (
    "那",
    "呢",
    "其中",
    "这个",
    "那个",
    "它",
    "上述",
    "上面",
    "这些",
    "继续",
    "还有",
)


def _is_referential(question: str) -> bool:
    """Short pronouns like '那退款呢' cannot stand alone, even if they name a topic."""
    return len(question) <= 30 and any(marker in question for marker in _REFERENTIAL_MARKERS)


def _followup_question(question: str, history: list[dict[str, Any]] | None) -> str:
    """Make a bare follow-up self-contained for the specialist Agent."""
    if not history or not _is_referential(question):
        return question
    previous = str(history[-1].get("question", "")).strip()
    if not previous:
        return question
    return f"承接上文「{previous}」；追问：{question}"


def rule_plan(
    question: str,
    agents: list[DiscoveredAgent],
    history: list[dict[str, Any]] | None = None,
) -> Plan:
    available = [agent.key for agent in agents]
    focus = question
    if history:
        previous = str(history[-1].get("question", "")).strip()
        focus = f"{previous} {question}".strip() or question
    keys = [key for key in route_keywords(focus) if key in available] or available[:1]
    tasks = [
        AgentTask(
            agent=key,
            question=_followup_question(question, history),
            reason=f"关键词路由（{PROFILES[key].title}）",
        )
        for key in keys[:3]
    ]
    return Plan(tasks=tasks, mode="RULE_PLANNER", detail="关键词规则选择 Agent")


def _validate(raw: Any, agents: list[DiscoveredAgent]) -> list[AgentTask]:
    if not isinstance(raw, dict):
        raise ValueError("plan is not an object")
    tasks = raw.get("tasks")
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 3:
        raise ValueError("task count is invalid")
    available = {agent.key for agent in agents}
    seen: set[str] = set()
    planned: list[AgentTask] = []
    for item in tasks:
        if not isinstance(item, dict):
            raise ValueError("task is not an object")
        key = item.get("agent")
        text = item.get("question")
        reason = item.get("reason", "")
        if key not in available or key in seen:
            raise ValueError("agent is not available")
        if not isinstance(text, str) or not text.strip() or len(text) > 400:
            raise ValueError("task question is invalid")
        seen.add(key)
        planned.append(AgentTask(agent=key, question=text.strip(), reason=str(reason)[:120]))
    return planned


def _parse_plan(raw: str) -> Any:
    """Tolerate fenced or prose-wrapped JSON from providers; still reject anything else."""
    text = raw.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("plan is not JSON")
    return json.loads(text[start : end + 1])


async def plan_tasks(
    question: str,
    agents: list[DiscoveredAgent],
    history: list[dict[str, Any]] | None = None,
) -> Plan:
    if not agents:
        return Plan(tasks=[], mode="NO_AGENT", detail="未发现可用的 A2A Agent")
    gateway = None
    planner_model = ""
    try:
        configured = get_settings().planner_model.strip()
        gateway = ModelGateway(model=configured or None)
        planner_model = gateway.model
        messages = [
            {
                "role": "system",
                "content": PLANNER_INSTRUCTIONS + "\nDiscovered Agents:\n" + agent_catalog(agents),
            },
            {"role": "user", "content": question},
        ]
        for attempt, limit in enumerate(PLANNER_ATTEMPT_TIMEOUTS):
            try:
                async with asyncio.timeout(limit):
                    message = await gateway.complete(messages, [])
            except TimeoutError:
                if attempt + 1 == len(PLANNER_ATTEMPT_TIMEOUTS):
                    raise
                continue
            tasks = _validate(_parse_plan(str(message.get("content", ""))), agents)
            return Plan(
                tasks=tasks,
                mode="LLM_PLANNER",
                detail="模型完成 Agent 路由规划",
                model=planner_model,
            )
        raise TimeoutError("planner retries exhausted")
    except (ModelUnavailable, TimeoutError, ValueError, TypeError, json.JSONDecodeError) as exc:
        fallback = rule_plan(question, agents, history)
        return Plan(
            tasks=fallback.tasks,
            mode=fallback.mode,
            detail=f"{fallback.detail}（{type(exc).__name__}）",
        )
    finally:
        if gateway is not None:
            await gateway.close()

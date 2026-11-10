import asyncio
import hashlib
import json
import logging
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.models import AgentTask, AuditLog, Message, Report, TaskEvent, TaskStep
from datainsight.repositories.workflow import recent_reports, task_detail, utcnow
from datainsight.schemas.workflow import AnalysisResult, TaskDetail

log = logging.getLogger("datainsight.analysis")
ANALYSIS_TIMEOUT_SECONDS = 260.0
MAX_RESULT_BYTES = 512_000
MAX_HISTORY_REPORTS = 2
HISTORY_SUMMARY_CHARS = 400
HISTORY_TOTAL_CHARS = 3000
HISTORY_MAX_DATASETS = 2
HISTORY_PREVIEW_ROWS = 2


def _preview_value(value: object) -> object:
    if isinstance(value, float):
        return round(value, 2)
    if isinstance(value, (int, bool)) or value is None:
        return value
    if isinstance(value, list | dict):
        return None
    return str(value)[:24]


def dataset_digest(content: dict[str, object]) -> list[dict[str, object]]:
    """Column/row summary of earlier tables so follow-ups can reuse their shape."""
    digest: list[dict[str, object]] = []
    datasets = content.get("datasets") or []
    for dataset in datasets[:HISTORY_MAX_DATASETS]:
        if not isinstance(dataset, dict):
            continue
        columns = [str(column)[:20] for column in (dataset.get("columns") or [])[:8]]
        rows = [row for row in (dataset.get("rows") or []) if isinstance(row, list)]
        digest.append(
            {
                "title": str(dataset.get("title", ""))[:40],
                "columns": columns,
                "row_count": len(rows),
                "preview": [
                    [_preview_value(cell) for cell in row[:4]]
                    for row in rows[:HISTORY_PREVIEW_ROWS]
                ],
            }
        )
    return digest


def history_context(reports: list[Report]) -> list[dict[str, object]]:
    """Chronological, size-bounded context from earlier reports in the same session."""
    items: list[dict[str, object]] = []
    for record in reversed(reports):
        content = record.content or {}
        metrics = [
            {
                "label": str(metric.get("label", ""))[:40],
                "value": metric.get("value"),
                "unit": str(metric.get("unit", ""))[:8],
            }
            for metric in (content.get("metrics") or [])[:6]
            if isinstance(metric, dict) and isinstance(metric.get("value"), (int, float))
        ]
        items.append(
            {
                "question": str(content.get("question", ""))[:400],
                "summary": str(content.get("summary", ""))[:HISTORY_SUMMARY_CHARS],
                "metrics": metrics,
                "data_range": str(content.get("data_range", ""))[:200],
                "datasets": dataset_digest(content),
            }
        )
    while len(items) > 1 and len(json.dumps(items, ensure_ascii=False)) > HISTORY_TOTAL_CHARS:
        items.pop(0)
    return items


async def run_analysis(
    question: str, correlation_id: str, history: list[dict[str, object]] | None = None
) -> dict[str, object]:
    # Import lazily so authentication and history remain available during protocol outages.
    from datainsight.orchestration.pipeline import analyze

    return await analyze(question, correlation_id, history)


async def create_analysis_task(
    db: AsyncSession,
    session_id: str,
    user_id: int,
    question: str,
    correlation_id: str,
    idempotency_key: str | None,
) -> tuple[TaskDetail | None, str, str]:
    """Create the task row and its start records; returns (replay_detail, task_id, step_id)."""
    scoped_key = hashlib.sha256(f"{user_id}:{idempotency_key or uuid4()}".encode()).hexdigest()
    existing = await db.scalar(select(AgentTask).where(AgentTask.idempotency_key == scoped_key))
    if existing is not None:
        if existing.session_id != session_id or existing.question.get("content") != question:
            raise HTTPException(409, "IDEMPOTENCY_CONFLICT")
        return await task_detail(db, existing), existing.id, ""

    timestamp = utcnow()
    task_id = str(uuid4())
    step_id = str(uuid4())
    task = AgentTask(
        id=task_id,
        session_id=session_id,
        created_by=user_id,
        status="running",
        question={"content": question},
        idempotency_key=scoped_key,
        created_at=timestamp,
        updated_at=timestamp,
    )
    step = TaskStep(
        id=step_id,
        task_id=task_id,
        agent_name="Orchestrator",
        status="running",
        input={"correlation_id": correlation_id},
        started_at=timestamp,
    )
    db.add(task)
    # Explicit flush orders inserts even without relationship declarations.
    try:
        await db.flush()
        db.add_all(
            [
                step,
                Message(
                    session_id=session_id,
                    role="user",
                    content={"text": question, "task_id": task_id},
                    created_at=timestamp,
                ),
                TaskEvent(
                    task_id=task_id,
                    event_type="analysis.started",
                    payload={"correlation_id": correlation_id},
                    created_at=timestamp,
                ),
                AuditLog(
                    user_id=user_id,
                    action="analysis.submit",
                    resource_type="task",
                    resource_id=task_id,
                    created_at=timestamp,
                    metadata_json={
                        "session_id": session_id,
                        "question_chars": len(question),
                        "correlation_id": correlation_id,
                    },
                ),
            ]
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(AgentTask).where(AgentTask.idempotency_key == scoped_key))
        if (
            existing is None
            or existing.session_id != session_id
            or existing.question.get("content") != question
        ):
            raise HTTPException(409, "IDEMPOTENCY_CONFLICT") from None
        return await task_detail(db, existing), existing.id, ""
    return None, task_id, step_id


async def execute_analysis(
    db: AsyncSession,
    task_id: str,
    step_id: str,
    session_id: str,
    user_id: int,
    question: str,
    correlation_id: str,
) -> TaskDetail:
    """Run the analysis and persist its outcome; safe to call from a background worker."""
    error_code = None
    result = None
    try:
        history = history_context(
            await recent_reports(db, session_id, MAX_HISTORY_REPORTS)
        )
        async with asyncio.timeout(ANALYSIS_TIMEOUT_SECONDS):
            raw = await run_analysis(question, correlation_id, history)
        result = AnalysisResult.model_validate(raw).model_dump(mode="json")
        if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_RESULT_BYTES:
            raise ValueError("result exceeds persistence limit")
    except TimeoutError:
        error_code = "ANALYSIS_TIMEOUT"
    except asyncio.CancelledError:
        await _fail_task(db, task_id, step_id, "ANALYSIS_INTERRUPTED", user_id)
        raise
    except Exception as exc:
        # Internal exceptions may include endpoints/SQL/credentials; never expose them.
        log.warning("analysis_task_failed type=%s", type(exc).__name__)
        error_code = "ANALYSIS_FAILED"

    if error_code:
        await _fail_task(db, task_id, step_id, error_code, user_id)
    else:
        assert result is not None
        # Durable result, report, assistant message and completed state commit atomically.
        finished = utcnow()
        task = await db.get(AgentTask, task_id)
        step = await db.get(TaskStep, step_id)
        assert task is not None and step is not None
        report = Report(
            task_id=task_id,
            title=question[:255],
            content={**result, "result_version": "v1", "task_id": task_id},
            status="ready",
            created_at=finished,
        )
        db.add(report)
        step.output = result
        step.status = "completed"
        step.finished_at = finished
        task.status = "completed"
        task.updated_at = finished
        db.add_all(
            [
                Message(
                    session_id=session_id,
                    role="assistant",
                    content={"text": result["summary"], "task_id": task_id},
                    created_at=finished,
                ),
                TaskEvent(
                    task_id=task_id,
                    event_type="analysis.completed",
                    payload={"result_version": "v1", "correlation_id": correlation_id},
                    created_at=finished,
                ),
                AuditLog(
                    user_id=user_id,
                    action="analysis.complete",
                    resource_type="task",
                    resource_id=task_id,
                    created_at=finished,
                    metadata_json={
                        "session_id": session_id,
                        "mode": str(result.get("provenance", {}).get("mode", ""))[:40],
                        "agents": len(result.get("agents", []) or []),
                    },
                ),
            ]
        )
        try:
            await db.commit()
        except Exception:
            await db.rollback()
            await _fail_task(db, task_id, step_id, "RESULT_PERSISTENCE_FAILED", user_id)
    task = await db.get(AgentTask, task_id)
    assert task is not None
    return await task_detail(db, task)


async def _fail_task(
    db: AsyncSession, task_id: str, step_id: str, code: str, user_id: int
) -> None:
    task = await db.get(AgentTask, task_id)
    step = await db.get(TaskStep, step_id)
    assert task is not None and step is not None
    finished = utcnow()
    task.status = "failed"
    task.updated_at = finished
    step.status = "failed"
    step.finished_at = finished
    step.error_code = code
    db.add_all(
        [
            TaskEvent(
                task_id=task_id,
                event_type="analysis.failed",
                payload={"error_code": code},
                created_at=finished,
            ),
            AuditLog(
                user_id=user_id,
                action="analysis.failed",
                resource_type="task",
                resource_id=task_id,
                created_at=finished,
                metadata_json={"error_code": code},
            ),
        ]
    )
    await db.commit()


async def submit_analysis(
    db: AsyncSession,
    session_id: str,
    user_id: int,
    question: str,
    correlation_id: str,
    idempotency_key: str | None,
) -> TaskDetail:
    replay, task_id, step_id = await create_analysis_task(
        db, session_id, user_id, question, correlation_id, idempotency_key
    )
    if replay is not None:
        return replay
    return await execute_analysis(
        db, task_id, step_id, session_id, user_id, question, correlation_id
    )

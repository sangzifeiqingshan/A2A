"""In-process background runner for asynchronous analysis tasks.

The runner keeps a registry of live asyncio tasks so a request can return
immediately, be cancelled, and be reclaimed if the process dies mid-flight.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from datainsight.models import AgentTask, AuditLog, TaskEvent, TaskStep
from datainsight.repositories.workflow import utcnow
from datainsight.services.analysis_workflow import execute_analysis

log = logging.getLogger("datainsight.tasks")

HEARTBEAT_SECONDS = 15
STALE_AFTER = timedelta(minutes=10)

_running: dict[str, asyncio.Task[None]] = {}

SessionFactory = async_sessionmaker[AsyncSession]


def running_ids() -> list[str]:
    return list(_running)


async def start(
    factory: SessionFactory,
    *,
    task_id: str,
    step_id: str,
    session_id: str,
    user_id: int,
    question: str,
    correlation_id: str,
) -> None:
    """Schedule the analysis; returns immediately so the HTTP request can finish."""
    runner = asyncio.create_task(
        _run(factory, task_id, step_id, session_id, user_id, question, correlation_id),
        name=f"analysis-{task_id}",
    )
    _running[task_id] = runner

    def _forget(_: asyncio.Task[None]) -> None:
        _running.pop(task_id, None)

    runner.add_done_callback(_forget)


async def _run(
    factory: SessionFactory,
    task_id: str,
    step_id: str,
    session_id: str,
    user_id: int,
    question: str,
    correlation_id: str,
) -> None:
    heartbeat = asyncio.create_task(_heartbeat(factory, task_id))
    try:
        async with factory() as db:
            await execute_analysis(
                db, task_id, step_id, session_id, user_id, question, correlation_id
            )
    except asyncio.CancelledError:
        log.info("analysis_cancelled task=%s", task_id)
        raise
    except Exception as exc:  # pragma: no cover - defensive: never lose the task row
        log.warning("analysis_worker_failed task=%s type=%s", task_id, type(exc).__name__)
        await _mark_failed(factory, task_id, step_id, user_id, "ANALYSIS_FAILED")
    finally:
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat


async def _heartbeat(factory: SessionFactory, task_id: str) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            async with factory() as db:
                task = await db.get(AgentTask, task_id)
                if task is None or task.status != "running":
                    return
                task.updated_at = utcnow()
                await db.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            return


def cancel(task_id: str) -> bool:
    """Cancel a live task; returns False when it is not running in this process."""
    runner = _running.get(task_id)
    if runner is None or runner.done():
        return False
    runner.cancel()
    return True


async def _mark_failed(
    factory: SessionFactory, task_id: str, step_id: str, user_id: int, code: str
) -> None:
    try:
        async with factory() as db:
            task = await db.get(AgentTask, task_id)
            if task is None or task.status != "running":
                return
            step = await db.get(TaskStep, step_id) if step_id else None
            finished = utcnow()
            task.status = "failed"
            task.updated_at = finished
            if step is not None:
                step.status = "failed"
                step.error_code = code
                step.finished_at = finished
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
    except Exception:
        log.warning("analysis_worker_cleanup_failed task=%s", task_id)


async def reclaim_stale(factory: SessionFactory, older_than: timedelta = STALE_AFTER) -> int:
    """Mark tasks left running by a previous process as failed instead of hanging forever."""
    cutoff = utcnow() - older_than
    reclaimed = 0
    async with factory() as db:
        stale = (
            await db.scalars(
                select(AgentTask).where(
                    AgentTask.status == "running", AgentTask.updated_at < cutoff
                )
            )
        ).all()
        for task in stale:
            step = await db.scalar(
                select(TaskStep).where(TaskStep.task_id == task.id).order_by(TaskStep.id).limit(1)
            )
            finished = utcnow()
            task.status = "failed"
            task.updated_at = finished
            if step is not None:
                step.status = "failed"
                step.error_code = "TASK_STALE"
                step.finished_at = finished
            db.add(
                TaskEvent(
                    task_id=task.id,
                    event_type="analysis.failed",
                    payload={"error_code": "TASK_STALE"},
                    created_at=finished,
                )
            )
            reclaimed += 1
        if reclaimed:
            await db.commit()
    if reclaimed:
        log.warning("analysis_stale_reclaimed count=%s", reclaimed)
    return reclaimed


def shutdown_hook(_: Callable[[], None] | None = None) -> None:
    for runner in list(_running.values()):
        runner.cancel()

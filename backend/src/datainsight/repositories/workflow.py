from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.models import AgentTask, Report, Session, TaskStep
from datainsight.schemas.workflow import ReportDetail, TaskDetail

TITLE_LIMIT = 28
_TITLE_PREFIXES = ("帮我", "请", "麻烦", "我想", "看一下", "看看")


def session_title(text: str) -> str:
    """Short, stable list label derived from the first question."""
    compact = " ".join(str(text).split()).strip()
    for prefix in _TITLE_PREFIXES:
        if compact.startswith(prefix) and len(compact) > len(prefix) + 4:
            compact = compact[len(prefix):].strip()
            break
    if not compact:
        return "新会话"
    if len(compact) <= TITLE_LIMIT:
        return compact
    return compact[:TITLE_LIMIT] + "…"


def utcnow() -> datetime:
    """MySQL DATETIME stores naive UTC, following the existing platform convention."""
    return datetime.now(UTC).replace(tzinfo=None)


async def owned_session(db: AsyncSession, session_id: str, user_id: int) -> Session:
    record = await db.scalar(
        select(Session).where(Session.id == session_id, Session.user_id == user_id)
    )
    if record is None or record.expires_at <= utcnow():
        raise HTTPException(404, "NOT_FOUND")
    return record


async def owned_task(db: AsyncSession, task_id: str, user_id: int) -> AgentTask:
    record = await db.scalar(
        select(AgentTask).where(AgentTask.id == task_id, AgentTask.created_by == user_id)
    )
    if record is None:
        raise HTTPException(404, "NOT_FOUND")
    return record


async def recent_reports(
    db: AsyncSession, session_id: str, limit: int = 2
) -> list[Report]:
    """Completed reports of one session, newest first; used as follow-up context."""
    return list(
        (
            await db.scalars(
                select(Report)
                .join(AgentTask, AgentTask.id == Report.task_id)
                .where(AgentTask.session_id == session_id, AgentTask.status == "completed")
                .order_by(Report.id.desc())
                .limit(limit)
            )
        ).all()
    )


def report_detail(record: Report) -> ReportDetail:
    return ReportDetail(
        id=str(record.id),
        task_id=record.task_id,
        title=record.title,
        status=record.status,
        content=record.content,
        created_at=record.created_at,
    )


async def task_detail(db: AsyncSession, task: AgentTask) -> TaskDetail:
    report = await db.scalar(
        select(Report).where(Report.task_id == task.id).order_by(Report.id.desc()).limit(1)
    )
    steps = (
        await db.scalars(select(TaskStep).where(TaskStep.task_id == task.id).order_by(TaskStep.id))
    ).all()
    return TaskDetail(
        task_id=task.id,
        session_id=task.session_id,
        progress={
            "stage": "completed" if task.status == "completed" else (
                "failed" if task.status == "failed" else "running"
            ),
            "step_count": len(steps),
            "finished_steps": sum(1 for step in steps if step.status in {"completed", "failed"}),
            "updated_at": task.updated_at.isoformat() if task.updated_at else None,
        },
        status=task.status,
        report=report_detail(report) if report else None,
        error_code=next((step.error_code for step in steps if step.error_code), None),
        steps=[
            {
                "id": step.id,
                "agent": step.agent_name,
                "status": step.status,
                "error_code": step.error_code,
                "started_at": step.started_at,
                "finished_at": step.finished_at,
            }
            for step in steps
        ],
    )

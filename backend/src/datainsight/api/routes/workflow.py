from datetime import timedelta
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.api.dependencies import get_db, require_permission, session_factory
from datainsight.models import AgentTask, Message, Report, Session, User
from datainsight.repositories.workflow import (
    owned_session,
    owned_task,
    report_detail,
    session_title,
    task_detail,
    utcnow,
)
from datainsight.schemas.workflow import (
    MessageCreate,
    MessageList,
    MessageSummary,
    ReportDetail,
    SessionCreate,
    SessionList,
    SessionSummary,
    TaskDetail,
)
from datainsight.services import task_runner
from datainsight.services.analysis_workflow import create_analysis_task, submit_analysis

router = APIRouter(prefix="/api/v1", tags=["analysis"])


async def _session_summaries(db: AsyncSession, records: list[Session]) -> list[SessionSummary]:
    """Three queries per page instead of one per session."""
    if not records:
        return []
    ids = [record.id for record in records]
    first_ids = (
        select(func.min(Message.id))
        .where(Message.session_id.in_(ids), Message.role == "user")
        .group_by(Message.session_id)
        .scalar_subquery()
    )
    first_messages = {
        message.session_id: message
        for message in (await db.scalars(select(Message).where(Message.id.in_(first_ids)))).all()
    }
    activity = {
        session_id: last_at
        for session_id, last_at in (
            await db.execute(
                select(Message.session_id, func.max(Message.created_at))
                .where(Message.session_id.in_(ids))
                .group_by(Message.session_id)
            )
        ).all()
    }
    report_counts = {
        session_id: int(count)
        for session_id, count in (
            await db.execute(
                select(AgentTask.session_id, func.count(Report.id))
                .join(Report, Report.task_id == AgentTask.id)
                .where(AgentTask.session_id.in_(ids))
                .group_by(AgentTask.session_id)
            )
        ).all()
    }
    summaries = []
    for record in records:
        first = first_messages.get(record.id)
        text = str(first.content.get("text", "")) if first else ""
        summaries.append(
            SessionSummary(
                id=record.id,
                title=session_title(text),
                created_at=record.created_at,
                expires_at=record.expires_at,
                report_count=report_counts.get(record.id, 0),
                last_active_at=activity.get(record.id) or record.created_at,
            )
        )
    return summaries


@router.get("/sessions", response_model=SessionList)
async def list_sessions(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("session:read")),  # noqa: B008
) -> SessionList:
    conditions = (Session.user_id == user.id, Session.expires_at > utcnow())
    total = int(await db.scalar(select(func.count()).select_from(Session).where(*conditions)) or 0)
    activity = (
        select(Message.session_id.label("sid"), func.max(Message.created_at).label("last_at"))
        .group_by(Message.session_id)
        .subquery()
    )
    last_active = func.coalesce(activity.c.last_at, Session.created_at)
    records = (
        await db.scalars(
            select(Session)
            .outerjoin(activity, activity.c.sid == Session.id)
            .where(*conditions)
            .order_by(last_active.desc(), Session.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return SessionList(items=await _session_summaries(db, list(records)), total=total)


@router.post("/sessions", response_model=SessionSummary, status_code=201)
async def create_session(
    _payload: SessionCreate,
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("session:write")),  # noqa: B008
) -> SessionSummary:
    timestamp = utcnow()
    record = Session(
        id=str(uuid4()),
        user_id=user.id,
        created_at=timestamp,
        expires_at=timestamp + timedelta(days=30),
    )
    db.add(record)
    await db.commit()
    return (await _session_summaries(db, [record]))[0]


@router.get("/sessions/{session_id}/messages", response_model=MessageList)
async def list_messages(
    session_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("session:read")),  # noqa: B008
) -> MessageList:
    await owned_session(db, session_id, user.id)
    total = int(
        await db.scalar(
            select(func.count()).select_from(Message).where(Message.session_id == session_id)
        )
        or 0
    )
    messages = (
        await db.scalars(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return MessageList(
        items=[
            MessageSummary(
                id=str(message.id),
                role=message.role,
                content=message.content,
                created_at=message.created_at,
            )
            for message in messages
        ],
        total=total,
    )


@router.post("/sessions/{session_id}/messages", response_model=TaskDetail)
async def create_message(
    session_id: str,
    payload: MessageCreate,
    request: Request,
    response: Response,
    prefer: str | None = Header(None, alias="Prefer", max_length=64),
    idempotency_key: str | None = Header(None, alias="X-Idempotency-Key", max_length=128),
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("session:write")),  # noqa: B008
) -> TaskDetail:
    await owned_session(db, session_id, user.id)
    if prefer and "respond-async" in prefer.lower():
        replay, task_id, step_id = await create_analysis_task(
            db, session_id, user.id, payload.content, request.state.correlation_id, idempotency_key
        )
        if replay is not None:
            return replay
        await task_runner.start(
            session_factory(),  # type: ignore[arg-type]
            task_id=task_id,
            step_id=step_id,
            session_id=session_id,
            user_id=user.id,
            question=payload.content,
            correlation_id=request.state.correlation_id,
        )
        response.status_code = 202
        task = await db.get(AgentTask, task_id)
        assert task is not None
        return await task_detail(db, task)
    return await submit_analysis(
        db,
        session_id,
        user.id,
        payload.content,
        request.state.correlation_id,
        idempotency_key,
    )


@router.post("/tasks/{task_id}/cancel", response_model=TaskDetail)
async def cancel_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("session:write")),  # noqa: B008
) -> TaskDetail:
    task = await owned_task(db, task_id, user.id)
    if task.status == "running" and not task_runner.cancel(task_id):
        # The worker is not in this process (restart or another worker).
        detail = await task_detail(db, task)
        detail.progress = {**detail.progress, "stage": "not_running_here"}
        return detail
    return await task_detail(db, await owned_task(db, task_id, user.id))


@router.get("/tasks/{task_id}", response_model=TaskDetail)
async def get_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("task:read")),  # noqa: B008
) -> TaskDetail:
    return await task_detail(db, await owned_task(db, task_id, user.id))


@router.get("/reports/{report_id}", response_model=ReportDetail)
async def get_report(
    report_id: int,
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("report:read")),  # noqa: B008
) -> ReportDetail:
    record = await db.scalar(
        select(Report)
        .join(AgentTask, AgentTask.id == Report.task_id)
        .where(Report.id == report_id, AgentTask.created_by == user.id)
    )
    if record is None:
        raise HTTPException(404, "NOT_FOUND")
    return report_detail(record)

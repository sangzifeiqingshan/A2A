from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from datainsight.api.dependencies import close_database
from datainsight.api.routes.agents import router as agents_router
from datainsight.api.routes.audit import router as audit_router
from datainsight.api.routes.auth import router as auth_router
from datainsight.api.routes.health import router as health_router
from datainsight.api.routes.roles import router as roles_router
from datainsight.api.routes.users import router as users_router
from datainsight.api.routes.workflow import router as workflow_router
from datainsight.core.config import get_settings
from datainsight.core.logging import configure_logging
from datainsight.core.security import validate_jwt_settings

settings = get_settings()
configure_logging(settings.log_level)
if settings.app_env.lower() in {"prod", "production"}:
    validate_jwt_settings(settings)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from datainsight.api.dependencies import session_factory
    from datainsight.services import task_runner

    try:
        # Tasks left running by a previous process must not appear to run forever.
        await task_runner.reclaim_stale(session_factory())  # type: ignore[arg-type]
        yield
    finally:
        task_runner.shutdown_hook()
        await close_database()


app = FastAPI(title=settings.app_name, debug=settings.app_debug, lifespan=lifespan)


@app.middleware("http")
async def attach_request_ids(request: Request, call_next: RequestResponseEndpoint) -> Response:
    request_id = str(uuid4())
    correlation_id = request.headers.get("X-Correlation-ID") or request_id
    request.state.request_id = request_id
    request.state.correlation_id = correlation_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Correlation-ID"] = correlation_id
    return response


def _error_response(request: Request, code: str, message: str, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "request_id": request.state.request_id,
            "correlation_id": request.state.correlation_id,
            "details": None,
        },
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail = str(exc.detail)
    known_errors = {
        "AUTHENTICATION_REQUIRED": ("AUTHENTICATION_REQUIRED", "Authentication required"),
        "FORBIDDEN": ("FORBIDDEN", "Permission denied"),
        "IDEMPOTENCY_CONFLICT": ("IDEMPOTENCY_CONFLICT", "Idempotency key already used"),
    }
    code, message = known_errors.get(
        detail,
        {
            404: ("NOT_FOUND", "Resource not found"),
            422: ("INVALID_INPUT", "Invalid input"),
        }.get(exc.status_code, ("INTERNAL", "Request failed")),
    )
    return _error_response(request, code, message, exc.status_code)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return _error_response(request, "INVALID_INPUT", "Invalid input", 422)


app.include_router(health_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(roles_router)
app.include_router(workflow_router)
app.include_router(agents_router)
app.include_router(audit_router)

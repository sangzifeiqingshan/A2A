from typing import Final

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])
HEALTH_STATUS: Final[str] = "ok"


class HealthResponse(BaseModel):
    status: str
    service: str


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status=HEALTH_STATUS, service="datainsight-api")

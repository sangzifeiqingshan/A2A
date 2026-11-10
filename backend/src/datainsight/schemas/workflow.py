from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=4000)

    @field_validator("content")
    @classmethod
    def nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question must not be blank")
        return value


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    expires_at: datetime
    report_count: int = 0
    last_active_at: datetime | None = None


class SessionList(BaseModel):
    items: list[SessionSummary]
    total: int


class MessageSummary(BaseModel):
    id: str
    role: str
    content: dict[str, JsonValue]
    created_at: datetime


class MessageList(BaseModel):
    items: list[MessageSummary]
    total: int


class AnalysisResult(BaseModel):
    question: str = Field(default="", max_length=4000)
    execution_status: Literal["completed", "partial", "failed"] = "completed"
    data_range: str = Field(default="", max_length=4000)
    datasets: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=6)
    metrics: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=24)
    agents: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=6)
    hypotheses: list[str] = Field(default_factory=list, max_length=50)
    recommendations: list[str] = Field(default_factory=list, max_length=30)
    metric_issues: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=20)
    evidence: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=12)
    limitations: list[str] = Field(default_factory=list, max_length=50)
    facts: list[str] = Field(default_factory=list, max_length=50)
    inferences: list[str] = Field(default_factory=list, max_length=50)
    summary: str = Field(max_length=16000)
    columns: list[str] = Field(max_length=50)
    rows: list[list[JsonValue]] = Field(max_length=1000)
    charts: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=10)
    findings: list[str] = Field(default_factory=list, max_length=50)
    provenance: dict[str, JsonValue] = Field(default_factory=dict)
    steps: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=30)


class ReportDetail(BaseModel):
    id: str
    task_id: str
    title: str
    status: str
    content: dict[str, Any]
    created_at: datetime


class TaskDetail(BaseModel):
    task_id: str
    session_id: str
    status: Literal["running", "completed", "failed"]
    report: ReportDetail | None = None
    error_code: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    progress: dict[str, Any] = Field(default_factory=dict)

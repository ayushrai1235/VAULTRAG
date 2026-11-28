from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class EvalRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: str = "ci_smoke_v1"
    pipeline_mode: str = "E7"
    split: str = "ci_smoke"


class EvalRunCreateResponse(BaseModel):
    run_id: UUID
    job_id: UUID | None = None
    status: str = "running"


class EvalRunItem(BaseModel):
    id: UUID
    tenant_id: UUID | None = None
    config_label: str
    dataset_version: str
    dataset_split: str
    commit_sha: str
    models_json: dict[str, Any]
    metrics_json: dict[str, Any] | None = None
    status: str
    created_at: datetime


class EvalCaseItem(BaseModel):
    id: UUID
    run_id: UUID
    case_id: str
    category: str
    passed: bool
    retrieved_chunk_ids: list[str]
    cited_anchors_json: dict[str, Any] | list[Any]
    claim_verdicts_json: dict[str, Any] | list[Any]
    security_violation: bool
    latency_ms: int
    details_json: dict[str, Any]

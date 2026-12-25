from typing import Literal

from pydantic import BaseModel


class ComponentStatus(BaseModel):
    ok: bool
    detail: str | None = None
    version: str | None = None
    latency_ms: float | None = None
    models: list[str] | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    env: str
    llm_model: str
    version: str | None = None  # ops/dev PHASE 1: VERSION file
    commit: str | None = None  # git commit of the running checkout (or the release's)
    dirty: bool | None = None  # tracked files changed since that commit
    components: dict[str, ComponentStatus]

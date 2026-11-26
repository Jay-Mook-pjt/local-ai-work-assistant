"""PI-6: semantic (meaning-based) search with the approved local embedding model (bge-m3 via Ollama).

* Vectors are computed in the worker (`embed_index` job) for a project's document chunks and meeting
  search units, and cached by (model, sha256 of the normalised text) — the same paragraph is never
  computed twice, also after re-indexing or re-analysis.
* At search time only the QUERY is embedded (one short call); candidates without a cached vector are
  simply not considered (the lexical search still finds them).
* Hybrid rule (knowledge.search): word-search results stay first and unchanged; semantic results are
  ADDED after them only above a similarity threshold tuned on the evaluation sets so that queries
  with no answer still return nothing. A failing / missing model never breaks the lexical search.
"""

from __future__ import annotations

import hashlib
import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EmbeddingCache, KnowledgeChunk, Meeting
from app.services import background_jobs, settings_service
from app.services.embedding_service import EmbeddingError, pack, unpack

log = logging.getLogger(__name__)

JOB_KIND = "embed_index"
SETTING = "semantic_search"  # "on" | "off"
BATCH = 32
MAX_CHARS = 2000
# Thresholds (cosine, bge-m3) chosen on tests/knowledge_eval.py + tests/history_eval.py — see docs/PI-analysis.md.
DOC_THRESHOLD = 0.55
MEETING_THRESHOLD = 0.55
MARGIN = 0.04  # and within this of the best match among ALL candidates (word-search hits included)
MAX_SEMANTIC = 3  # added results per list


def model_name() -> str:
    from app.ai import registry  # noqa: PLC0415

    return getattr(registry.embedding(), "model_id", get_settings().embedding_model)


def enabled(db: Session) -> bool:
    return (settings_service.get(db, SETTING) or "on") == "on"


def norm_text(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip()[:MAX_CHARS]


def text_hash(t: str) -> str:
    return hashlib.sha256(norm_text(t).encode()).hexdigest()


def cached(db: Session, texts: list[str], model: str | None = None) -> dict[str, list[float]]:
    """hash → vector for the texts already computed."""
    model = model or model_name()
    hashes = list({text_hash(t) for t in texts if norm_text(t)})
    out: dict[str, list[float]] = {}
    for i in range(0, len(hashes), 500):
        for row in db.scalars(select(EmbeddingCache).where(EmbeddingCache.model == model, EmbeddingCache.text_hash.in_(hashes[i:i + 500]))):
            out[row.text_hash] = unpack(row.vector)
    return out


def ensure(db: Session, texts: list[str], *, progress=None) -> int:
    """Computes and stores vectors for texts not cached yet. Returns how many were computed."""
    from app.ai import registry  # noqa: PLC0415

    provider = registry.embedding()
    model = getattr(provider, "model_id", get_settings().embedding_model)
    uniq: dict[str, str] = {}
    for t in texts:
        n = norm_text(t)
        if n:
            uniq.setdefault(text_hash(n), n)
    have = cached(db, list(uniq.values()), model)
    todo = [(h, t) for h, t in uniq.items() if h not in have]
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        vecs = provider.embed([t for _, t in part])
        for (h, _t), v in zip(part, vecs, strict=True):
            db.add(EmbeddingCache(model=model, text_hash=h, dim=len(v), vector=pack(v)))
        db.commit()
        if progress:
            progress(min(99, int(100 * (i + len(part)) / max(1, len(todo)))), f"의미 검색 준비 {i + len(part)}/{len(todo)}")
    return len(todo)


def query_vector(text: str) -> list[float] | None:
    from app.ai import registry  # noqa: PLC0415

    try:
        return registry.embedding().embed([norm_text(text)])[0]
    except (EmbeddingError, RuntimeError) as exc:
        log.warning("query embedding failed: %s", exc)
        return None


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


def project_texts(db: Session, project_id: str) -> tuple[list[str], list[str]]:
    """(document chunk texts, meeting search unit texts) of one project."""
    from app.services import history_search as hs  # noqa: PLC0415

    chunks = list(db.scalars(select(KnowledgeChunk.text).where(KnowledgeChunk.project_id == project_id)))
    meetings = list(db.scalars(select(Meeting).where(Meeting.project_id == project_id)))
    units = [u.text for u in hs.load_units(db, project_id, meetings)] if meetings else []
    return chunks, units


def coverage(db: Session, project_id: str) -> tuple[int, int]:
    chunks, units = project_texts(db, project_id)
    texts = {text_hash(t) for t in chunks + units if norm_text(t)}
    have = cached(db, chunks + units)
    return len(texts & set(have)), len(texts)


def index_project(db: Session, project_id: str, progress=None) -> dict:
    chunks, units = project_texts(db, project_id)
    computed = ensure(db, chunks + units, progress=progress)
    done, total = coverage(db, project_id)
    return {"computed": computed, "covered": done, "total": total}


def enqueue(db: Session, project_id: str | None) -> None:
    """Queue the project's embedding job (no-op when semantic search is off or a job is already waiting)."""
    if not project_id or not enabled(db):
        return
    try:
        background_jobs.enqueue(db, JOB_KIND, payload={"project_id": project_id}, project_id=project_id, target_type="project", target_id=project_id,
                                dedupe_key=f"{JOB_KIND}:{project_id}")
    except background_jobs.DuplicateJobError:
        pass


def enqueue_safely(db: Session, project_id: str | None) -> None:
    try:
        enqueue(db, project_id)
    except Exception:  # noqa: BLE001 - never breaks the flow that called it
        db.rollback()
        log.exception("embed_index enqueue failed for project %s", project_id)


def _job(ctx: background_jobs.Ctx) -> dict | None:
    pid = (ctx.job.payload or {}).get("project_id")
    if not pid:
        raise background_jobs.JobFailed("프로젝트가 지정되지 않았습니다.")
    try:
        return index_project(ctx.db, pid, progress=ctx.progress)
    except (EmbeddingError, RuntimeError) as exc:
        raise background_jobs.JobFailed(f"의미 검색 준비 실패: {exc}") from exc


background_jobs.register(JOB_KIND, _job)

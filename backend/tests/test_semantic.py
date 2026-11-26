"""PI-6: semantic search (local embeddings) — cache, hybrid rule, project scope, fallbacks, switch, job, type filter.
A deterministic fake embedding stands in for bge-m3 (the real model was evaluated separately, see docs/PI-analysis.md)."""

import io

import pytest
from sqlalchemy import func, select

from app.ai import registry
from app.models import AuditLog, EmbeddingCache, KnowledgeDocument
from app.services import background_jobs, semantic
from app.services.embedding_service import EmbeddingError
from app.services.knowledge import index as kindex
from app.services.knowledge import search as ks
from tests.test_knowledge import run_jobs

# concept axes: words with the same meaning point the same way
CONCEPTS = [
    {"반올림", "사사오입", "끝자리", "절사"},
    {"수행봇", "로봇", "가동", "실행", "스케줄"},
    {"비밀번호", "암호", "교체", "변경"},
    {"서버", "사양", "성능", "PC"},
    {"여행", "경비", "정산"},
]


class FakeEmbed:
    name, model_id, dim = "fake", "fake-embed", len(CONCEPTS) + 1

    def __init__(self):
        self.calls: list[list[str]] = []
        self.fail = False

    def embed(self, texts):
        if self.fail:
            raise EmbeddingError("Ollama에 연결할 수 없습니다")
        self.calls.append(list(texts))
        out = []
        for t in texts:
            v = [float(sum(1 for w in c if w in t)) for c in CONCEPTS] + [0.3]
            n = sum(x * x for x in v) ** 0.5
            out.append([x / n for x in v])
        return out

    def unload(self):
        pass


@pytest.fixture
def fake():
    f = FakeEmbed()
    registry.use_embedding(f)
    yield f
    registry._embed = None  # noqa: SLF001


DOCS = {
    "계산 규칙.md": "# 반올림 규칙\n보험료는 원 단위에서 사사오입한다.\n",
    "RPA 가이드.md": "# 수행봇 스케줄\n수행봇은 매일 오전 6시에 실행한다.\n\n# 계정\n봇 계정 비밀번호는 90일마다 변경한다.\n",
    "서버.txt": "테스트 서버 사양은 CPU 16코어이고 메모리는 64GB로 구성되어 있다.\n",
}


@pytest.fixture
def docs(client, db, fake):
    from app.models import Project

    a, b = Project(project_code="SA", name="A"), Project(project_code="SB", name="B")
    db.add_all([a, b])
    db.commit()
    ids = {}
    for name, body in DOCS.items():
        d = kindex.save_upload(db, a.id, io.BytesIO(body.encode()), name, "text/plain")
        kindex.index_document(db, d.id)
        ids[name] = d.id
    d = kindex.save_upload(db, b.id, io.BytesIO("# 끝자리\n변액 적립금의 원 단위 끝자리는 항상 절사하여 계산한다.\n".encode()), "B 계산.md", "text/plain")
    kindex.index_document(db, d.id)
    ids["B"] = d.id
    semantic.index_project(db, a.id)
    semantic.index_project(db, b.id)
    assert db.get(KnowledgeDocument, ids["B"]).chunk_count == 1  # the decoy really is indexed (and embedded)
    return {"A": a, "B": b, "ids": ids}


def test_cache_never_computes_the_same_paragraph_twice(db, docs, fake):
    n = db.scalar(select(func.count()).select_from(EmbeddingCache))
    calls = sum(len(c) for c in fake.calls)
    assert semantic.index_project(db, docs["A"].id)["computed"] == 0 and sum(len(c) for c in fake.calls) == calls
    doc = db.get(KnowledgeDocument, docs["ids"]["계산 규칙.md"])
    kindex.index_document(db, doc.id)  # re-indexing recreates the chunks: their vectors are reused
    assert semantic.index_project(db, docs["A"].id)["computed"] == 0
    assert db.scalar(select(func.count()).select_from(EmbeddingCache)) == n
    total = semantic.coverage(db, docs["A"].id)[1]
    assert total >= 3 and semantic.coverage(db, docs["A"].id) == (total, total)
    assert all(r.model == "fake-embed" and r.dim == FakeEmbed.dim for r in db.scalars(select(EmbeddingCache)))


def test_hybrid_adds_similar_meaning_after_word_hits_and_stays_in_project(db, docs, fake):
    res = ks.search(db, docs["A"].id, "금액 끝자리 처리", kinds={"DOCUMENT"}, use_semantic=True)
    assert res.semantic == "ON"
    assert [(h.document.title, h.match) for h in res.documents] == [("계산 규칙", "SEMANTIC")]  # no shared word; B's '끝자리' doc never appears
    assert res.documents[0].similarity and res.documents[0].similarity > semantic.DOC_THRESHOLD
    both = ks.search(db, docs["A"].id, "수행봇 가동", kinds={"DOCUMENT"}, use_semantic=True).documents
    lexical = ks.search(db, docs["A"].id, "수행봇 가동", kinds={"DOCUMENT"}, use_semantic=False).documents
    assert [h.chunk.id for h in both[: len(lexical)]] == [h.chunk.id for h in lexical] and all(h.match == "LEXICAL" for h in lexical)
    assert len({h.chunk.id for h in both}) == len(both)  # a word hit is never repeated as a semantic one


def test_no_match_returns_nothing(db, docs, fake):
    res = ks.search(db, docs["A"].id, "해외 여행 경비 정산", kinds={"DOCUMENT"}, use_semantic=True)
    assert res.semantic == "ON" and res.documents == []


def test_switch_off_and_unavailable_model_fall_back_to_words(client, db, docs, fake):
    body = {"project_id": docs["A"].id, "query": "금액 끝자리 처리", "kinds": ["DOCUMENT"]}
    assert client.post("/api/search", json=body).json()["documents"][0]["match"] == "SEMANTIC"
    r = client.put("/api/knowledge/semantic", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    off = client.post("/api/search", json=body).json()
    assert off["semantic"] == "OFF" and off["documents"] == []
    assert db.scalar(select(AuditLog).where(AuditLog.action == "SETTINGS_UPDATE", AuditLog.target_id == "semantic_search"))
    assert client.post(f"/api/projects/{docs['A'].id}/semantic-index").status_code == 409
    client.put("/api/knowledge/semantic", json={"enabled": True})
    fake.fail = True
    down = client.post("/api/search", json={**body, "query": "사사오입"}).json()
    assert down["semantic"] == "UNAVAILABLE" and [d["match"] for d in down["documents"]] == ["LEXICAL"]


def test_file_type_filter(client, db, docs, fake):
    body = {"project_id": docs["A"].id, "query": "서버 사양", "kinds": ["DOCUMENT"]}
    assert [d["file_type"] for d in client.post("/api/search", json=body).json()["documents"]] == ["txt"]
    assert client.post("/api/search", json={**body, "file_types": ["md"]}).json()["documents"] == []
    sem = client.post("/api/search", json={**body, "query": "PC 성능", "file_types": ["md"]}).json()
    assert sem["documents"] == []  # the type filter applies to the meaning-based part too
    assert client.post("/api/search", json={**body, "file_types": ["exe"]}).status_code == 422


def test_job_after_indexing_and_status(client, db, fake):
    from app.models import Project

    p = Project(project_code="SJ", name="J")
    db.add(p)
    db.commit()
    r = client.post(f"/api/projects/{p.id}/documents", files={"file": ("a.md", io.BytesIO("# 암호\n시스템 접속 암호는 분기마다 한 번씩 교체한다.\n".encode()), "text/markdown")})
    assert r.status_code == 201, r.text
    run_jobs()  # document_index, then the embed_index it queues
    kinds = [j.kind for j in db.scalars(select(background_jobs.BackgroundJob).order_by(background_jobs.BackgroundJob.created_at))]
    assert kinds == ["document_index", semantic.JOB_KIND]
    st = client.get("/api/knowledge/semantic", params={"project_id": p.id}).json()
    assert (st["covered"], st["total"], st["pending"], st["enabled"]) == (1, 1, False, True)
    client.post(f"/api/projects/{p.id}/semantic-index")
    client.post(f"/api/projects/{p.id}/semantic-index")  # deduplicated while waiting
    assert db.scalar(select(func.count()).select_from(background_jobs.BackgroundJob).where(background_jobs.BackgroundJob.status == "PENDING")) == 1
    fake.fail = True
    run_jobs()
    assert db.scalar(select(func.count()).select_from(background_jobs.BackgroundJob).where(background_jobs.BackgroundJob.status == "COMPLETED")) == 3  # nothing new to compute: no call needed


def test_job_failure_is_reported(db, fake):
    from app.models import Project

    p = Project(project_code="SF", name="F")
    db.add(p)
    db.commit()
    d = kindex.save_upload(db, p.id, io.BytesIO("새 문단입니다. 서버 점검 절차를 정리한 문서입니다.".encode()), "x.txt", "text/plain")
    kindex.index_document(db, d.id)
    fake.fail = True
    semantic.enqueue(db, p.id)
    run_jobs()
    job = db.scalar(select(background_jobs.BackgroundJob).where(background_jobs.BackgroundJob.kind == semantic.JOB_KIND))
    db.refresh(job)
    assert job.status == "FAILED" and "의미 검색 준비 실패" in (job.error or "")


def test_cloud_model_names_are_refused():
    import httpx

    from app.services import embedding_service

    ok = httpx.MockTransport(lambda req: httpx.Response(200, json={"embeddings": [[3.0, 4.0]]}))
    assert embedding_service.embed(["a"], model="bge-m3", transport=ok) == [[0.6, 0.8]]  # local name, normalised
    for name in ("bge-m3:cloud", "x-cloud", "hf.co/foo/bar"):
        with pytest.raises(EmbeddingError, match="로컬"):
            embedding_service.embed(["a"], model=name, transport=ok)


def test_other_project_never_appears_and_off_means_no_jobs(client, db, docs, fake):
    res = ks.search(db, docs["A"].id, "변액 적립금 끝자리 절사", kinds={"DOCUMENT"}, use_semantic=True)
    assert docs["ids"]["B"] not in {h.document.id for h in res.documents} and res.documents  # B's paragraph is the closest, yet never shown
    client.put("/api/knowledge/semantic", json={"enabled": False})
    before = db.scalar(select(func.count()).select_from(background_jobs.BackgroundJob))
    semantic.enqueue(db, docs["A"].id)
    assert db.scalar(select(func.count()).select_from(background_jobs.BackgroundJob)) == before

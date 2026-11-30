"""Project-scoped search over meetings and work documents (PHASE F).

Documents: FTS5 finds candidate chunks of *this project only* (the `terms` column holds the
same particle-stripped words + Hangul bigrams as the meeting search), then they are re-ranked
with the meeting search's BM25 rules (a word counts only when ≥60% of its bigrams appear;
results far weaker than the best one are dropped). Corpus statistics come from the project's
own chunks, so another project's documents never influence the ranking either.

Meetings: the existing PHASE 8 search units (minutes, tasks, transcript passages, confirmed
project records) of this project, scored with the same query.

Meeting and document scores come from different corpora, so they are returned as two lists.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.services import history_search as hs

MAX_CANDIDATES = 500
PER_DOCUMENT = 3  # at most this many chunks of one document in the results
PER_MEETING = 4
SNIPPET_CHARS = 220


@dataclass
class DocHit:
    chunk: KnowledgeChunk
    document: KnowledgeDocument
    score: float
    matched: list[str]
    snippet: str
    match: str = "LEXICAL"  # LEXICAL (shared words) | SEMANTIC (PI-6: similar meaning, no shared word needed)
    similarity: float | None = None


@dataclass
class MeetingSearchHit:
    unit: hs.Unit
    score: float
    matched: list[str]
    snippet: str
    match: str = "LEXICAL"
    similarity: float | None = None


@dataclass
class SearchResult:
    query_words: list[str]
    documents: list[DocHit] = field(default_factory=list)
    meetings: list[MeetingSearchHit] = field(default_factory=list)
    searched_documents: int = 0
    searched_meetings: int = 0
    note: str | None = None
    semantic: str = "OFF"  # OFF (turned off) | ON | UNAVAILABLE (model not reachable) — PI-6


def _fts_phrase(feature: str) -> str:
    return '"' + feature.replace('"', '""') + '"'


def _word_index(db: Session, project_id: str, feats: list[str]) -> tuple[dict[str, int], list[str]]:
    """Per-word document counts and the candidate chunk ids (best first) from the word index (chunks_fts).
    SQLite: FTS5 MATCH + bm25. PostgreSQL (SI-L): the same words through to_tsvector('simple') + ts_rank —
    only the order of the candidates can differ; the final score is computed below the same way for both."""
    scope = "project_id = :p AND source_kind = 'KNOWLEDGE'"
    if db.get_bind().dialect.name == "sqlite":
        df = {
            f: db.execute(text(f"SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH :m AND {scope}"), {"m": _fts_phrase(f), "p": project_id}).scalar() or 0
            for f in feats
        }
        match = " OR ".join(_fts_phrase(f) for f in feats)
        ids = [r[0] for r in db.execute(
            text(f"SELECT chunk_id FROM chunks_fts WHERE chunks_fts MATCH :m AND {scope} ORDER BY bm25(chunks_fts) LIMIT :k"),
            {"m": match, "p": project_id, "k": MAX_CANDIDATES},
        )]
        return df, ids
    vec = "to_tsvector('simple', terms)"
    df = {f: db.execute(text(f"SELECT count(*) FROM chunks_fts WHERE {vec} @@ phraseto_tsquery('simple', :m) AND {scope}"),
                        {"m": f, "p": project_id}).scalar() or 0 for f in feats}
    params: dict = {f"f{i}": f for i, f in enumerate(feats)} | {"p": project_id, "k": MAX_CANDIDATES}
    query = " || ".join(f"phraseto_tsquery('simple', :f{i})" for i in range(len(feats)))  # OR of the words
    ids = [r[0] for r in db.execute(
        text(f"SELECT chunk_id FROM chunks_fts WHERE {vec} @@ ({query}) AND {scope} ORDER BY ts_rank({vec}, ({query})) DESC, chunk_id LIMIT :k"), params)]
    return df, ids


def snippet(body: str, words: list[str], size: int = SNIPPET_CHARS) -> str:
    """A window around the first matched word (falls back to the start)."""
    flat = re.sub(r"\s+", " ", body).strip()
    low = flat.lower()
    pos = min((p for p in (low.find(w.lower()) for w in words if w) if p >= 0), default=-1)
    if pos < 0 or len(flat) <= size:
        return flat[:size] + ("…" if len(flat) > size else "")
    start = max(0, pos - size // 3)
    end = min(len(flat), start + size)
    return ("…" if start else "") + flat[start:end] + ("…" if end < len(flat) else "")


def _bm25(tf: Counter, length: int, n: int, avg: float, df: dict[str, int], qwords: dict[str, tuple[float, list[str]]]) -> tuple[float, list[str]]:
    """Same formula and word-match rule as history_search.score_units, with external corpus stats."""
    s, matched = 0.0, []
    norm = 1 - hs.B + hs.B * length / (avg or 1)
    for w, (wt, fs) in qwords.items():
        present = [f for f in fs if f in tf]
        if len(present) / len(fs) < hs.WORD_MATCH:
            continue
        ws = 0.0
        for f in present:
            idf = math.log(1 + (n - df.get(f, 0) + 0.5) / (df.get(f, 0) + 0.5))
            ws += idf * tf[f] * (hs.K1 + 1) / (tf[f] + hs.K1 * norm)
        s += wt * ws / len(fs)
        matched.append(w)
    return s, matched


def _in_range(d: date, date_from: date | None, date_to: date | None) -> bool:
    return (date_from is None or d >= date_from) and (date_to is None or d <= date_to)


def search_documents(db: Session, project_id: str, q: hs.Query, *, date_from: date | None = None, date_to: date | None = None,
                     document_ids: list[str] | None = None, limit: int = 20, file_types: set[str] | None = None) -> tuple[list[DocHit], int]:
    n = db.scalar(select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.project_id == project_id)) or 0
    if not n or not q.terms:
        return [], n
    avg = float(db.scalar(select(func.avg(KnowledgeChunk.token_count)).where(KnowledgeChunk.project_id == project_id)) or 1)
    qwords = {w: (wt, hs.features(w)) for w, wt in q.terms.items() if hs.features(w)}
    feats = sorted({f for _, fs in qwords.values() for f in fs})
    if not feats:
        return [], n
    df, ids = _word_index(db, project_id, feats)
    if not ids:
        return [], n
    rows = db.execute(
        select(KnowledgeChunk, KnowledgeDocument).join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeChunk.id.in_(ids), KnowledgeChunk.project_id == project_id, KnowledgeDocument.project_id == project_id)
    ).all()
    scored: list[DocHit] = []
    for c, d in rows:
        if document_ids is not None and d.id not in document_ids:
            continue
        if file_types and d.file_type not in file_types:
            continue
        if not _in_range(d.uploaded_at.date(), date_from, date_to):
            continue
        s, matched = _bm25(hs._feats(c.text), c.token_count, n, avg, df, qwords)
        if s > 0:
            shown = [q.show(w) for w in matched]
            scored.append(DocHit(c, d, s, shown, snippet(c.text, shown)))
    if not scored:
        return [], n
    best = max(h.score for h in scored)
    scored = sorted((h for h in scored if h.score >= hs.MIN_RELATIVE * best), key=lambda h: (-h.score, h.document.title, h.chunk.position))
    out, per = [], Counter()
    for h in scored:
        if per[h.document.id] >= PER_DOCUMENT:
            continue
        per[h.document.id] += 1
        out.append(h)
        if len(out) >= limit:
            break
    return out, n


def search_meetings(db: Session, project_id: str, q: hs.Query, *, date_from: date | None = None, date_to: date | None = None,
                    limit: int = 20) -> tuple[list[MeetingSearchHit], int]:
    meetings = hs.past_meetings(db, project_id, before=date_to, exclude_meeting_id=None, date_from=date_from)
    if not meetings or not q.terms:
        return [], len(meetings)
    units = hs.load_units(db, project_id, meetings)
    hs.score_units(units, q)
    hits = [u for u in units if u.score > 0]
    if not hits:
        return [], len(meetings)
    best = max(u.score for u in hits)
    ordered = sorted((u for u in hits if u.score >= hs.MIN_RELATIVE * best), key=lambda u: (-u.score, -u.meeting.meeting_date.toordinal()))
    out, per = [], Counter()
    for u in ordered:
        if per[u.meeting.id] >= PER_MEETING:
            continue
        per[u.meeting.id] += 1
        shown = [q.show(w) for w in u.matched]
        out.append(MeetingSearchHit(u, u.score, shown, snippet(u.text, shown)))
        if len(out) >= limit:
            break
    return out, len(meetings)


def _semantic_documents(db: Session, project_id: str, qv: list[float], have: set[str], *, date_from, date_to, document_ids, file_types) -> list[DocHit]:
    from app.services import semantic  # noqa: PLC0415

    rows = db.execute(select(KnowledgeChunk, KnowledgeDocument).join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
                      .where(KnowledgeChunk.project_id == project_id, KnowledgeDocument.project_id == project_id)).all()
    rows = [(c, d) for c, d in rows if (document_ids is None or d.id in document_ids) and (not file_types or d.file_type in file_types)
            and _in_range(d.uploaded_at.date(), date_from, date_to)]
    vecs = semantic.cached(db, [c.text for c, _ in rows])
    scored = [(semantic.cosine(qv, vecs[h]), c, d) for c, d in rows if (h := semantic.text_hash(c.text)) in vecs]
    if not scored:
        return []
    # bar: the absolute threshold, and close to the best match of ALL chunks (word-search hits included)
    bar = max(semantic.DOC_THRESHOLD, max(x[0] for x in scored) - semantic.MARGIN)
    out: list[DocHit] = []
    per = Counter()
    for sim, c, d in sorted(scored, key=lambda x: -x[0]):
        if sim < bar:
            break
        if c.id in have or per[d.id] >= 1:
            continue
        per[d.id] += 1
        out.append(DocHit(c, d, 0.0, [], snippet(c.text, []), match="SEMANTIC", similarity=round(sim, 3)))
        if len(out) >= semantic.MAX_SEMANTIC:
            break
    return out


def _semantic_meetings(db: Session, project_id: str, qv: list[float], have: set[tuple[str, str]], *, date_from, date_to) -> list[MeetingSearchHit]:
    from app.services import semantic  # noqa: PLC0415

    meetings = hs.past_meetings(db, project_id, before=date_to, exclude_meeting_id=None, date_from=date_from)
    if not meetings:
        return []
    units = hs.load_units(db, project_id, meetings)
    vecs = semantic.cached(db, [u.text for u in units])
    scored = [(semantic.cosine(qv, vecs[h]), u) for u in units if (h := semantic.text_hash(u.text)) in vecs]
    if not scored:
        return []
    bar = max(semantic.MEETING_THRESHOLD, max(x[0] for x in scored) - semantic.MARGIN)
    shown = {mid for mid, _ in have}  # a meeting the word search already returned is not added again
    out: list[MeetingSearchHit] = []
    per = Counter()
    for sim, u in sorted(scored, key=lambda x: (-x[0], -x[1].meeting.meeting_date.toordinal())):
        if sim < bar:
            break
        if (u.meeting.id, u.text) in have or u.meeting.id in shown or per[u.meeting.id] >= 1:
            continue
        per[u.meeting.id] += 1
        out.append(MeetingSearchHit(u, 0.0, [], snippet(u.text, []), match="SEMANTIC", similarity=round(sim, 3)))
        if len(out) >= semantic.MAX_SEMANTIC:
            break
    return out


def search(db: Session, project_id: str, query: str, *, kinds: set[str] | None = None, date_from: date | None = None, date_to: date | None = None,
           document_ids: list[str] | None = None, limit: int = 20, file_types: set[str] | None = None, use_semantic: bool | None = None) -> SearchResult:
    kinds = kinds or {"MEETING", "DOCUMENT"}
    q = hs.build_query(db, title=query)
    res = SearchResult(query_words=q.words)
    if not q.terms:
        res.note = "검색어가 너무 일반적이거나 짧습니다. 업무 용어나 고유명사를 넣어 보세요."
        return res
    if "DOCUMENT" in kinds:
        res.documents, res.searched_documents = search_documents(db, project_id, q, date_from=date_from, date_to=date_to, document_ids=document_ids, limit=limit,
                                                                 file_types=file_types)
    if "MEETING" in kinds:
        res.meetings, res.searched_meetings = search_meetings(db, project_id, q, date_from=date_from, date_to=date_to, limit=limit)
    from app.services import semantic  # noqa: PLC0415

    if use_semantic is None:
        use_semantic = semantic.enabled(db)
    if not use_semantic:
        return res
    qv = semantic.query_vector(query)
    if qv is None:
        res.semantic = "UNAVAILABLE"
        return res
    res.semantic = "ON"
    # word-search results stay first and unchanged; similar-meaning ones are added after them
    if "DOCUMENT" in kinds:
        have = {h.chunk.id for h in res.documents}
        res.documents += _semantic_documents(db, project_id, qv, have, date_from=date_from, date_to=date_to, document_ids=document_ids, file_types=file_types)
    if "MEETING" in kinds:
        have_m = {(h.unit.meeting.id, h.unit.text) for h in res.meetings}
        res.meetings += _semantic_meetings(db, project_id, qv, have_m, date_from=date_from, date_to=date_to)
    return res


def location_label(loc: dict | None) -> str:
    loc = loc or {}
    parts = []
    if "page" in loc:
        parts.append(f"{loc['page']}쪽")
    if "slide" in loc:
        parts.append(f"슬라이드 {loc['slide']}" + (" (발표자 노트)" if loc.get("notes") else ""))
    if "sheet" in loc:
        parts.append(f"시트 '{loc['sheet']}'" + (f" {loc['row']}행" if loc.get("row") else ""))
    if loc.get("section"):
        parts.append(f"'{loc['section']}' 절")
    if "line" in loc and "sheet" not in loc:
        parts.append(f"{loc['line']}줄")
    elif "paragraph" in loc and not parts:
        parts.append(f"{loc['paragraph']}번째 문단")
    return " · ".join(parts) or "본문"


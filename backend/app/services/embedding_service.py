"""Local embeddings through Ollama (PI-6). Only a local model: names with a cloud tag are refused,
and the request goes to the configured localhost Ollama. Vectors are L2-normalised float32."""

from __future__ import annotations

import math
import struct

import httpx

from app.config import get_settings


class EmbeddingError(Exception):
    pass


def _local_name(model: str) -> str:
    if not model or ":cloud" in model or "-cloud" in model or "/" in model.split(":")[0]:
        raise EmbeddingError(f"로컬 임베딩 모델만 사용할 수 있습니다: {model}")
    return model


def normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def pack(v: list[float]) -> bytes:
    return struct.pack(f"<{len(v)}f", *v)


def unpack(b: bytes) -> list[float]:
    return list(struct.unpack(f"<{len(b) // 4}f", b))


def embed(texts: list[str], *, model: str | None = None, transport: httpx.BaseTransport | None = None) -> list[list[float]]:
    s = get_settings()
    name = _local_name(model or s.embedding_model)
    if not texts:
        return []
    try:
        with httpx.Client(base_url=s.ollama_base_url, timeout=httpx.Timeout(s.embedding_timeout_seconds, connect=5), transport=transport) as client:
            r = client.post("/api/embed", json={"model": name, "input": texts, "keep_alive": s.llm_keep_alive})
    except httpx.TimeoutException as exc:
        raise EmbeddingError("임베딩 계산 시간이 초과되었습니다.") from exc
    except httpx.HTTPError as exc:
        raise EmbeddingError(f"Ollama에 연결할 수 없습니다 ({s.ollama_base_url}).") from exc
    if r.status_code == 404:
        raise EmbeddingError(f"임베딩 모델 '{name}'이(가) 설치되어 있지 않습니다. 'ollama pull {name}'으로 설치하세요.")
    if r.status_code >= 400:
        raise EmbeddingError(f"임베딩 계산 실패 (HTTP {r.status_code})")
    vecs = r.json().get("embeddings") or []
    if len(vecs) != len(texts):
        raise EmbeddingError("임베딩 결과 개수가 입력과 다릅니다.")
    return [normalise(v) for v in vecs]


def unload(model: str | None = None) -> None:
    s = get_settings()
    try:
        with httpx.Client(base_url=s.ollama_base_url, timeout=10) as client:
            client.post("/api/embed", json={"model": _local_name(model or s.embedding_model), "input": [], "keep_alive": 0})
    except (httpx.HTTPError, EmbeddingError):
        pass

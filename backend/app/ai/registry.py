"""Which engine serves each model role. Override in tests or when adding an engine:

    registry.use_llm(MyEngine())      # until reset()
"""

from __future__ import annotations

from app.ai.base import DiarizationProvider, EmbeddingProvider, LLMProvider, STTProvider
from app.ai.local import MLXWhisperSTT, OllamaEmbedding, OllamaLLM, PyannoteDiarization

_llm: LLMProvider | None = None
_stt: STTProvider | None = None
_diar: DiarizationProvider | None = None
_embed: EmbeddingProvider | None = None


def llm() -> LLMProvider:
    return _llm or OllamaLLM()


def stt() -> STTProvider:
    return _stt or MLXWhisperSTT()


def diarization() -> DiarizationProvider:
    return _diar or PyannoteDiarization()


def embedding() -> EmbeddingProvider:
    return _embed or OllamaEmbedding()  # PI-6: local model approved by the user


def use_llm(p: LLMProvider) -> None:
    global _llm
    if not isinstance(p, LLMProvider):
        raise TypeError("LLMProvider 인터페이스를 구현해야 합니다.")
    _llm = p


def use_stt(p: STTProvider) -> None:
    global _stt
    if not isinstance(p, STTProvider):
        raise TypeError("STTProvider 인터페이스를 구현해야 합니다.")
    _stt = p


def use_diarization(p: DiarizationProvider) -> None:
    global _diar
    if not isinstance(p, DiarizationProvider):
        raise TypeError("DiarizationProvider 인터페이스를 구현해야 합니다.")
    _diar = p


def use_embedding(p: EmbeddingProvider) -> None:
    global _embed
    if not isinstance(p, EmbeddingProvider):
        raise TypeError("EmbeddingProvider 인터페이스를 구현해야 합니다.")
    _embed = p


def reset() -> None:
    global _llm, _stt, _diar, _embed
    _llm = _stt = _diar = _embed = None

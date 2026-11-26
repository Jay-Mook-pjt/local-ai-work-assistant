"""PHASE C: model adapters — default engines wrap the existing services; engines are swappable."""

import pytest

from app.ai import registry
from app.ai.base import EmbeddingProvider, LLMProvider
from app.agents.llm_schemas import FinalMinutes
from app.services import llm_service
from tests.fakes import FakeLLM


@pytest.fixture(autouse=True)
def _reset():
    registry.reset()
    yield
    registry.reset()


def test_default_llm_goes_through_the_existing_service(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(llm_service, "chat_json", fake)  # the same hook existing tests use
    out, _ = registry.llm().chat_json(system="s", user="u", schema=FinalMinutes, purpose="adapter")
    assert out.meeting_summary and fake.calls[0]["purpose"] == "adapter"
    assert isinstance(registry.llm(), LLMProvider) and registry.llm().name == "ollama"


def test_cloud_guard_still_applies_through_the_adapter():
    with pytest.raises(llm_service.LLMError, match="클라우드 모델"):
        registry.llm().chat_json(system="s", user="u", schema=FinalMinutes, model="gpt-oss:120b-cloud")


def test_engines_can_be_swapped_and_must_fit_the_interface():
    class Other:
        name = "other"

        def chat_json(self, *, system, user, schema, model=None, purpose=""):
            return schema(meeting_summary="다른 엔진"), None

        def installed_models(self):
            return ["x"]

        def unload_all(self):
            return []

    registry.use_llm(Other())
    assert registry.llm().chat_json(system="", user="", schema=FinalMinutes)[0].meeting_summary == "다른 엔진"
    with pytest.raises(TypeError):
        registry.use_llm(object())  # type: ignore[arg-type]


def test_embedding_defaults_to_the_approved_local_model():
    from app.ai.local import OllamaEmbedding  # noqa: PLC0415

    registry.reset()
    e = registry.embedding()  # PI-6: bge-m3 approved by the user (2026-11-25)
    assert isinstance(e, OllamaEmbedding) and e.model_id == "bge-m3"

    class E:
        name, model_id, dim = "fake", "fake-embed", 3

        def embed(self, texts):
            return [[1.0, 0.0, 0.0] for _ in texts]

        def unload(self):
            pass

    registry.use_embedding(E())
    assert isinstance(registry.embedding(), EmbeddingProvider) and registry.embedding().embed(["a"]) == [[1.0, 0.0, 0.0]]

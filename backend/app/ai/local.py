"""Default local implementations: thin wrappers over the existing services.

Calls go through the service modules' attributes at call time, so the existing
monkeypatch points in tests (llm_service.chat_json, stt_service._mlx_transcribe,
diarization_service.diarize) keep working through the adapters too."""

from __future__ import annotations

from pathlib import Path

from app.services import diarization_service, embedding_service, llm_service, stt_service


class OllamaLLM:
    name = "ollama"

    def chat_json(self, *, system, user, schema, model=None, purpose=""):
        return llm_service.chat_json(system=system, user=user, schema=schema, model=model, purpose=purpose)

    def installed_models(self) -> list[str]:
        return llm_service.installed_models()

    def unload_all(self) -> list[str]:
        return llm_service.unload_all()


class MLXWhisperSTT:
    name = "mlx-whisper"

    def transcribe(self, wav: Path, *, initial_prompt: str = "", on_progress=None, word_timestamps: bool = False) -> list:
        return stt_service.transcribe(wav, initial_prompt=initial_prompt, on_progress=on_progress, word_timestamps=word_timestamps)

    def unload(self) -> None:
        stt_service.unload_model()


class PyannoteDiarization:
    name = "pyannote"

    def diarize(self, wav: Path) -> list:
        return diarization_service.diarize(wav)

    def unload(self) -> None:
        diarization_service.unload()


class OllamaEmbedding:
    """PI-6: bge-m3 (or the configured local model) through the local Ollama."""

    name = "ollama-embed"
    dim = 1024

    def __init__(self, model_id: str | None = None):
        from app.config import get_settings  # noqa: PLC0415

        self.model_id = model_id or get_settings().embedding_model

    def embed(self, texts: list[str]) -> list[list[float]]:
        return embedding_service.embed(texts, model=self.model_id)

    def unload(self) -> None:
        embedding_service.unload(self.model_id)

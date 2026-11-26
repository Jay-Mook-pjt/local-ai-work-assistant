"""Adapter interfaces. Any local engine (another Ollama model, llama.cpp, another STT …) can be
plugged in by implementing one of these and registering it in app.ai.registry."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    def chat_json(self, *, system: str, user: str, schema: type[T], model: str | None = None, purpose: str = "") -> tuple[T, object]: ...

    def installed_models(self) -> list[str]: ...

    def unload_all(self) -> list[str]: ...


@runtime_checkable
class STTProvider(Protocol):
    name: str

    def transcribe(self, wav: Path, *, initial_prompt: str = "", on_progress: Callable[[int, int], None] | None = None,
                   word_timestamps: bool = False) -> list: ...

    def unload(self) -> None: ...


@runtime_checkable
class DiarizationProvider(Protocol):
    name: str

    def diarize(self, wav: Path) -> list: ...

    def unload(self) -> None: ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    """PHASE F (after approval of a local embedding model)."""

    name: str
    model_id: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def unload(self) -> None: ...

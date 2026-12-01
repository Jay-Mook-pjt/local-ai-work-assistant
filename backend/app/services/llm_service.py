"""Ollama client (localhost only) with JSON-schema structured output.

Every call is logged to logs/llm_calls.log as one JSON line: model, durations,
token counts and outcome — used to compare models and spot slow/failed calls.
"""

import json
import logging
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


# Conversational assistant PHASE 2: set by whoever may stop the current call (a chat answer). While set, the call is
# streamed from Ollama and checked between chunks; returning True closes the connection, which stops Ollama's generation.
STOP_CHECK: ContextVar[Callable[[], bool] | None] = ContextVar("llm_stop_check", default=None)
# PHASE 3: set by whoever shows the answer while it is written (a general-knowledge chat answer). While set, the call is
# streamed and the hook gets the raw JSON text so far after every chunk. Never set for answers built from project records.
ON_PARTIAL: ContextVar[Callable[[str], None] | None] = ContextVar("llm_on_partial", default=None)


class LLMError(Exception):
    """User-facing LLM failure (connection, timeout, invalid output)."""


class LLMCancelled(LLMError):
    """The call was stopped on request (STOP_CHECK)."""


@dataclass
class CallStats:
    model: str
    seconds: float
    load_seconds: float
    prompt_tokens: int
    output_tokens: int
    tokens_per_second: float


_call_log: logging.Logger | None = None


def _calls_logger() -> logging.Logger:
    global _call_log
    if _call_log is None:
        _call_log = logging.getLogger("llm.calls")
        _call_log.propagate = False
        d = get_settings().log_dir
        d.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(d / "llm_calls.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(message)s"))
        _call_log.addHandler(h)
        _call_log.setLevel(logging.INFO)
    return _call_log


def _record(entry: dict[str, Any]) -> None:
    _calls_logger().info(json.dumps(entry, ensure_ascii=False))


CLOUD_SUFFIX = ("-cloud", ":cloud")


def is_cloud_name(model: str) -> bool:
    name = model.strip().lower()
    return name.endswith(CLOUD_SUFFIX) or ":cloud" in name or name.split(":")[-1].endswith("-cloud")


def _guard_local(model: str) -> None:
    if not get_settings().llm_allow_cloud and is_cloud_name(model):
        raise LLMError(f"클라우드 모델({model})은 사용할 수 없습니다. 회의 내용은 이 Mac의 로컬 모델로만 처리합니다.")


def output_limit(purpose: str) -> int | None:
    """SI-M: num_predict for a purpose (only the AI chat answer has one)."""
    return get_settings().chat_max_output_tokens if purpose == "chat" else None


def chat_json(
    *,
    system: str,
    user: str,
    schema: type[T],
    model: str | None = None,
    purpose: str = "",
    retries: int = 1,
    transport: httpx.BaseTransport | None = None,
) -> tuple[T, CallStats]:
    """Calls Ollama /api/chat constrained to `schema`'s JSON schema and validates the result."""
    s = get_settings()
    model = model or s.llm_model
    _guard_local(model)
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "format": schema.model_json_schema(),
        "keep_alive": s.llm_keep_alive,
        "options": {"temperature": s.llm_temperature, "num_ctx": s.llm_num_ctx},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    limit = output_limit(purpose)
    if limit:
        body["options"]["num_predict"] = limit
    last_error = "unknown"
    for attempt in range(retries + 1):
        t0 = time.perf_counter()
        entry: dict[str, Any] = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "purpose": purpose, "attempt": attempt + 1, "prompt_chars": len(system) + len(user)}
        try:
            with httpx.Client(base_url=s.ollama_base_url, timeout=httpx.Timeout(s.llm_timeout_seconds, connect=5), transport=transport) as client:
                data = _request(client, body, model, STOP_CHECK.get(), ON_PARTIAL.get())
        except LLMCancelled as exc:
            _record(entry | {"ok": False, "error": "cancelled", "seconds": round(time.perf_counter() - t0, 1)})
            raise exc
        except LLMError as exc:
            _record(entry | {"ok": False, "error": str(exc)})
            raise
        except httpx.TimeoutException as exc:
            _record(entry | {"ok": False, "error": "timeout", "seconds": round(time.perf_counter() - t0, 1)})
            raise LLMError(f"LLM 응답 시간이 {s.llm_timeout_seconds}초를 초과했습니다.") from exc
        except httpx.HTTPError as exc:
            _record(entry | {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            raise LLMError(f"Ollama에 연결할 수 없습니다 ({s.ollama_base_url}). 'brew services start ollama'로 실행 상태를 확인하세요.") from exc

        elapsed = time.perf_counter() - t0
        eval_ns = data.get("eval_duration") or 1
        stats = CallStats(
            model=model,
            seconds=round(elapsed, 2),
            load_seconds=round((data.get("load_duration") or 0) / 1e9, 2),
            prompt_tokens=data.get("prompt_eval_count") or 0,
            output_tokens=data.get("eval_count") or 0,
            tokens_per_second=round((data.get("eval_count") or 0) / (eval_ns / 1e9), 1),
        )
        content = (data.get("message") or {}).get("content", "")
        if limit and data.get("done_reason") == "length":  # SI-M: cut off at the limit — retrying would only repeat it
            _record(entry | stats.__dict__ | {"ok": False, "error": f"output limit {limit}", "output_preview": content[:300]})
            raise LLMError(f"AI 답변이 {limit}토큰을 넘어 중단했습니다.")
        try:
            parsed = schema.model_validate_json(content)
        except ValidationError as exc:
            last_error = f"JSON 형식 오류: {exc.errors()[0].get('msg', '')}"
            _record(entry | stats.__dict__ | {"ok": False, "error": last_error, "output_preview": content[:300]})
            log.warning("LLM %s returned invalid JSON (attempt %d): %s", purpose, attempt + 1, last_error)
            continue
        _record(entry | stats.__dict__ | {"ok": True})
        log.info("LLM %s: %s %.1fs (%d→%d tokens, %.1f tok/s)", purpose, model, stats.seconds, stats.prompt_tokens, stats.output_tokens, stats.tokens_per_second)
        return parsed, stats
    raise LLMError(f"LLM이 올바른 형식의 결과를 만들지 못했습니다 ({last_error}).")


def _request(client: httpx.Client, body: dict[str, Any], model: str, stop: Callable[[], bool] | None,
             partial: Callable[[str], None] | None = None) -> dict[str, Any]:
    """One /api/chat call. Without a stop check or a partial hook: a single response (as before). With either: streamed, the
    content chunks joined into the same shape as a single response, the hook told the text so far after each chunk, and
    the connection closed as soon as the check says stop."""
    if stop is None and partial is None:
        r = client.post("/api/chat", json=body)
        _check_status(r, model)
        return r.json()
    stop = stop or (lambda: False)
    if stop():
        raise LLMCancelled("중지했습니다.")
    parts: list[str] = []
    final: dict[str, Any] = {}
    with client.stream("POST", "/api/chat", json=body | {"stream": True}) as r:
        if r.status_code >= 400:
            r.read()
        _check_status(r, model)
        for line in r.iter_lines():
            if not line.strip():
                continue
            chunk = json.loads(line)
            piece = (chunk.get("message") or {}).get("content", "")
            parts.append(piece)
            if piece and partial is not None:
                try:
                    partial("".join(parts))
                except Exception:  # noqa: BLE001 — showing a draft must never break the answer
                    log.exception("partial output hook failed")
            if chunk.get("done"):
                final = chunk
                break
            if stop():
                raise LLMCancelled("중지했습니다.")  # leaving the block closes the connection: Ollama stops generating
    return final | {"message": {"content": "".join(parts)}}


def _check_status(r: httpx.Response, model: str) -> None:
    if r.status_code == 404:
        raise LLMError(f"Ollama에 '{model}' 모델이 없습니다. 'ollama pull {model}'로 설치하거나 설정에서 다른 모델을 선택하세요.")
    r.raise_for_status()


def installed_models(transport: httpx.BaseTransport | None = None) -> list[str]:
    """Locally runnable models only: cloud stubs (remote_host / '-cloud') are excluded."""
    s = get_settings()
    try:
        with httpx.Client(base_url=s.ollama_base_url, timeout=5, transport=transport) as client:
            models = client.get("/api/tags").raise_for_status().json().get("models", [])
    except httpx.HTTPError as exc:
        raise LLMError("Ollama에 연결할 수 없습니다.") from exc
    return [m["name"] for m in models if s.llm_allow_cloud or (not m.get("remote_host") and not is_cloud_name(m["name"]))]


def loaded_models() -> list[str]:
    try:
        with httpx.Client(base_url=get_settings().ollama_base_url, timeout=5) as client:
            return [m["name"] for m in client.get("/api/ps").json().get("models", [])]
    except (httpx.HTTPError, ValueError):
        return []


def unload_all() -> list[str]:
    """Frees every model Ollama currently holds in memory. Returns their names."""
    names = loaded_models()
    for name in names:
        unload(name)
    return names


def unload(model: str) -> None:
    """Asks Ollama to free the model now (keep_alive=0). Best effort."""
    s = get_settings()
    try:
        with httpx.Client(base_url=s.ollama_base_url, timeout=10) as client:
            client.post("/api/generate", json={"model": model, "keep_alive": 0})
    except httpx.HTTPError:
        pass
